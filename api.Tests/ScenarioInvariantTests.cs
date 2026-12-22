using System.Net;
using System.Text.Json;

namespace PlaygroundTwin.Api.Tests;

public sealed class ScenarioInvariantTests : IClassFixture<ApiFixture>
{
    private const int PlaygroundId = 1831;
    private readonly HttpClient _client;

    public ScenarioInvariantTests(ApiFixture fixture)
    {
        _client = fixture.Client;
    }

    private Task<JsonElement> SimulateAsync(object change) =>
        _client.PostOkAsync("/api/scenarios/simulate", new { changes = new[] { change } });

    private static JsonElement GetScope(JsonElement kpi, string scope) =>
        scope == "city"
            ? kpi.GetProperty("city")
            : kpi.GetProperty("districts")
                .EnumerateArray()
                .Single(district => district.GetProperty("name").GetString() == scope);

    private static string[] ScopeNames(JsonElement kpi) =>
        new[] { "city" }
            .Concat(
                kpi.GetProperty("districts")
                    .EnumerateArray()
                    .Select(district => district.GetProperty("name").GetString()!)
            )
            .ToArray();

    private static JsonElement GetDiff(JsonElement response, string scope, int minutes) =>
        response.GetProperty("diffs")
            .EnumerateArray()
            .Single(diff => diff.GetProperty("scope").GetString() == scope)
            .GetProperty("thresholds")
            .GetProperty(minutes.ToString());

    private static void AssertCoverageDirection(
        JsonElement response,
        bool allowGains,
        bool allowLosses
    )
    {
        var baseline = response.GetProperty("baseline");
        var scenario = response.GetProperty("scenario");
        foreach (var scope in ScopeNames(baseline))
        {
            var baselineScope = GetScope(baseline, scope);
            var scenarioScope = GetScope(scenario, scope);
            Assert.Equal(
                baselineScope.GetProperty("population").GetDouble(),
                scenarioScope.GetProperty("population").GetDouble(),
                6
            );
            foreach (var minutes in new[] { 5, 10, 15 })
            {
                var baselineBucket = baselineScope
                    .GetProperty("minutes")
                    .GetProperty(minutes.ToString());
                var scenarioBucket = scenarioScope
                    .GetProperty("minutes")
                    .GetProperty(minutes.ToString());
                var baselinePop = baselineBucket.GetProperty("coveredPop").GetDouble();
                var scenarioPop = scenarioBucket.GetProperty("coveredPop").GetDouble();
                var baselineChild = baselineBucket.GetProperty("coveredChild").GetDouble();
                var scenarioChild = scenarioBucket.GetProperty("coveredChild").GetDouble();

                var diff = GetDiff(response, scope, minutes);
                var lostPop = diff.GetProperty("lostPop").GetDouble();
                var gainedPop = diff.GetProperty("gainedPop").GetDouble();
                var lostChild = diff.GetProperty("lostChild").GetDouble();
                var gainedChild = diff.GetProperty("gainedChild").GetDouble();

                Assert.Equal(Math.Max(baselinePop - scenarioPop, 0), lostPop, 6);
                Assert.Equal(Math.Max(scenarioPop - baselinePop, 0), gainedPop, 6);
                Assert.Equal(Math.Max(baselineChild - scenarioChild, 0), lostChild, 6);
                Assert.Equal(Math.Max(scenarioChild - baselineChild, 0), gainedChild, 6);
                Assert.True(lostPop >= -1e-6 && lostChild >= -1e-6);
                Assert.True(gainedPop >= -1e-6 && gainedChild >= -1e-6);

                if (!allowLosses)
                {
                    Assert.True(
                        scenarioPop >= baselinePop - 1e-6,
                        $"{scope} {minutes}: coverage decreased"
                    );
                    Assert.True(
                        scenarioChild >= baselineChild - 1e-6,
                        $"{scope} {minutes}: child coverage decreased"
                    );
                    Assert.InRange(lostPop, 0, 1e-6);
                    Assert.InRange(lostChild, 0, 1e-6);
                }
                if (!allowGains)
                {
                    Assert.True(
                        scenarioPop <= baselinePop + 1e-6,
                        $"{scope} {minutes}: coverage increased"
                    );
                    Assert.True(
                        scenarioChild <= baselineChild + 1e-6,
                        $"{scope} {minutes}: child coverage increased"
                    );
                    Assert.InRange(gainedPop, 0, 1e-6);
                    Assert.InRange(gainedChild, 0, 1e-6);
                }
            }
        }
    }

