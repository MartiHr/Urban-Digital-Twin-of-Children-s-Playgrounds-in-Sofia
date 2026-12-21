using System.Globalization;
using Dapper;
using Npgsql;

namespace PlaygroundTwin.Api;

public static class OgcEndpoints
{
    private const int DefaultLimit = 100;
    private const int MaxLimit = 50000;
    private const string Crs84 = "http://www.opengis.net/def/crs/OGC/1.3/CRS84";
    private static readonly double[] ExtentBbox = [23.05, 42.41, 23.68, 42.90];
    private static readonly string[] CollectionIds = ["playgrounds", "districts", "underserved-cells"];
    private static readonly HashSet<string> AllowedFormats = new(StringComparer.OrdinalIgnoreCase)
    {
        "json",
        "geojson",
        "application/json",
        "application/geo+json",
    };

    public static void MapOgcEndpoints(this WebApplication app)
    {
        app.MapGet("/ogc", GetLanding)
            .WithName("GetOgcLanding")
            .WithTags("OGC API - Features")
            .WithSummary("OGC API – Features landing page");

        app.MapGet("/ogc/conformance", GetConformance)
            .WithName("GetOgcConformance")
            .WithTags("OGC API - Features")
            .WithSummary("OGC API – Features conformance classes");

        app.MapGet("/ogc/collections", GetCollections)
            .WithName("GetOgcCollections")
            .WithTags("OGC API - Features")
            .WithSummary("List feature collections");

        app.MapGet("/ogc/collections/{collectionId}", GetCollection)
            .WithName("GetOgcCollection")
            .WithTags("OGC API - Features")
            .WithSummary("Collection metadata");

        app.MapGet("/ogc/collections/{collectionId}/items", GetItems)
            .WithName("GetOgcCollectionItems")
            .WithTags("OGC API - Features")
            .WithSummary("Collection features (GeoJSON FeatureCollection)");

        app.MapGet("/ogc/collections/{collectionId}/items/{featureId}", GetFeature)
            .WithName("GetOgcFeature")
            .WithTags("OGC API - Features")
            .WithSummary("Single feature by id (GeoJSON Feature)");
    }

    private static IResult GetLanding(HttpContext http)
    {
        var baseUrl = BaseUrl(http.Request);
        var payload = new Dictionary<string, object?>
        {
            ["title"] = "Sofia Playground Digital Twin — OGC API – Features",
            ["description"] =
                "Read-only OGC API – Features (Core + GeoJSON) over the Sofia playground baseline: "
                + "playgrounds (Sofia Urban Data, 2019-04-18), districts with baseline KPIs, and "
                + "100 m population cells (WorldPop estimate) without ≤10 min access.",
            ["links"] = new[]
            {
                new OgcLink($"{baseUrl}/ogc", "self", "application/json", "Landing page"),
                new OgcLink(
                    $"{baseUrl}/ogc/conformance",
                    "conformance",
                    "application/json",
                    "Conformance declaration"
                ),
                new OgcLink($"{baseUrl}/ogc/collections", "data", "application/json", "Collections"),
                new OgcLink(
                    $"{baseUrl}/swagger/v1/swagger.json",
                    "service-desc",
                    "application/vnd.oai.openapi+json;version=3.0",
                    "OpenAPI definition"
                ),
                new OgcLink($"{baseUrl}/swagger", "service-doc", "text/html", "Swagger UI"),
            },
        };
        return Results.Json(payload);
    }

    private static IResult GetConformance()
    {
        var payload = new Dictionary<string, object?>
        {
            ["conformsTo"] = new[]
            {
                "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/core",
                "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/geojson",
                "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/oas30",
            },
        };
        return Results.Json(payload);
    }

