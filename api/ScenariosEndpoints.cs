using System.Globalization;
using System.Net.Http.Json;
using System.Text.Json;
using Dapper;
using Npgsql;

namespace PlaygroundTwin.Api;

public static class ScenariosEndpoints
{
    private const int MaxChanges = 100;
    private const double WalkingSpeedKmh = 4.5;
    private static readonly int[] Thresholds = [5, 10, 15];
    private static readonly Dictionary<int, string> ContourColors = new()
    {
        [5] = "ff0000",
        [10] = "00ff00",
        [15] = "0000ff",
    };

    public static void MapScenariosEndpoints(this WebApplication app)
    {
        app.MapPost("/api/scenarios/simulate", Simulate)
            .WithName("simulateScenario")
            .WithTags("REST")
            .WithSummary("Simulate a what-if scenario (add/remove/close of playgrounds)")
            .Produces<ScenarioSimulationResponse>(200)
            .Produces<ErrorResponse>(400)
            .Produces<ErrorResponse>(404)
            .Produces<ErrorResponse>(502);
    }

    private static async Task<IResult> Simulate(
        ScenarioSimulationRequest? request,
        NpgsqlDataSource dataSource,
        IHttpClientFactory httpClientFactory,
        IConfiguration configuration,
        ILogger<Program> logger,
        CancellationToken cancellationToken
    )
    {
        var (changes, validationError) = Validate(request);
        if (validationError is not null)
        {
            return Results.Json(
                new ErrorResponse("InvalidScenario", validationError),
                statusCode: 400
            );
        }

        var removedIds = changes!
            .Where(change => change.ChangeType != "add")
            .Select(change => change.PlaygroundId!.Value)
            .Distinct()
            .ToArray();
        var addChanges = changes
            .Select((change, index) => (Change: change, Index: index))
            .Where(item => item.Change.ChangeType == "add")
            .ToList();

        await using var connection = await dataSource.OpenConnectionAsync(cancellationToken);

        if (removedIds.Length > 0)
        {
            var existing = (
                await connection.QueryAsync<long>(
                    "SELECT id FROM playground WHERE id = ANY(@ids)",
                    new { ids = removedIds }
                )
            ).ToHashSet();
            var missing = removedIds.Where(id => !existing.Contains(id)).ToArray();
            if (missing.Length > 0)
            {
                return Results.Json(
                    new ErrorResponse(
                        "NotFound",
                        $"Playground(s) {string.Join(", ", missing)} were not found."
                    ),
                    statusCode: 404
                );
            }
        }

        var valhallaUrl = (configuration["VALHALLA_URL"] ?? "http://valhalla:8002").TrimEnd('/');
        var addGeojson = new List<string>();
        var addMinutes = new List<short>();
        var isochroneFeatures = new List<Dictionary<string, object?>>();
        if (addChanges.Count > 0)
        {
            using var client = httpClientFactory.CreateClient();
            client.Timeout = TimeSpan.FromSeconds(120);
            foreach (var (change, index) in addChanges)
            {
                var (contours, error) = await FetchIsochronesAsync(
                    client,
                    valhallaUrl,
                    change.Lon!.Value,
                    change.Lat!.Value,
                    cancellationToken
                );
                if (contours is null)
                {
                    logger.LogWarning(
                        "Valhalla isochrone failed for add change {Index}: {Error}",
                        index,
                        error
                    );
                    return Results.Json(
                        new ErrorResponse(
                            "ValhallaError",
                            $"Isochrone computation failed for add change #{index + 1}: {error}"
                        ),
                        statusCode: 502
                    );
                }
                foreach (var minutes in Thresholds)
                {
                    var geometry = contours[minutes];
                    addGeojson.Add(geometry.GetRawText());
                    addMinutes.Add((short)minutes);
                    isochroneFeatures.Add(
                        new Dictionary<string, object?>
                        {
                            ["type"] = "Feature",
                            ["id"] = $"add-{index}-{minutes}",
                            ["geometry"] = JsonHelpers.ParseRequired(geometry.GetRawText()),
                            ["properties"] = new Dictionary<string, object?>
                            {
                                ["changeType"] = "add",
                                ["minutes"] = minutes,
                                ["label"] = change.Label,
                            },
                        }
                    );
                }
            }
        }

        var parameters = new
        {
            removed = removedIds,
            addGeojson = addGeojson.ToArray(),
            addMinutes = addMinutes.ToArray(),
        };

        var scenarioKpiRows = (
            await connection.QueryAsync<ScenarioKpiRow>(ScenarioKpiSql, parameters)
        ).ToList();
        var diffRows = (
            await connection.QueryAsync<ScenarioDiffRow>(ScenarioDiffSql, parameters)
        ).ToList();
        var districtRows = (
            await connection.QueryAsync<DistrictPopulationRow>(DistrictPopulationSql)
        ).ToList();
        var totals = await connection.QuerySingleAsync<PopulationTotalsRow>(CityTotalsSql);

        var baseline = await RestEndpoints.BuildKpiResponseAsync(connection);
        var scenario = BuildKpiResponse(scenarioKpiRows, districtRows, totals, baseline.Meta);
        var diffs = BuildDiffs(diffRows);
        var changeResults = changes
            .Select(change => new ScenarioChangeResult(change.ChangeType, change.PlaygroundId, change.Label))
            .ToList();

        Dictionary<string, object?>? newIsochrones =
            isochroneFeatures.Count == 0
                ? null
                : new()
                {
                    ["type"] = "FeatureCollection",
                    ["features"] = isochroneFeatures,
                    ["numberMatched"] = isochroneFeatures.Count,
                    ["numberReturned"] = isochroneFeatures.Count,
                    ["timeStamp"] = DateTime.UtcNow,
                    ["links"] = Array.Empty<OgcLink>(),
                };

        return Results.Json(
            new ScenarioSimulationResponse(
                request!.Name,
                baseline,
                scenario,
                diffs,
                changeResults,
                newIsochrones
            )
        );
    }

