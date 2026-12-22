using System.Text.Json;

namespace PlaygroundTwin.Api;

public sealed record HealthResponse(string Status, string Database, DateTime Timestamp);

public sealed record ErrorResponse(string Error, string Message);

public sealed record AccessBucket(
    double CoveredPop,
    double CoveredChild,
    double? Share,
    double? ChildShare
);

public sealed record KpiMeta(
    string SourceDate,
    string PopulationSource,
    double WalkingSpeedKmh,
    int[] ThresholdsMinutes,
    string Notes
);

public sealed record KpiScope(
    string Scope,
    double Population,
    double Children014,
    Dictionary<string, AccessBucket> Minutes
);

public sealed record DistrictKpi(
    string Name,
    double Population,
    double Children014,
    Dictionary<string, AccessBucket> Minutes
);

public sealed record KpiResponse(
    KpiMeta Meta,
    KpiScope City,
    List<DistrictKpi> Districts
);

public sealed record DistrictRef(int Id, string Name);

public sealed record NormalizedPlayground(
    string? Owner,
    string? Ownership,
    double? AreaM2,
    string[]? AgeGroups,
    JsonElement? Equipment
);

public sealed record PlaygroundAccess(int Cells, double Population, double Children014);

public sealed record PlaygroundComputed(
    Dictionary<string, PlaygroundAccess> Access,
    PlaygroundAccess Criticality10,
    double? NearestOtherPlaygroundM
);

public sealed record PlaygroundDetail(
    long Id,
    string SourceId,
    DistrictRef? District,
    double Lon,
    double Lat,
    JsonElement Geometry,
    JsonElement Attributes,
    NormalizedPlayground Normalized,
    string Source,
    string? SourceDate,
    string DataOrigin,
    PlaygroundComputed Computed
);

public sealed record OgcLink(string Href, string Rel, string? Type = null, string? Title = null);

public sealed record ScenarioChangeRequest(
    string ChangeType,
    long? PlaygroundId,
    double? Lon,
    double? Lat,
    string? Label
);

public sealed record ScenarioSimulationRequest(string? Name, List<ScenarioChangeRequest>? Changes);

public sealed record ScenarioChangeResult(string ChangeType, long? PlaygroundId, string? Label);

public sealed record ScenarioThresholdDiff(
    double LostPop,
    double LostChild,
    double GainedPop,
    double GainedChild
);

public sealed record ScenarioDiff(
    string Scope,
    Dictionary<string, ScenarioThresholdDiff> Thresholds
);

public sealed record ScenarioSimulationResponse(
    string? Name,
    KpiResponse Baseline,
    KpiResponse Scenario,
    List<ScenarioDiff> Diffs,
    List<ScenarioChangeResult> Changes,
    object? NewIsochrones
);

public sealed record RecommendationWeightsRequest(double? DeltaPop, double? DeltaTime, double? Equity);

public sealed record RecommendationsRequest(int? Count, RecommendationWeightsRequest? Weights);

public sealed record RecommendationWeights(double DeltaPop, double DeltaTime, double Equity);

public sealed record RecommendationsMeta(int Count, RecommendationWeights Weights);

public sealed record Recommendation(
    long Id,
    double Lon,
    double Lat,
    double DeltaPop,
    double DeltaChild,
    double DeltaTime,
    double Equity,
    double Score,
    string Explanation,
    double? DistanceToNearestExistingPlaygroundM
);

public sealed record RecommendationsResponse(
    RecommendationsMeta Meta,
    List<Recommendation> Recommendations,
    string Warning
);

public static class JsonHelpers
{
    public static JsonElement ParseRequired(string? json, string fallback = "{}")
    {
        using var document = JsonDocument.Parse(string.IsNullOrWhiteSpace(json) ? fallback : json);
        return document.RootElement.Clone();
    }

    public static JsonElement? ParseNullable(string? json)
    {
        if (string.IsNullOrWhiteSpace(json))
        {
            return null;
        }
        using var document = JsonDocument.Parse(json);
        return document.RootElement.Clone();
    }

    public static string[]? ParseStringArray(string? json)
    {
        if (string.IsNullOrWhiteSpace(json))
        {
            return null;
        }
        return JsonSerializer.Deserialize<string[]>(json);
    }
}