    private static IResult GetCollections(HttpContext http)
    {
        var baseUrl = BaseUrl(http.Request);
        var payload = new Dictionary<string, object?>
        {
            ["links"] = new[]
            {
                new OgcLink($"{baseUrl}/ogc/collections", "self", "application/json", "Collections"),
                new OgcLink($"{baseUrl}/ogc", "root", "application/json", "Landing page"),
            },
            ["collections"] = CollectionIds.Select(id => BuildCollection(http.Request, id)).ToArray(),
        };
        return Results.Json(payload);
    }

    private static IResult GetCollection(string collectionId, HttpContext http)
    {
        if (!CollectionIds.Contains(collectionId))
        {
            return OgcError(404, "NotFound", $"Collection '{collectionId}' was not found.");
        }
        return Results.Json(BuildCollection(http.Request, collectionId));
    }

    private static Dictionary<string, object?> BuildCollection(HttpRequest request, string collectionId)
    {
        var baseUrl = BaseUrl(request);
        var (title, description) = collectionId switch
        {
            "playgrounds" => (
                "Детски площадки",
                "1839 детски площадки в София (Sofia Urban Data, 2019-04-18) с нормализирани атрибути."
            ),
            "districts" => (
                "Райони на София",
                "24 административни района с базови KPI за достъпност за 5/10/15 минути като свойства."
            ),
            "underserved-cells" => (
                "Необслужени клетки (≤10 мин)",
                "Клетки по 100 m (WorldPop оценка) без достъп до площадка в рамките на 10 минути пеша."
            ),
            _ => (collectionId, ""),
        };
        return new Dictionary<string, object?>
        {
            ["id"] = collectionId,
            ["title"] = title,
            ["description"] = description,
            ["itemType"] = "feature",
            ["crs"] = new[] { Crs84 },
            ["extent"] = new Dictionary<string, object?>
            {
                ["spatial"] = new Dictionary<string, object?>
                {
                    ["bbox"] = new[] { ExtentBbox },
                    ["crs"] = Crs84,
                },
            },
            ["links"] = new[]
            {
                new OgcLink($"{baseUrl}/ogc/collections/{collectionId}", "self", "application/json", title),
                new OgcLink(
                    $"{baseUrl}/ogc/collections/{collectionId}/items",
                    "items",
                    "application/geo+json",
                    $"{title} — features"
                ),
            },
        };
    }