    private static (List<ScenarioChangeRequest>? Changes, string? Error) Validate(
        ScenarioSimulationRequest? request
    )
    {
        if (request?.Changes is null || request.Changes.Count == 0)
        {
            return (null, "The request must contain at least one change.");
        }
        if (request.Changes.Count > MaxChanges)
        {
            return (null, $"At most {MaxChanges} changes are allowed per scenario.");
        }

        var normalized = new List<ScenarioChangeRequest>();
        foreach (var change in request.Changes)
        {
            if (change is null)
            {
                return (null, "Each change must be an object.");
            }
            var changeType = change.ChangeType?.Trim().ToLowerInvariant();
            switch (changeType)
            {
                case "add":
                    if (
                        change.Lon is null
                        || change.Lat is null
                        || !double.IsFinite(change.Lon.Value)
                        || !double.IsFinite(change.Lat.Value)
                    )
                    {
                        return (null, "An 'add' change requires finite lon and lat (WGS84).");
                    }
                    if (
                        change.Lon < -180
                        || change.Lon > 180
                        || change.Lat < -90
                        || change.Lat > 90
                    )
                    {
                        return (
                            null,
                            "An 'add' change requires lon in [-180, 180] and lat in [-90, 90]."
                        );
                    }
                    normalized.Add(
                        new ScenarioChangeRequest("add", null, change.Lon, change.Lat, change.Label)
                    );
                    break;
                case "remove":
                case "close":
                    if (change.PlaygroundId is null || change.PlaygroundId <= 0)
                    {
                        return (null, $"A '{changeType}' change requires a positive playgroundId.");
                    }
                    normalized.Add(
                        new ScenarioChangeRequest(
                            changeType,
                            change.PlaygroundId,
                            null,
                            null,
                            change.Label
                        )
                    );
                    break;
                default:
                    return (null, "changeType must be 'add', 'remove' or 'close'.");
            }
        }
        return (normalized, null);
    }

