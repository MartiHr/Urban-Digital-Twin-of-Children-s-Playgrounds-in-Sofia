using System.Net;

namespace PlaygroundTwin.Api.Tests;

public sealed class BaselineTests : IClassFixture<ApiFixture>
{
    private readonly HttpClient _client;

    public BaselineTests(ApiFixture fixture)
    {
        _client = fixture.Client;
    }

    [Fact]
    public async Task Kpi_has_city_and_24_districts_with_monotonic_coverage()
    {
        var kpi = await _client.GetJsonAsync("/api/kpi");
        var districts = kpi.GetProperty("districts");
        Assert.Equal(24, districts.GetArrayLength());
        Assert.Equal(
            24,
            districts.EnumerateArray().Select(d => d.GetProperty("name").GetString()).Distinct().Count()
        );

        var scopes = new List<System.Text.Json.JsonElement> { kpi.GetProperty("city") };
        scopes.AddRange(districts.EnumerateArray());
        foreach (var scope in scopes)
        {
            var population = scope.GetProperty("population").GetDouble();
            var coveredPop = -1.0;
            var coveredChild = -1.0;
            var share = -1.0;
            foreach (var threshold in new[] { "5", "10", "15" })
            {
                var bucket = scope.GetProperty("minutes").GetProperty(threshold);
                var pop = bucket.GetProperty("coveredPop").GetDouble();
                var child = bucket.GetProperty("coveredChild").GetDouble();
                var popShare = bucket.GetProperty("share").GetDouble();
                Assert.InRange(pop, 0, population + 0.51);
                Assert.InRange(child, 0, scope.GetProperty("children014").GetDouble() + 0.51);
                Assert.InRange(popShare, 0, 1.000001);
                Assert.True(pop >= coveredPop - 1e-6, "covered population must be monotonic");
                Assert.True(child >= coveredChild - 1e-6, "covered children must be monotonic");
                Assert.True(popShare >= share - 1e-9, "share must be monotonic");
                coveredPop = pop;
                coveredChild = child;
                share = popShare;
            }
        }

        var city10 = kpi.GetProperty("city").GetProperty("minutes").GetProperty("10");
        Assert.InRange(city10.GetProperty("share").GetDouble(), 0.75, 0.82);
    }

    [Fact]
    public async Task Playground_detail_contract_and_errors()
    {
        var page = await _client.GetJsonAsync("/ogc/collections/playgrounds/items?limit=1");
        var feature = page.GetProperty("features")[0];
        var id = feature.GetProperty("id").GetInt64();
        var detail = await _client.GetJsonAsync($"/api/playgrounds/{id}");

        Assert.Equal("Point", detail.GetProperty("geometry").GetProperty("type").GetString());
        Assert.Equal(
            3,
            detail.GetProperty("computed").GetProperty("access").EnumerateObject().Count()
        );
        foreach (var field in new[] { "owner", "ownership", "areaM2", "ageGroups", "equipment" })
        {
            Assert.True(detail.GetProperty("normalized").TryGetProperty(field, out _), field);
        }

        await _client.GetJsonAsync("/api/playgrounds/999999999", HttpStatusCode.NotFound);
        await _client.GetJsonAsync("/api/playgrounds/abc", HttpStatusCode.BadRequest);
        await _client.GetJsonAsync("/api/playgrounds/0", HttpStatusCode.BadRequest);
    }

    [Fact]
    public async Task Ogc_collections_pagination_bbox_and_single_items()
    {
        var landing = await _client.GetJsonAsync("/ogc");
        Assert.Contains(
            landing.GetProperty("links").EnumerateArray(),
            link => link.GetProperty("rel").GetString() == "service-desc"
        );
        var conformance = await _client.GetJsonAsync("/ogc/conformance");
        Assert.Equal(3, conformance.GetProperty("conformsTo").GetArrayLength());

        var collections = await _client.GetJsonAsync("/ogc/collections");
        var ids = collections
            .GetProperty("collections")
            .EnumerateArray()
            .Select(collection => collection.GetProperty("id").GetString())
            .ToArray();
        Assert.Equal(new[] { "playgrounds", "districts", "underserved-cells" }, ids);

        var expectedCounts = new Dictionary<string, int>
        {
            ["playgrounds"] = 1839,
            ["districts"] = 24,
            ["underserved-cells"] = 42793,
        };
        foreach (var (collectionId, expectedCount) in expectedCounts)
        {
            var page = await _client.GetJsonAsync(
                $"/ogc/collections/{collectionId}/items?limit=2&offset=1"
            );
            Assert.Equal(expectedCount, page.GetProperty("numberMatched").GetInt32());
            Assert.Equal(2, page.GetProperty("numberReturned").GetInt32());
            Assert.Equal(2, page.GetProperty("features").GetArrayLength());
            var links = page.GetProperty("links")
                .EnumerateArray()
                .ToDictionary(link => link.GetProperty("rel").GetString()!, link => link);
            Assert.True(links.ContainsKey("self"));
            Assert.True(links.ContainsKey("next"));

            var feature = page.GetProperty("features")[0];
            var item = await _client.GetJsonAsync(
                $"/ogc/collections/{collectionId}/items/{feature.GetProperty("id")}"
            );
            Assert.Equal(
                feature.GetProperty("id").ToString(),
                item.GetProperty("id").ToString()
            );
        }

        var bbox = await _client.GetJsonAsync(
            "/ogc/collections/playgrounds/items?bbox=23.3,42.68,23.35,42.72&limit=100"
        );
        Assert.True(bbox.GetProperty("numberMatched").GetInt32() > 0);
        foreach (var feature in bbox.GetProperty("features").EnumerateArray())
        {
            var coordinates = feature.GetProperty("geometry").GetProperty("coordinates");
            Assert.InRange(coordinates[0].GetDouble(), 23.3, 23.35);
            Assert.InRange(coordinates[1].GetDouble(), 42.68, 42.72);
        }

        await _client.GetJsonAsync("/ogc/collections/unknown/items", HttpStatusCode.NotFound);
        await _client.GetJsonAsync("/ogc/collections/playgrounds/items?limit=0", HttpStatusCode.BadRequest);
        await _client.GetJsonAsync("/ogc/collections/playgrounds/items?offset=-1", HttpStatusCode.BadRequest);
    }

    [Fact]
    public async Task Swagger_lists_rest_and_ogc_paths()
    {
        var swagger = await _client.GetJsonAsync("/swagger/v1/swagger.json");
        var paths = swagger.GetProperty("paths");
        foreach (var path in new[]
        {
            "/api/health",
            "/api/kpi",
            "/api/playgrounds/{id}",
            "/api/scenarios/simulate",
            "/api/recommendations",
            "/ogc/collections/{collectionId}/items",
        })
        {
            Assert.True(paths.TryGetProperty(path, out _), path);
        }
    }
}