    private static async Task<IResult> GetItems(
        string collectionId,
        HttpContext http,
        NpgsqlDataSource dataSource
    )
    {
        if (!CollectionIds.Contains(collectionId))
        {
            return OgcError(404, "NotFound", $"Collection '{collectionId}' was not found.");
        }

        var request = http.Request;
        var limit = DefaultLimit;
        if (request.Query.TryGetValue("limit", out var limitValues))
        {
            if (
                !int.TryParse(
                    limitValues.ToString(),
                    NumberStyles.Integer,
                    CultureInfo.InvariantCulture,
                    out limit
                )
                || limit < 1
                || limit > MaxLimit
            )
            {
                return OgcError(
                    400,
                    "InvalidParameterValue",
                    $"Query parameter 'limit' must be an integer between 1 and {MaxLimit}."
                );
            }
        }

        var offset = 0;
        if (request.Query.TryGetValue("offset", out var offsetValues))
        {
            if (
                !int.TryParse(
                    offsetValues.ToString(),
                    NumberStyles.Integer,
                    CultureInfo.InvariantCulture,
                    out offset
                )
                || offset < 0
            )
            {
                return OgcError(
                    400,
                    "InvalidParameterValue",
                    "Query parameter 'offset' must be a non-negative integer."
                );
            }
        }

        string? format = null;
        if (request.Query.TryGetValue("f", out var formatValues))
        {
            format = formatValues.ToString().Trim();
            if (!string.IsNullOrEmpty(format) && !AllowedFormats.Contains(format))
            {
                return OgcError(
                    400,
                    "InvalidParameterValue",
                    "Query parameter 'f' must be 'json' or 'geojson'."
                );
            }
            if (format.Length == 0)
            {
                format = null;
            }
        }

        Bbox? bbox = null;
        if (request.Query.TryGetValue("bbox", out var bboxValues))
        {
            var raw = bboxValues.ToString();
            var parts = raw.Split(',', StringSplitOptions.TrimEntries);
            var validLength = parts.Length == 4 || parts.Length == 6;
            var numbers = validLength ? new double[parts.Length] : [];
            var valid =
                validLength
                && parts
                    .Select(
                        (part, index) =>
                            double.TryParse(
                                part,
                                NumberStyles.Float,
                                CultureInfo.InvariantCulture,
                                out numbers[index]
                            )
                    )
                    .All(ok => ok)
                && numbers.All(double.IsFinite);
            var zOffset = parts.Length == 6 ? 1 : 0;
            var minLon = valid ? numbers[0] : 0;
            var minLat = valid ? numbers[1] : 0;
            var maxLon = valid ? numbers[2 + zOffset] : 0;
            var maxLat = valid ? numbers[3 + zOffset] : 0;
            valid =
                valid
                && (parts.Length == 4 || numbers[2] <= numbers[5])
                && minLon >= -180
                && maxLon <= 180
                && minLat >= -90
                && maxLat <= 90
                && minLon < maxLon
                && minLat < maxLat;
            if (!valid)
            {
                return OgcError(
                    400,
                    "InvalidParameterValue",
                    "Query parameter 'bbox' must be 4 or 6 comma-separated numbers: minLon,minLat,maxLon,maxLat or minLon,minLat,minZ,maxLon,maxLat,maxZ."
                );
            }
            bbox = new Bbox(minLon, minLat, maxLon, maxLat);
        }

        await using var connection = await dataSource.OpenConnectionAsync();
        long matched;
        List<Dictionary<string, object?>> features;
        switch (collectionId)
        {
            case "playgrounds":
                (matched, features) = await QueryPlaygroundsAsync(connection, limit, offset, bbox);
                break;
            case "districts":
                (matched, features) = await QueryDistrictsAsync(connection, limit, offset, bbox);
                break;
            default:
                (matched, features) = await QueryUnderservedCellsAsync(
                    connection,
                    limit,
                    offset,
                    bbox
                );
                break;
        }

        var baseUrl = BaseUrl(request);
        var links = new List<OgcLink>
        {
            new(
                BuildItemsUrl(baseUrl, collectionId, limit, offset, bbox, format),
                "self",
                "application/geo+json",
                "This document"
            ),
            new(
                $"{baseUrl}/ogc/collections/{collectionId}",
                "collection",
                "application/json",
                "Collection"
            ),
        };
        if (offset > 0)
        {
            links.Add(
                new OgcLink(
                    BuildItemsUrl(
                        baseUrl,
                        collectionId,
                        limit,
                        Math.Max(0, offset - limit),
                        bbox,
                        format
                    ),
                    "prev",
                    "application/geo+json",
                    "Previous page"
                )
            );
        }
        if (offset + features.Count < matched)
        {
            links.Add(
                new OgcLink(
                    BuildItemsUrl(baseUrl, collectionId, limit, offset + limit, bbox, format),
                    "next",
                    "application/geo+json",
                    "Next page"
                )
            );
        }

        var payload = new Dictionary<string, object?>
        {
            ["type"] = "FeatureCollection",
            ["features"] = features,
            ["numberMatched"] = matched,
            ["numberReturned"] = features.Count,
            ["timeStamp"] = DateTime.UtcNow,
            ["links"] = links,
        };
        return Results.Json(payload, contentType: "application/geo+json");
    }

