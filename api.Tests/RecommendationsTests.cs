using System.Net;
using System.Text.Json;

namespace PlaygroundTwin.Api.Tests;

public sealed class RecommendationsTests : IClassFixture<ApiFixture>
{
    private readonly HttpClient _client;

    public RecommendationsTests(ApiFixture fixture)
    {
        _client = fixture.Client;
    }

    private Task<JsonElement> RecommendAsync(object payload) =>
        _client.PostOkAsync("/api/recommendations", payload);

    [Fact]
    public async Task Default_ranking_is_valid_and_deterministic()
    {
        var first = await RecommendAsync(new { });
        var second = await RecommendAsync(new { });
        JsonAssert.Equivalent(first, second);

        var meta = first.GetProperty("meta");
        Assert.Equal(5, meta.GetProperty("count").GetInt32());
        Assert.Equal(0.5, meta.GetProperty("weights").GetProperty("deltaPop").GetDouble());
        Assert.Equal(0.2, meta.GetProperty("weights").GetProperty("deltaTime").GetDouble());
        Assert.Equal(0.3, meta.GetProperty("weights").GetProperty("equity").GetDouble());
        Assert.Contains(
            "не са проверени на терен",
            first.GetProperty("warning").GetString()
        );

        var recommendations = first.GetProperty("recommendations").EnumerateArray().ToArray();
        Assert.Equal(5, recommendations.Length);
        Assert.Equal(
            5,
            recommendations.Select(item => item.GetProperty("id").GetInt64()).Distinct().Count()
        );
        foreach (var item in recommendations)
        {
            Assert.True(item.GetProperty("deltaPop").GetDouble() > 0);
            Assert.True(item.GetProperty("deltaChild").GetDouble() > 0);
            Assert.True(item.GetProperty("deltaTime").GetDouble() >= 0);
            Assert.InRange(item.GetProperty("equity").GetDouble(), 0, 1);
            Assert.InRange(item.GetProperty("score").GetDouble(), 0, 1);
            Assert.True(
                item.GetProperty("distanceToNearestExistingPlaygroundM").GetDouble() >= 200
            );
            Assert.False(string.IsNullOrWhiteSpace(item.GetProperty("explanation").GetString()));
        }
    }

    [Fact]
    public async Task Custom_weights_and_count_are_applied()
    {
        var response = await RecommendAsync(
            new
            {
                count = 2,
                weights = new { deltaPop = 0.7, deltaTime = 0.2, equity = 0.1 },
            }
        );
        var meta = response.GetProperty("meta");
        Assert.Equal(2, meta.GetProperty("count").GetInt32());
        Assert.Equal(0.7, meta.GetProperty("weights").GetProperty("deltaPop").GetDouble());
        Assert.Equal(0.2, meta.GetProperty("weights").GetProperty("deltaTime").GetDouble());
        Assert.Equal(0.1, meta.GetProperty("weights").GetProperty("equity").GetDouble());
        Assert.Equal(2, response.GetProperty("recommendations").GetArrayLength());
    }

    [Fact]
    public async Task Top_recommendation_gain_matches_scenario_simulation()
    {
        var recommendations = await RecommendAsync(new { });
        var top = recommendations.GetProperty("recommendations")[0];
        var response = await _client.PostOkAsync(
            "/api/scenarios/simulate",
            new
            {
                changes = new[]
                {
                    new
                    {
                        changeType = "add",
                        lon = top.GetProperty("lon").GetDouble(),
                        lat = top.GetProperty("lat").GetDouble(),
                    },
                },
            }
        );

        var cityDiff10 = response.GetProperty("diffs")
            .EnumerateArray()
            .Single(diff => diff.GetProperty("scope").GetString() == "city")
            .GetProperty("thresholds")
            .GetProperty("10");
        Assert.InRange(
            Math.Abs(
                cityDiff10.GetProperty("gainedPop").GetDouble()
                    - top.GetProperty("deltaPop").GetDouble()
            ),
            0,
            0.06
        );
        Assert.InRange(
            Math.Abs(
                cityDiff10.GetProperty("gainedChild").GetDouble()
                    - top.GetProperty("deltaChild").GetDouble()
            ),
            0,
            0.06
        );

        var baselineShare = response.GetProperty("baseline").GetProperty("city")
            .GetProperty("minutes").GetProperty("10").GetProperty("share").GetDouble();
        var scenarioShare = response.GetProperty("scenario").GetProperty("city")
            .GetProperty("minutes").GetProperty("10").GetProperty("share").GetDouble();
        Assert.True(scenarioShare >= baselineShare - 1e-9);
    }

    [Fact]
    public async Task Validation_rejects_invalid_recommendation_requests()
    {
        foreach (var payload in new object[]
        {
            new { count = 0 },
            new { count = 21 },
            new { weights = new { deltaPop = 0.0, deltaTime = 0.0, equity = 0.0 } },
            new { weights = new { deltaPop = -1.0, deltaTime = 0.2, equity = 0.3 } },
        })
        {
            var (status, body) = await _client.PostJsonAsync("/api/recommendations", payload);
            Assert.Equal(HttpStatusCode.BadRequest, status);
            Assert.Equal("InvalidRequest", body.GetProperty("error").GetString());
        }
    }
}