    private static async Task<(Dictionary<int, JsonElement>? Contours, string? Error)> FetchIsochronesAsync(
        HttpClient client,
        string baseUrl,
        double lon,
        double lat,
        CancellationToken cancellationToken
    )
    {
        var payload = new
        {
            locations = new[] { new { lat, lon } },
            costing = "pedestrian",
            costing_options = new { pedestrian = new { walking_speed = WalkingSpeedKmh } },
            contours = Thresholds
                .Select(minutes => new { time = minutes, color = ContourColors[minutes] })
                .ToArray(),
            polygons = true,
        };

        HttpResponseMessage response;
        try
        {
            response = await client.PostAsJsonAsync(
                $"{baseUrl}/isochrone",
                payload,
                cancellationToken
            );
        }
        catch (Exception exception) when (exception is HttpRequestException or TaskCanceledException)
        {
            return (null, $"request error: {exception.Message}");
        }

        using (response)
        {
            var body = await response.Content.ReadAsStringAsync(cancellationToken);
            if (!response.IsSuccessStatusCode)
            {
                return (
                    null,
                    $"HTTP {(int)response.StatusCode}: {body[..Math.Min(body.Length, 300)]}"
                );
            }

            using var document = JsonDocument.Parse(body);
            var contours = new Dictionary<int, JsonElement>();
            if (
                document.RootElement.TryGetProperty("features", out var features)
                && features.ValueKind == JsonValueKind.Array
            )
            {
                foreach (var feature in features.EnumerateArray())
                {
                    if (
                        !feature.TryGetProperty("properties", out var properties)
                        || !properties.TryGetProperty("contour", out var contour)
                    )
                    {
                        continue;
                    }
                    int minutes;
                    if (contour.ValueKind == JsonValueKind.Number)
                    {
                        minutes = (int)Math.Round(contour.GetDouble());
                    }
                    else if (!int.TryParse(contour.ToString(), out minutes))
                    {
                        continue;
                    }
                    if (
                        Thresholds.Contains(minutes)
                        && feature.TryGetProperty("geometry", out var geometry)
                        && geometry.ValueKind == JsonValueKind.Object
                    )
                    {
                        contours[minutes] = geometry.Clone();
                    }
                }
            }

            var missing = Thresholds.Where(minutes => !contours.ContainsKey(minutes)).ToArray();
            if (missing.Length > 0)
            {
                return (null, $"missing contours {string.Join(", ", missing)}");
            }
            return (contours, null);
        }
    }

    private static KpiResponse BuildKpiResponse(
        List<ScenarioKpiRow> rows,
        List<DistrictPopulationRow> districtRows,
        PopulationTotalsRow totals,
        KpiMeta meta
    )
    {
        var lookup = rows.ToLookup(row => row.Scope);
        var cityMinutes = BuildMinutes(lookup["city"], totals.TotalPop, totals.TotalChild);
        var city = new KpiScope("city", totals.TotalPop, totals.TotalChild, cityMinutes);
        var districts = districtRows
            .Select(district =>
                new DistrictKpi(
                    district.Name,
                    district.PopTotal ?? 0,
                    district.PopChild ?? 0,
                    BuildMinutes(lookup[district.Name], district.CellPop, district.CellChild)
                )
            )
            .ToList();
        return new KpiResponse(meta, city, districts);
    }

    private static Dictionary<string, AccessBucket> BuildMinutes(
        IEnumerable<ScenarioKpiRow> rows,
        double sharePop,
        double shareChild
    )
    {
        var byMinutes = rows.ToDictionary(row => row.Minutes);
        var result = new Dictionary<string, AccessBucket>();
        foreach (var threshold in Thresholds)
        {
            byMinutes.TryGetValue(threshold, out var row);
            var coveredPop = row?.CoveredPop ?? 0;
            var coveredChild = row?.CoveredChild ?? 0;
            double? share = sharePop > 0 ? coveredPop / sharePop : null;
            double? childShare = shareChild > 0 ? coveredChild / shareChild : null;
            result[threshold.ToString(CultureInfo.InvariantCulture)] = new AccessBucket(
                coveredPop,
                coveredChild,
                share,
                childShare
            );
        }
        return result;
    }