    private static async Task<IResult> GetFeature(
        string collectionId,
        string featureId,
        HttpContext http,
        NpgsqlDataSource dataSource
    )
    {
        if (!CollectionIds.Contains(collectionId))
        {
            return OgcError(404, "NotFound", $"Collection '{collectionId}' was not found.");
        }
        if (
            !long.TryParse(
                featureId,
                NumberStyles.Integer,
                CultureInfo.InvariantCulture,
                out var id
            )
        )
        {
            return OgcError(
                404,
                "NotFound",
                $"Feature '{featureId}' was not found in collection '{collectionId}'."
            );
        }

        await using var connection = await dataSource.OpenConnectionAsync();
        Dictionary<string, object?>? feature = collectionId switch
        {
            "playgrounds" => await QueryPlaygroundFeatureAsync(connection, id),
            "districts" => await QueryDistrictFeatureAsync(connection, id),
            _ => await QueryUnderservedCellFeatureAsync(connection, id),
        };
        if (feature is null)
        {
            return OgcError(
                404,
                "NotFound",
                $"Feature '{featureId}' was not found in collection '{collectionId}'."
            );
        }

        var baseUrl = BaseUrl(http.Request);
        feature["links"] = new[]
        {
            new OgcLink(
                $"{baseUrl}/ogc/collections/{collectionId}/items/{featureId}",
                "self",
                "application/geo+json",
                "This feature"
            ),
            new OgcLink(
                $"{baseUrl}/ogc/collections/{collectionId}",
                "collection",
                "application/json",
                "Collection"
            ),
        };
        return Results.Json(feature, contentType: "application/geo+json");
    }

    private static async Task<(long Matched, List<Dictionary<string, object?>> Features)> QueryPlaygroundsAsync(
        NpgsqlConnection connection,
        int limit,
        int offset,
        Bbox? bbox
    )
    {
        var where = bbox is null ? "" : "WHERE " + BboxSql("p.geom", bbox);
        var countParameters = new DynamicParameters();
        AddBboxParameters(countParameters, bbox);
        var matched = await connection.ExecuteScalarAsync<long>(
            $"SELECT count(*) FROM playground p {where}",
            countParameters
        );

        var parameters = new DynamicParameters();
        AddBboxParameters(parameters, bbox);
        parameters.Add("limit", limit);
        parameters.Add("offset", offset);
        var rows = await connection.QueryAsync<PlaygroundFeatureRow>(
            $"""
            SELECT p.id,
                   p.source_id,
                   p.district_id,
                   d.name AS district_name,
                   ST_AsGeoJSON(ST_Transform(p.geom, 4326), 6) AS geometry_json,
                   p.owner,
                   p.ownership,
                   p.area_m2,
                   array_to_json(p.age_groups)::text AS age_groups_json,
                   p.equipment::text AS equipment_json,
                   p.source,
                   p.source_date::text AS source_date,
                   p.data_origin
            FROM playground p
            LEFT JOIN district d ON d.id = p.district_id
            {where}
            ORDER BY p.id
            LIMIT @limit OFFSET @offset
            """,
            parameters
        );
        return (matched, rows.Select(MapPlayground).ToList());
    }

    private static async Task<Dictionary<string, object?>?> QueryPlaygroundFeatureAsync(
        NpgsqlConnection connection,
        long id
    )
    {
        var row = await connection.QuerySingleOrDefaultAsync<PlaygroundFeatureRow>(
            """
            SELECT p.id,
                   p.source_id,
                   p.district_id,
                   d.name AS district_name,
                   ST_AsGeoJSON(ST_Transform(p.geom, 4326), 6) AS geometry_json,
                   p.owner,
                   p.ownership,
                   p.area_m2,
                   array_to_json(p.age_groups)::text AS age_groups_json,
                   p.equipment::text AS equipment_json,
                   p.source,
                   p.source_date::text AS source_date,
                   p.data_origin
            FROM playground p
            LEFT JOIN district d ON d.id = p.district_id
            WHERE p.id = @id
            """,
            new { id }
        );
        return row is null ? null : MapPlayground(row);
    }

