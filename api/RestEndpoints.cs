using System.Globalization;
using System.Text.Json;
using Dapper;
using Npgsql;

namespace PlaygroundTwin.Api;

public static class RestEndpoints
{
    private const double WalkingSpeedKmh = 4.5;
    private static readonly int[] Thresholds = [5, 10, 15];

    public static void MapRestEndpoints(this WebApplication app)
    {
        app.MapGet("/api/health", GetHealth)
            .WithName("GetHealth")
            .WithTags("REST")
            .WithSummary("Service and database health")
            .Produces<HealthResponse>(200)
            .Produces<HealthResponse>(503);

        app.MapGet("/api/kpi", GetKpi)
            .WithName("GetKpi")
            .WithTags("REST")
            .WithSummary("Baseline KPIs for city and districts (5/10/15 min)")
            .Produces<KpiResponse>(200);

        app.MapGet("/api/playgrounds/{id}", GetPlayground)
            .WithName("GetPlayground")
            .WithTags("REST")
            .WithSummary("Playground details with normalized attributes and computed properties")
            .Produces<PlaygroundDetail>(200)
            .Produces<ErrorResponse>(400)
            .Produces<ErrorResponse>(404);
    }

    private static async Task<IResult> GetHealth(NpgsqlDataSource dataSource, ILogger<Program> logger)
    {
        try
        {
            await using var connection = await dataSource.OpenConnectionAsync();
            await connection.ExecuteScalarAsync<int>("SELECT 1");
            return Results.Json(new HealthResponse("ok", "ok", DateTime.UtcNow));
        }
        catch (Exception exception)
        {
            logger.LogError(exception, "Database health check failed");
            return Results.Json(new HealthResponse("degraded", "error", DateTime.UtcNow), statusCode: 503);
        }
    }

    private static async Task<IResult> GetKpi(NpgsqlDataSource dataSource)
    {
        await using var connection = await dataSource.OpenConnectionAsync();
        return Results.Json(await BuildKpiResponseAsync(connection));
    }

    internal static async Task<KpiResponse> BuildKpiResponseAsync(NpgsqlConnection connection)
    {
        var kpiRows = (
            await connection.QueryAsync<KpiRow>(
                """
                SELECT scope, minutes::int AS minutes, covered_pop, covered_child, share
                FROM kpi_baseline
                ORDER BY scope, minutes
                """
            )
        ).ToList();
        var districtRows = (
            await connection.QueryAsync<DistrictRow>(
                "SELECT id, name, pop_total, pop_child FROM district ORDER BY name"
            )
        ).ToList();
        var totals = await connection.QuerySingleAsync<TotalsRow>(
            """
            SELECT COALESCE(SUM(pop_total), 0) AS total_pop,
                   COALESCE(SUM(pop_child_0_14), 0) AS total_child
            FROM pop_cell
            """
        );

        var kpiLookup = kpiRows.ToLookup(row => row.Scope);
        var cityMinutes = BuildMinutes(kpiLookup["city"], totals.TotalPop, totals.TotalChild);
        var city = new KpiScope("city", totals.TotalPop, totals.TotalChild, cityMinutes);

        var districts = districtRows
            .Select(district =>
            {
                var population = district.PopTotal ?? 0;
                var children = district.PopChild ?? 0;
                var minutes = BuildMinutes(kpiLookup[district.Name], population, children);
                return new DistrictKpi(district.Name, population, children, minutes);
            })
            .ToList();

        var response = new KpiResponse(
            new KpiMeta(
                SourceDate: "2019-04-18",
                PopulationSource: "WorldPop R2025A 100m 2023 (estimate)",
                WalkingSpeedKmh: WalkingSpeedKmh,
                ThresholdsMinutes: Thresholds,
                Notes: "WorldPop е статистическа оценка, не преброяване; районните KPI са индикативни (виж docs/baseline_report.md)."
            ),
            city,
            districts
        );
        return response;
    }

    private static Dictionary<string, AccessBucket> BuildMinutes(
        IEnumerable<KpiRow> rows,
        double totalPop,
        double totalChild
    )
    {
        var rowsByMinutes = rows.ToDictionary(row => row.Minutes);
        var result = new Dictionary<string, AccessBucket>();
        foreach (var threshold in Thresholds)
        {
            rowsByMinutes.TryGetValue(threshold, out var row);
            var coveredPop = row?.CoveredPop ?? 0;
            var coveredChild = row?.CoveredChild ?? 0;
            double? share = row?.Share ?? (totalPop > 0 ? coveredPop / totalPop : null);
            double? childShare = totalChild > 0 ? coveredChild / totalChild : null;
            result[threshold.ToString(CultureInfo.InvariantCulture)] = new AccessBucket(
                coveredPop,
                coveredChild,
                share,
                childShare
            );
        }
        return result;
    }