    private static List<ScenarioDiff> BuildDiffs(List<ScenarioDiffRow> rows)
    {
        return rows
            .GroupBy(row => row.Scope)
            .Select(group =>
                new ScenarioDiff(
                    group.Key,
                    group.ToDictionary(
                        row => row.Minutes.ToString(CultureInfo.InvariantCulture),
                        row => new ScenarioThresholdDiff(
                            row.LostPop,
                            row.LostChild,
                            row.GainedPop,
                            row.GainedChild
                        )
                    )
                )
            )
            .OrderBy(diff => diff.Scope == "city" ? 0 : 1)
            .ThenBy(diff => diff.Scope, StringComparer.Ordinal)
            .ToList();
    }

    private const string ScenarioKpiSql =
        """
        WITH add_poly AS (
            SELECT t.minutes,
                   ST_Multi(
                       ST_CollectionExtract(
                           ST_MakeValid(
                               ST_Transform(
                                   ST_SetSRID(ST_GeomFromGeoJSON(t.geojson), 4326),
                                   32635
                               )
                           ),
                           3
                       )
                   ) AS geom
            FROM unnest(@addGeojson::text[], @addMinutes::smallint[]) AS t(geojson, minutes)
        ),
        add_cov AS (
            SELECT c.id AS cell_id, MIN(ap.minutes) AS minutes
            FROM pop_cell c
            JOIN add_poly ap ON c.geom && ap.geom AND ST_Contains(ap.geom, c.geom)
            GROUP BY c.id
        ),
        active AS (
            SELECT cell_id, minutes
            FROM access
            WHERE NOT (playground_id = ANY(@removed::bigint[]))
        ),
        scen AS (
            SELECT cell_id, MIN(minutes) AS minutes
            FROM (
                SELECT cell_id, minutes FROM active
                UNION ALL
                SELECT cell_id, minutes FROM add_cov
            ) combined
            GROUP BY cell_id
        ),
        scoped AS (
            SELECT c.pop_total, c.pop_child_0_14, d.name AS district_name, s.minutes
            FROM pop_cell c
            LEFT JOIN scen s ON s.cell_id = c.id
            LEFT JOIN district d ON d.id = c.district_id
        ),
        rows AS (
            SELECT 'city' AS scope,
                   t.minutes::int AS minutes,
                   SUM(sc.pop_total) AS covered_pop,
                   SUM(sc.pop_child_0_14) AS covered_child
            FROM scoped sc
            JOIN (VALUES (5), (10), (15)) AS t(minutes)
              ON sc.minutes IS NOT NULL AND sc.minutes <= t.minutes
            GROUP BY t.minutes
            UNION ALL
            SELECT sc.district_name AS scope,
                   t.minutes::int AS minutes,
                   SUM(sc.pop_total) AS covered_pop,
                   SUM(sc.pop_child_0_14) AS covered_child
            FROM scoped sc
            JOIN (VALUES (5), (10), (15)) AS t(minutes)
              ON sc.minutes IS NOT NULL AND sc.minutes <= t.minutes
            WHERE sc.district_name IS NOT NULL
            GROUP BY sc.district_name, t.minutes
        )
        SELECT scope, minutes, covered_pop, covered_child
        FROM rows
        """;