    private static Dictionary<string, object?> MapPlayground(PlaygroundFeatureRow row)
    {
        var properties = new Dictionary<string, object?>
        {
            ["id"] = row.Id,
            ["sourceId"] = row.SourceId,
            ["districtId"] = row.DistrictId,
            ["districtName"] = row.DistrictName,
            ["owner"] = row.Owner,
            ["ownership"] = row.Ownership,
            ["areaM2"] = row.AreaM2,
            ["ageGroups"] = JsonHelpers.ParseStringArray(row.AgeGroupsJson),
            ["equipment"] = JsonHelpers.ParseNullable(row.EquipmentJson),
            ["source"] = row.Source,
            ["sourceDate"] = row.SourceDate,
            ["dataOrigin"] = row.DataOrigin,
        };
        return Feature(row.Id, row.GeometryJson, properties);
    }

    private static async Task<(long Matched, List<Dictionary<string, object?>> Features)> QueryDistrictsAsync(
        NpgsqlConnection connection,
        int limit,
        int offset,
        Bbox? bbox
    )
    {
        var where = bbox is null ? "" : "WHERE " + BboxSql("d.geom", bbox);
        var countParameters = new DynamicParameters();
        AddBboxParameters(countParameters, bbox);
        var matched = await connection.ExecuteScalarAsync<long>(
            $"SELECT count(*) FROM district d {where}",
            countParameters
        );

        var parameters = new DynamicParameters();
        AddBboxParameters(parameters, bbox);
        parameters.Add("limit", limit);
        parameters.Add("offset", offset);
        var rows = await connection.QueryAsync<DistrictFeatureRow>(
            $"""
            SELECT d.id,
                   d.name,
                   d.pop_total,
                   d.pop_child,
                   ST_AsGeoJSON(ST_Transform(d.geom, 4326), 6) AS geometry_json,
                   k5.covered_pop AS covered_pop_5,
                   k5.covered_child AS covered_child_5,
                   k5.share AS share_5,
                   k10.covered_pop AS covered_pop_10,
                   k10.covered_child AS covered_child_10,
                   k10.share AS share_10,
                   k15.covered_pop AS covered_pop_15,
                   k15.covered_child AS covered_child_15,
                   k15.share AS share_15
            FROM district d
            LEFT JOIN kpi_baseline k5 ON k5.scope = d.name AND k5.minutes = 5
            LEFT JOIN kpi_baseline k10 ON k10.scope = d.name AND k10.minutes = 10
            LEFT JOIN kpi_baseline k15 ON k15.scope = d.name AND k15.minutes = 15
            {where}
            ORDER BY d.name
            LIMIT @limit OFFSET @offset
            """,
            parameters
        );
        return (matched, rows.Select(MapDistrict).ToList());
    }

    private static async Task<Dictionary<string, object?>?> QueryDistrictFeatureAsync(
        NpgsqlConnection connection,
        long id
    )
    {
        var row = await connection.QuerySingleOrDefaultAsync<DistrictFeatureRow>(
            """
            SELECT d.id,
                   d.name,
                   d.pop_total,
                   d.pop_child,
                   ST_AsGeoJSON(ST_Transform(d.geom, 4326), 6) AS geometry_json,
                   k5.covered_pop AS covered_pop_5,
                   k5.covered_child AS covered_child_5,
                   k5.share AS share_5,
                   k10.covered_pop AS covered_pop_10,
                   k10.covered_child AS covered_child_10,
                   k10.share AS share_10,
                   k15.covered_pop AS covered_pop_15,
                   k15.covered_child AS covered_child_15,
                   k15.share AS share_15
            FROM district d
            LEFT JOIN kpi_baseline k5 ON k5.scope = d.name AND k5.minutes = 5
            LEFT JOIN kpi_baseline k10 ON k10.scope = d.name AND k10.minutes = 10
            LEFT JOIN kpi_baseline k15 ON k15.scope = d.name AND k15.minutes = 15
            WHERE d.id = @id
            """,
            new { id }
        );
        return row is null ? null : MapDistrict(row);
    }