    private static async Task<IResult> GetPlayground(string id, NpgsqlDataSource dataSource)
    {
        if (
            !long.TryParse(id, NumberStyles.Integer, CultureInfo.InvariantCulture, out var playgroundId)
            || playgroundId <= 0
        )
        {
            return Results.Json(
                new ErrorResponse("InvalidId", "Playground id must be a positive integer."),
                statusCode: 400
            );
        }

        await using var connection = await dataSource.OpenConnectionAsync();
        var row = await connection.QuerySingleOrDefaultAsync<PlaygroundRow>(
            """
            SELECT p.id,
                   p.source_id,
                   p.district_id,
                   d.name AS district_name,
                   ST_X(ST_Transform(p.geom, 4326)) AS lon,
                   ST_Y(ST_Transform(p.geom, 4326)) AS lat,
                   p.attributes::text AS attributes_json,
                   p.source,
                   p.source_date::text AS source_date,
                   p.data_origin,
                   p.owner,
                   p.ownership,
                   p.area_m2,
                   array_to_json(p.age_groups)::text AS age_groups_json,
                   p.equipment::text AS equipment_json
            FROM playground p
            LEFT JOIN district d ON d.id = p.district_id
            WHERE p.id = @id
            """,
            new { id = playgroundId }
        );
        if (row is null)
        {
            return Results.Json(
                new ErrorResponse("NotFound", $"Playground {playgroundId} was not found."),
                statusCode: 404
            );
        }

        var accessRows = (
            await connection.QueryAsync<PlaygroundMinutesRow>(
                """
                SELECT a.minutes::int AS minutes,
                       count(*)::int AS cells,
                       COALESCE(SUM(c.pop_total), 0) AS population,
                       COALESCE(SUM(c.pop_child_0_14), 0) AS children_0_14
                FROM access a
                JOIN pop_cell c ON c.id = a.cell_id
                WHERE a.playground_id = @id
                GROUP BY a.minutes
                """,
                new { id = playgroundId }
            )
        ).ToList();

        var access = new Dictionary<string, PlaygroundAccess>();
        foreach (var threshold in Thresholds)
        {
            var matching = accessRows.Where(item => item.Minutes <= threshold).ToList();
            access[threshold.ToString(CultureInfo.InvariantCulture)] = new PlaygroundAccess(
                matching.Sum(item => item.Cells),
                matching.Sum(item => item.Population),
                matching.Sum(item => item.Children014)
            );
        }

        var criticality = await connection.QuerySingleAsync<AggregateRow>(
            """
            WITH other_covered AS (
                SELECT DISTINCT cell_id
                FROM access
                WHERE minutes <= 10 AND playground_id <> @id
            )
            SELECT count(*)::int AS cells,
                   COALESCE(SUM(c.pop_total), 0) AS population,
                   COALESCE(SUM(c.pop_child_0_14), 0) AS children_0_14
            FROM access a
            JOIN pop_cell c ON c.id = a.cell_id
            LEFT JOIN other_covered o ON o.cell_id = a.cell_id
            WHERE a.playground_id = @id AND a.minutes <= 10 AND o.cell_id IS NULL
            """,
            new { id = playgroundId }
        );

        var nearest = await connection.ExecuteScalarAsync<double?>(
            """
            SELECT ST_Distance(p.geom, (SELECT geom FROM playground WHERE id = @id)) AS distance_m
            FROM playground p
            WHERE p.id <> @id
            ORDER BY p.geom <-> (SELECT geom FROM playground WHERE id = @id)
            LIMIT 1
            """,
            new { id = playgroundId }
        );

        var geometry = JsonSerializer.SerializeToElement(
            new Dictionary<string, object?>
            {
                ["type"] = "Point",
                ["coordinates"] = new[] { row.Lon, row.Lat },
            }
        );

        var detail = new PlaygroundDetail(
            row.Id,
            row.SourceId,
            row.DistrictId is null || row.DistrictName is null
                ? null
                : new DistrictRef(row.DistrictId.Value, row.DistrictName),
            row.Lon,
            row.Lat,
            geometry,
            JsonHelpers.ParseRequired(row.AttributesJson),
            new NormalizedPlayground(
                row.Owner,
                row.Ownership,
                row.AreaM2,
                JsonHelpers.ParseStringArray(row.AgeGroupsJson),
                JsonHelpers.ParseNullable(row.EquipmentJson)
            ),
            row.Source,
            row.SourceDate,
            row.DataOrigin,
            new PlaygroundComputed(
                access,
                new PlaygroundAccess(
                    criticality.Cells,
                    criticality.Population,
                    criticality.Children014
                ),
                nearest is null ? null : Math.Round(nearest.Value, 1)
            )
        );
        return Results.Json(detail);
    }

    private sealed record KpiRow(
        string Scope,
        int Minutes,
        double CoveredPop,
        double CoveredChild,
        double? Share
    );

    private sealed record DistrictRow(int Id, string Name, int? PopTotal, int? PopChild);

    private sealed record TotalsRow(double TotalPop, double TotalChild);

    private sealed record PlaygroundRow(
        long Id,
        string SourceId,
        int? DistrictId,
        string? DistrictName,
        double Lon,
        double Lat,
        string? AttributesJson,
        string Source,
        string? SourceDate,
        string DataOrigin,
        string? Owner,
        string? Ownership,
        double? AreaM2,
        string? AgeGroupsJson,
        string? EquipmentJson
    );

    private sealed record PlaygroundMinutesRow(
        int Minutes,
        int Cells,
        double Population,
        double Children014
    );

    private sealed record AggregateRow(int Cells, double Population, double Children014);
}