    private const string ScenarioDiffSql =
        """
        WITH add_poly AS (
            SELECT t.minutes,
                   ST_Multi(
                       ST_CollectionExtract(
                           ST_MakeValid(
                               ST_Transform(
                                   ST_SetSRID(ST_GeomFromGeoJSON(t.geojson), 4326),
                                   32635
                               )
                           ),
                           3
                       )
                   ) AS geom
            FROM unnest(@addGeojson::text[], @addMinutes::smallint[]) AS t(geojson, minutes)
        ),
        add_cov AS (
            SELECT c.id AS cell_id, MIN(ap.minutes) AS minutes
            FROM pop_cell c
            JOIN add_poly ap ON c.geom && ap.geom AND ST_Contains(ap.geom, c.geom)
            GROUP BY c.id
        ),
        active AS (
            SELECT cell_id, minutes
            FROM access
            WHERE NOT (playground_id = ANY(@removed::bigint[]))
        ),
        scen AS (
            SELECT cell_id, MIN(minutes) AS minutes
            FROM (
                SELECT cell_id, minutes FROM active
                UNION ALL
                SELECT cell_id, minutes FROM add_cov
            ) combined
            GROUP BY cell_id
        ),
        base AS (
            SELECT cell_id, MIN(minutes) AS minutes
            FROM access
            GROUP BY cell_id
        ),
        scoped AS (
            SELECT c.pop_total,
                   c.pop_child_0_14,
                   d.name AS district_name,
                   b.minutes AS base_minutes,
                   s.minutes AS scen_minutes
            FROM pop_cell c
            LEFT JOIN base b ON b.cell_id = c.id
            LEFT JOIN scen s ON s.cell_id = c.id
            LEFT JOIN district d ON d.id = c.district_id
        ),
        scopes AS (
            SELECT 'city' AS scope,
                   pop_total,
                   pop_child_0_14,
                   base_minutes,
                   scen_minutes
            FROM scoped
            UNION ALL
            SELECT district_name AS scope,
                   pop_total,
                   pop_child_0_14,
                   base_minutes,
                   scen_minutes
            FROM scoped
            WHERE district_name IS NOT NULL
        )
        SELECT s.scope,
               t.minutes::int AS minutes,
               SUM(
                   CASE
                       WHEN s.base_minutes <= t.minutes
                            AND (s.scen_minutes IS NULL OR s.scen_minutes > t.minutes)
                       THEN s.pop_total ELSE 0
                   END
               ) AS lost_pop,
               SUM(
                   CASE
                       WHEN s.base_minutes <= t.minutes
                            AND (s.scen_minutes IS NULL OR s.scen_minutes > t.minutes)
                       THEN s.pop_child_0_14 ELSE 0
                   END
               ) AS lost_child,
               SUM(
                   CASE
                       WHEN s.scen_minutes IS NOT NULL
                            AND s.scen_minutes <= t.minutes
                            AND (s.base_minutes IS NULL OR s.base_minutes > t.minutes)
                       THEN s.pop_total ELSE 0
                   END
               ) AS gained_pop,
               SUM(
                   CASE
                       WHEN s.scen_minutes IS NOT NULL
                            AND s.scen_minutes <= t.minutes
                            AND (s.base_minutes IS NULL OR s.base_minutes > t.minutes)
                       THEN s.pop_child_0_14 ELSE 0
                   END
               ) AS gained_child
        FROM scopes s
        CROSS JOIN (VALUES (5), (10), (15)) AS t(minutes)
        GROUP BY s.scope, t.minutes
        """;

    private const string DistrictPopulationSql =
        """
        SELECT d.id,
               d.name,
               d.pop_total,
               d.pop_child,
               COALESCE(SUM(c.pop_total), 0) AS cell_pop,
               COALESCE(SUM(c.pop_child_0_14), 0) AS cell_child
        FROM district d
        LEFT JOIN pop_cell c ON c.district_id = d.id
        GROUP BY d.id, d.name, d.pop_total, d.pop_child
        ORDER BY d.name
        """;

    private const string CityTotalsSql =
        """
        SELECT COALESCE(SUM(pop_total), 0) AS total_pop,
               COALESCE(SUM(pop_child_0_14), 0) AS total_child
        FROM pop_cell
        """;

    private sealed record ScenarioKpiRow(
        string Scope,
        int Minutes,
        double CoveredPop,
        double CoveredChild
    );

    private sealed record ScenarioDiffRow(
        string Scope,
        int Minutes,
        double LostPop,
        double LostChild,
        double GainedPop,
        double GainedChild
    );

    private sealed record DistrictPopulationRow(
        int Id,
        string Name,
        int? PopTotal,
        int? PopChild,
        double CellPop,
        double CellChild
    );

    private sealed record PopulationTotalsRow(double TotalPop, double TotalChild);
}