    private static Dictionary<string, object?> MapDistrict(DistrictFeatureRow row)
    {
        var properties = new Dictionary<string, object?>
        {
            ["id"] = row.Id,
            ["name"] = row.Name,
            ["popTotal"] = row.PopTotal,
            ["popChild"] = row.PopChild,
            ["coveredPop5"] = row.CoveredPop5,
            ["coveredChild5"] = row.CoveredChild5,
            ["share5"] = row.Share5,
            ["childShare5"] = ChildShare(row.CoveredChild5, row.PopChild),
            ["coveredPop10"] = row.CoveredPop10,
            ["coveredChild10"] = row.CoveredChild10,
            ["share10"] = row.Share10,
            ["childShare10"] = ChildShare(row.CoveredChild10, row.PopChild),
            ["coveredPop15"] = row.CoveredPop15,
            ["coveredChild15"] = row.CoveredChild15,
            ["share15"] = row.Share15,
            ["childShare15"] = ChildShare(row.CoveredChild15, row.PopChild),
        };
        return Feature(row.Id, row.GeometryJson, properties);
    }

    private static double? ChildShare(double? coveredChild, int? popChild)
    {
        return coveredChild is null || popChild is null || popChild <= 0
            ? null
            : coveredChild / popChild;
    }

    private static async Task<(
        long Matched,
        List<Dictionary<string, object?>> Features
    )> QueryUnderservedCellsAsync(
        NpgsqlConnection connection,
        int limit,
        int offset,
        Bbox? bbox
    )
    {
        var bboxFilter = bbox is null ? "" : "AND " + BboxSql("c.geom", bbox);
        const string baseWhere = """
            WHERE NOT EXISTS (
                SELECT 1 FROM access a
                WHERE a.cell_id = c.id AND a.minutes <= 10
            )
            """;
        var countParameters = new DynamicParameters();
        AddBboxParameters(countParameters, bbox);
        var matched = await connection.ExecuteScalarAsync<long>(
            $"""
            SELECT count(*)
            FROM pop_cell c
            JOIN district d ON d.id = c.district_id
            {baseWhere}
            {bboxFilter}
            """,
            countParameters
        );

        var parameters = new DynamicParameters();
        AddBboxParameters(parameters, bbox);
        parameters.Add("limit", limit);
        parameters.Add("offset", offset);
        var rows = await connection.QueryAsync<UnderservedCellRow>(
            $"""
            SELECT c.id,
                   c.pop_total,
                   c.pop_child_0_14,
                   c.district_id,
                   d.name AS district_name,
                   c.source,
                   ST_AsGeoJSON(ST_Transform(c.geom, 4326), 6) AS geometry_json
            FROM pop_cell c
            JOIN district d ON d.id = c.district_id
            {baseWhere}
            {bboxFilter}
            ORDER BY c.id
            LIMIT @limit OFFSET @offset
            """,
            parameters
        );
        return (matched, rows.Select(MapUnderservedCell).ToList());
    }

    private static async Task<Dictionary<string, object?>?> QueryUnderservedCellFeatureAsync(
        NpgsqlConnection connection,
        long id
    )
    {
        var row = await connection.QuerySingleOrDefaultAsync<UnderservedCellRow>(
            """
            SELECT c.id,
                   c.pop_total,
                   c.pop_child_0_14,
                   c.district_id,
                   d.name AS district_name,
                   c.source,
                   ST_AsGeoJSON(ST_Transform(c.geom, 4326), 6) AS geometry_json
            FROM pop_cell c
            JOIN district d ON d.id = c.district_id
            WHERE c.id = @id
              AND NOT EXISTS (
                  SELECT 1 FROM access a
                  WHERE a.cell_id = c.id AND a.minutes <= 10
              )
            """,
            new { id }
        );
        return row is null ? null : MapUnderservedCell(row);
    }