    [Fact]
    public async Task Scenario_baseline_matches_kpi_and_scenario_is_stateless()
    {
        var kpiBefore = await _client.GetJsonAsync("/api/kpi");
        var removeResponse = await SimulateAsync(
            new { changeType = "remove", playgroundId = PlaygroundId }
        );
        JsonAssert.Equivalent(kpiBefore, removeResponse.GetProperty("baseline"));

        var addResponse = await SimulateAsync(
            new { changeType = "add", lon = 23.407916, lat = 42.63875 }
        );
        JsonAssert.Equivalent(kpiBefore, addResponse.GetProperty("baseline"));

        var kpiAfter = await _client.GetJsonAsync("/api/kpi");
        JsonAssert.Equivalent(kpiBefore, kpiAfter);
    }

    [Fact]
    public async Task Remove_matches_criticality_and_never_increases_coverage()
    {
        var response = await SimulateAsync(
            new { changeType = "remove", playgroundId = PlaygroundId }
        );
        AssertCoverageDirection(response, allowGains: false, allowLosses: true);

        var detail = await _client.GetJsonAsync($"/api/playgrounds/{PlaygroundId}");
        var criticality10 = detail.GetProperty("computed").GetProperty("criticality10");
        var cityDiff10 = GetDiff(response, "city", 10);
        Assert.Equal(
            criticality10.GetProperty("population").GetDouble(),
            cityDiff10.GetProperty("lostPop").GetDouble(),
            2
        );
        Assert.Equal(
            criticality10.GetProperty("children014").GetDouble(),
            cityDiff10.GetProperty("lostChild").GetDouble(),
            2
        );
        Assert.True(cityDiff10.GetProperty("lostPop").GetDouble() > 0);
    }

    [Fact]
    public async Task Close_equals_remove_and_duplicate_remove_is_idempotent()
    {
        var removeResponse = await SimulateAsync(
            new { changeType = "remove", playgroundId = PlaygroundId }
        );
        var closeResponse = await SimulateAsync(
            new { changeType = "close", playgroundId = PlaygroundId }
        );
        JsonAssert.Equivalent(
            removeResponse.GetProperty("scenario"),
            closeResponse.GetProperty("scenario")
        );
        JsonAssert.Equivalent(
            removeResponse.GetProperty("diffs"),
            closeResponse.GetProperty("diffs")
        );

        var duplicateResponse = await _client.PostOkAsync(
            "/api/scenarios/simulate",
            new
            {
                changes = new[]
                {
                    new { changeType = "remove", playgroundId = PlaygroundId },
                    new { changeType = "remove", playgroundId = PlaygroundId },
                },
            }
        );
        JsonAssert.Equivalent(
            removeResponse.GetProperty("scenario"),
            duplicateResponse.GetProperty("scenario")
        );
        JsonAssert.Equivalent(
            removeResponse.GetProperty("diffs"),
            duplicateResponse.GetProperty("diffs")
        );
    }

    [Fact]
    public async Task Add_never_decreases_coverage_returns_isochrones_and_is_deterministic()
    {
        var change = new { changeType = "add", lon = 23.407916, lat = 42.63875 };
        var first = await SimulateAsync(change);
        var second = await SimulateAsync(change);
        JsonAssert.Equivalent(first, second);
        AssertCoverageDirection(first, allowGains: true, allowLosses: false);

        var cityDiff10 = GetDiff(first, "city", 10);
        Assert.True(
            cityDiff10.GetProperty("gainedPop").GetDouble() > 0,
            "adding a playground should gain coverage"
        );
        Assert.True(cityDiff10.GetProperty("gainedChild").GetDouble() > 0);

        var isochrones = first.GetProperty("newIsochrones").GetProperty("features");
        Assert.Equal(3, isochrones.GetArrayLength());
        var minutes = isochrones
            .EnumerateArray()
            .Select(feature => feature.GetProperty("properties").GetProperty("minutes").GetInt32())
            .OrderBy(value => value)
            .ToArray();
        Assert.Equal(new[] { 5, 10, 15 }, minutes);
        foreach (var feature in isochrones.EnumerateArray())
        {
            var properties = feature.GetProperty("properties");
            Assert.Equal("add", properties.GetProperty("changeType").GetString());
            var geometry = feature.GetProperty("geometry");
            Assert.Contains(geometry.GetProperty("type").GetString(), new[] { "Polygon", "MultiPolygon" });
            Assert.True(geometry.GetProperty("coordinates").GetArrayLength() > 0);
        }
    }

    [Fact]
    public async Task Validation_rejects_invalid_scenarios()
    {
        var (emptyStatus, emptyBody) = await _client.PostJsonAsync(
            "/api/scenarios/simulate",
            new { changes = Array.Empty<object>() }
        );
        Assert.Equal(HttpStatusCode.BadRequest, emptyStatus);
        Assert.Equal("InvalidScenario", emptyBody.GetProperty("error").GetString());

        var (missingCoordsStatus, missingCoordsBody) = await _client.PostJsonAsync(
            "/api/scenarios/simulate",
            new { changes = new[] { new { changeType = "add" } } }
        );
        Assert.Equal(HttpStatusCode.BadRequest, missingCoordsStatus);
        Assert.Equal("InvalidScenario", missingCoordsBody.GetProperty("error").GetString());

        var (badLatStatus, _) = await _client.PostJsonAsync(
            "/api/scenarios/simulate",
            new
            {
                changes = new[]
                {
                    new { changeType = "add", lon = 23.4, lat = 91.0 },
                },
            }
        );
        Assert.Equal(HttpStatusCode.BadRequest, badLatStatus);

        var (unknownStatus, unknownBody) = await _client.PostJsonAsync(
            "/api/scenarios/simulate",
            new
            {
                changes = new[]
                {
                    new { changeType = "remove", playgroundId = 999999999 },
                },
            }
        );
        Assert.Equal(HttpStatusCode.NotFound, unknownStatus);
        Assert.Equal("NotFound", unknownBody.GetProperty("error").GetString());

        var (unknownCloseStatus, _) = await _client.PostJsonAsync(
            "/api/scenarios/simulate",
            new
            {
                changes = new[]
                {
                    new { changeType = "close", playgroundId = 999999999 },
                },
            }
        );
        Assert.Equal(HttpStatusCode.NotFound, unknownCloseStatus);

        var (badTypeStatus, badTypeBody) = await _client.PostJsonAsync(
            "/api/scenarios/simulate",
            new { changes = new[] { new { changeType = "bogus", playgroundId = 1 } } }
        );
        Assert.Equal(HttpStatusCode.BadRequest, badTypeStatus);
        Assert.Equal("InvalidScenario", badTypeBody.GetProperty("error").GetString());

        var tooManyStatus = await _client.PostJsonAsync(
            "/api/scenarios/simulate",
            new
            {
                changes = Enumerable
                    .Range(1, 101)
                    .Select(id => new { changeType = "remove", playgroundId = id })
                    .ToArray(),
            }
        );
        Assert.Equal(HttpStatusCode.BadRequest, tooManyStatus.Status);
        Assert.Equal("InvalidScenario", tooManyStatus.Body.GetProperty("error").GetString());
    }
}