    private static Dictionary<string, object?> MapUnderservedCell(UnderservedCellRow row)
    {
        var properties = new Dictionary<string, object?>
        {
            ["id"] = row.Id,
            ["popTotal"] = row.PopTotal,
            ["popChild014"] = row.PopChild014,
            ["districtId"] = row.DistrictId,
            ["districtName"] = row.DistrictName,
            ["source"] = row.Source,
        };
        return Feature(row.Id, row.GeometryJson, properties);
    }

    private static Dictionary<string, object?> Feature(
        long id,
        string? geometryJson,
        Dictionary<string, object?> properties
    )
    {
        return new Dictionary<string, object?>
        {
            ["type"] = "Feature",
            ["id"] = id,
            ["geometry"] = JsonHelpers.ParseRequired(geometryJson),
            ["properties"] = properties,
        };
    }

    private static string BaseUrl(HttpRequest request)
    {
        return $"{request.Scheme}://{request.Host}{request.PathBase}";
    }

    private static string BuildItemsUrl(
        string baseUrl,
        string collectionId,
        int limit,
        int offset,
        Bbox? bbox,
        string? format
    )
    {
        var url = $"{baseUrl}/ogc/collections/{collectionId}/items?limit={limit}&offset={offset}";
        if (bbox is not null)
        {
            url += string.Format(
                CultureInfo.InvariantCulture,
                "&bbox={0},{1},{2},{3}",
                bbox.MinLon,
                bbox.MinLat,
                bbox.MaxLon,
                bbox.MaxLat
            );
        }
        if (!string.IsNullOrEmpty(format))
        {
            url += $"&f={Uri.EscapeDataString(format)}";
        }
        return url;
    }

    private static void AddBboxParameters(DynamicParameters parameters, Bbox? bbox)
    {
        if (bbox is null)
        {
            return;
        }
        parameters.Add("minLon", bbox.MinLon);
        parameters.Add("minLat", bbox.MinLat);
        parameters.Add("maxLon", bbox.MaxLon);
        parameters.Add("maxLat", bbox.MaxLat);
    }

    private static string BboxSql(string column, Bbox? bbox)
    {
        if (bbox is null)
        {
            return "";
        }
        return $"""
            {column} && ST_Transform(ST_MakeEnvelope(@minLon, @minLat, @maxLon, @maxLat, 4326), 32635)
            AND ST_Intersects({column}, ST_Transform(ST_MakeEnvelope(@minLon, @minLat, @maxLon, @maxLat, 4326), 32635))
            """;
    }

    private static IResult OgcError(int statusCode, string code, string description)
    {
        return Results.Json(
            new Dictionary<string, object?> { ["code"] = code, ["description"] = description },
            statusCode: statusCode
        );
    }

    private sealed record Bbox(double MinLon, double MinLat, double MaxLon, double MaxLat);

    private sealed record PlaygroundFeatureRow(
        long Id,
        string SourceId,
        int? DistrictId,
        string? DistrictName,
        string? GeometryJson,
        string? Owner,
        string? Ownership,
        double? AreaM2,
        string? AgeGroupsJson,
        string? EquipmentJson,
        string Source,
        string? SourceDate,
        string DataOrigin
    );

    private sealed record DistrictFeatureRow(
        int Id,
        string Name,
        int? PopTotal,
        int? PopChild,
        string? GeometryJson,
        double? CoveredPop5,
        double? CoveredChild5,
        double? Share5,
        double? CoveredPop10,
        double? CoveredChild10,
        double? Share10,
        double? CoveredPop15,
        double? CoveredChild15,
        double? Share15
    );

    private sealed record UnderservedCellRow(
        long Id,
        double PopTotal,
        double PopChild014,
        int? DistrictId,
        string? DistrictName,
        string? Source,
        string? GeometryJson
    );
}
