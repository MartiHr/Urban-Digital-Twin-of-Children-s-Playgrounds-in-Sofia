using System.Globalization;
using Dapper;
using Npgsql;

namespace PlaygroundTwin.Api;

public static class RecommendationsEndpoints
{
    private const double DefaultDeltaPopWeight = 0.5;
    private const double DefaultDeltaTimeWeight = 0.2;
    private const double DefaultEquityWeight = 0.3;
    private const int DefaultCount = 5;
    private const int MaxCount = 20;
    private const double TimeHorizonMinutes = 15.0;
    private const string WarningText =
        "Препоръките са аналитични предложения и не са проверени на терен (собственост, земя, регулации).";

    public static void MapRecommendationsEndpoints(this WebApplication app)
    {
        app.MapPost("/api/recommendations", GetRecommendations)
            .WithName("getRecommendations")
            .WithTags("REST")
            .WithSummary("Greedy recommendations from candidate locations")
            .Produces<RecommendationsResponse>(200)
            .Produces<ErrorResponse>(400);
    }

    private static async Task<IResult> GetRecommendations(
        RecommendationsRequest? request,
        NpgsqlDataSource dataSource,
        CancellationToken cancellationToken
    )
    {
        var count = request?.Count ?? DefaultCount;
        if (count < 1 || count > MaxCount)
        {
            return Results.Json(
                new ErrorResponse(
                    "InvalidRequest",
                    $"count must be between 1 and {MaxCount}."
                ),
                statusCode: 400
            );
        }

        var rawWeights = new RecommendationWeights(
            request?.Weights?.DeltaPop ?? DefaultDeltaPopWeight,
            request?.Weights?.DeltaTime ?? DefaultDeltaTimeWeight,
            request?.Weights?.Equity ?? DefaultEquityWeight
        );
        if (
            !double.IsFinite(rawWeights.DeltaPop)
            || rawWeights.DeltaPop < 0
            || !double.IsFinite(rawWeights.DeltaTime)
            || rawWeights.DeltaTime < 0
            || !double.IsFinite(rawWeights.Equity)
            || rawWeights.Equity < 0
        )
        {
            return Results.Json(
                new ErrorResponse("InvalidRequest", "weights must be finite and non-negative."),
                statusCode: 400
            );
        }
        var weightSum = rawWeights.DeltaPop + rawWeights.DeltaTime + rawWeights.Equity;
        if (weightSum <= 0)
        {
            return Results.Json(
                new ErrorResponse("InvalidRequest", "At least one weight must be positive."),
                statusCode: 400
            );
        }
        var weightPop = rawWeights.DeltaPop / weightSum;
        var weightTime = rawWeights.DeltaTime / weightSum;
        var weightEquity = rawWeights.Equity / weightSum;

        await using var connection = await dataSource.OpenConnectionAsync(cancellationToken);

        var candidates = (
            await connection.QueryAsync<CandidateRow>(
                """
                SELECT c.id,
                       ST_X(ST_Transform(c.geom, 4326)) AS lon,
                       ST_Y(ST_Transform(c.geom, 4326)) AS lat,
                       (c.attributes->>'nearest_playground_m')::double precision AS nearest_m,
                       c.attributes->>'district_name' AS district_name
                FROM candidate c
                ORDER BY c.id
                """
            )
        ).ToList();

        var rows = (
            await connection.QueryAsync<CandidateCellRow>(
                """
                WITH baseline_served AS (
                    SELECT DISTINCT cell_id
                    FROM access
                    WHERE minutes <= 10
                )
                SELECT ca.candidate_id,
                       ca.cell_id,
                       ca.minutes::int AS minutes,
                       c.pop_total,
                       c.pop_child_0_14,
                       d.name AS district_name
                FROM candidate_access ca
                JOIN pop_cell c ON c.id = ca.cell_id
                LEFT JOIN district d ON d.id = c.district_id
                LEFT JOIN baseline_served bs ON bs.cell_id = ca.cell_id
                WHERE ca.minutes <= 10 AND bs.cell_id IS NULL
                """
            )
        ).ToList();

        var districtStats = (
            await connection.QueryAsync<DistrictStatRow>(
                """
                SELECT d.name,
                       COALESCE(SUM(c.pop_total), 0) AS total_pop,
                       COALESCE(SUM(c.pop_child_0_14), 0) AS total_child
                FROM district d
                LEFT JOIN pop_cell c ON c.district_id = d.id
                GROUP BY d.name
                """
            )
        ).ToDictionary(row => row.Name);

        var districtKpi10 = (
            await connection.QueryAsync<DistrictKpi10Row>(
                """
                SELECT scope,
                       covered_pop,
                       covered_child
                FROM kpi_baseline
                WHERE minutes = 10 AND scope <> 'city'
                """
            )
        ).ToDictionary(row => row.Scope);

        var rowsByCandidate = rows
            .GroupBy(row => row.CandidateId)
            .ToDictionary(group => group.Key, group => group.ToList());
        var remaining = candidates
            .Where(candidate => rowsByCandidate.ContainsKey(candidate.Id))
            .ToList();
        var servedCells = new HashSet<long>();
        var recommendations = new List<Recommendation>();

        for (var iteration = 0; iteration < count && remaining.Count > 0; iteration++)
        {
            var metrics = new List<CandidateMetrics>(remaining.Count);
            foreach (var candidate in remaining)
            {
                double deltaPop = 0;
                double deltaChild = 0;
                double timeWeighted = 0;
                var districtPop = new Dictionary<string, double>();
                foreach (var row in rowsByCandidate[candidate.Id])
                {
                    if (servedCells.Contains(row.CellId))
                    {
                        continue;
                    }
                    deltaPop += row.PopTotal;
                    deltaChild += row.PopChild014;
                    timeWeighted += row.PopTotal * (TimeHorizonMinutes - row.Minutes);
                    if (row.DistrictName is not null)
                    {
                        districtPop[row.DistrictName] =
                            districtPop.GetValueOrDefault(row.DistrictName) + row.PopTotal;
                    }
                }
                var equity = EquityFor(candidate.DistrictName, districtStats, districtKpi10);
                var deltaTime = deltaPop > 0 ? timeWeighted / deltaPop : 0;
                var districtDelta =
                    candidate.DistrictName is not null
                        ? districtPop.GetValueOrDefault(candidate.DistrictName)
                        : 0;
                metrics.Add(
                    new CandidateMetrics(candidate, deltaPop, deltaChild, deltaTime, equity, districtDelta)
                );
            }

            if (metrics.All(metric => metric.DeltaPop <= 0))
            {
                break;
            }

            var maxPop = metrics.Max(metric => metric.DeltaPop);
            var minPop = metrics.Min(metric => metric.DeltaPop);
            var maxTime = metrics.Max(metric => metric.DeltaTime);
            var minTime = metrics.Min(metric => metric.DeltaTime);
            var maxEquity = metrics.Max(metric => metric.Equity);
            var minEquity = metrics.Min(metric => metric.Equity);

            foreach (var metric in metrics)
            {
                metric.NormPop = Normalize(metric.DeltaPop, minPop, maxPop);
                metric.NormTime = Normalize(metric.DeltaTime, minTime, maxTime);
                metric.NormEquity = Normalize(metric.Equity, minEquity, maxEquity);
                metric.Score =
                    weightPop * metric.NormPop
                    + weightTime * metric.NormTime
                    + weightEquity * metric.NormEquity;
            }

            var best = metrics
                .OrderByDescending(metric => metric.Score)
                .ThenByDescending(metric => metric.DeltaPop)
                .ThenBy(metric => metric.Candidate.Id)
                .First();

            recommendations.Add(BuildRecommendation(best, districtStats, districtKpi10));
            foreach (var row in rowsByCandidate[best.Candidate.Id])
            {
                servedCells.Add(row.CellId);
            }
            remaining.Remove(best.Candidate);
        }

        return Results.Json(
            new RecommendationsResponse(
                new RecommendationsMeta(recommendations.Count, rawWeights),
                recommendations,
                WarningText
            )
        );
    }

    private static double Normalize(double value, double min, double max)
    {
        return max > min ? (value - min) / (max - min) : 0;
    }

    private static double EquityFor(
        string? districtName,
        Dictionary<string, DistrictStatRow> districtStats,
        Dictionary<string, DistrictKpi10Row> districtKpi10
    )
    {
        if (districtName is null)
        {
            return 0;
        }
        var share = Share10(districtName, districtStats, districtKpi10);
        return share.HasValue ? Math.Clamp(1 - share.Value, 0, 1) : 0;
    }

    private static double? Share10(
        string districtName,
        Dictionary<string, DistrictStatRow> districtStats,
        Dictionary<string, DistrictKpi10Row> districtKpi10
    )
    {
        if (
            !districtStats.TryGetValue(districtName, out var stat)
            || stat.TotalPop <= 0
            || !districtKpi10.TryGetValue(districtName, out var kpi)
        )
        {
            return null;
        }
        return kpi.CoveredPop / stat.TotalPop;
    }

    private static Recommendation BuildRecommendation(
        CandidateMetrics best,
        Dictionary<string, DistrictStatRow> districtStats,
        Dictionary<string, DistrictKpi10Row> districtKpi10
    )
    {
        var candidate = best.Candidate;
        var deltaPop = Math.Round(best.DeltaPop, 1);
        var deltaChild = Math.Round(best.DeltaChild, 1);
        var deltaTime = Math.Round(best.DeltaTime, 2);
        var equity = Math.Round(best.Equity, 3);
        var score = Math.Round(best.Score, 4);
        double? nearestM = candidate.NearestM.HasValue ? Math.Round(candidate.NearestM.Value, 1) : null;

        var district = candidate.DistrictName;
        var beforeShare = district is not null
            ? Share10(district, districtStats, districtKpi10)
            : null;
        double? afterShare = null;
        if (
            district is not null
            && districtStats.TryGetValue(district, out var stat)
            && stat.TotalPop > 0
        )
        {
            districtKpi10.TryGetValue(district, out var kpi);
            var coveredBefore = kpi?.CoveredPop ?? 0;
            afterShare = (coveredBefore + Math.Max(best.DistrictDeltaPop, 0)) / stat.TotalPop;
        }

        var explanation = BuildExplanation(
            district,
            deltaPop,
            deltaChild,
            deltaTime,
            beforeShare,
            afterShare,
            nearestM
        );

        return new Recommendation(
            candidate.Id,
            candidate.Lon,
            candidate.Lat,
            deltaPop,
            deltaChild,
            deltaTime,
            equity,
            score,
            explanation,
            nearestM
        );
    }

    private static string BuildExplanation(
        string? district,
        double deltaPop,
        double deltaChild,
        double deltaTime,
        double? beforeShare,
        double? afterShare,
        double? nearestM
    )
    {
        var parts = new List<string>
        {
            $"Добавяне на площадка тук обслужва допълнително {deltaPop.ToString("N0", CultureInfo.InvariantCulture)} жители и {deltaChild.ToString("N0", CultureInfo.InvariantCulture)} деца (0–14) в рамките на 10 мин.",
        };
        if (!string.IsNullOrWhiteSpace(district) && beforeShare.HasValue && afterShare.HasValue)
        {
            parts.Add(
                $"Покритие на район {district} (10 мин): {(beforeShare.Value * 100).ToString("0.0", CultureInfo.InvariantCulture)}% → {(afterShare.Value * 100).ToString("0.0", CultureInfo.InvariantCulture)}%."
            );
        }
        parts.Add(
            $"Средно подобрение на времето за новообслужените клетки: {deltaTime.ToString("0.0", CultureInfo.InvariantCulture)} мин (спрямо 15-мин хоризонт)."
        );
        parts.Add(
            nearestM.HasValue
                ? $"Разстояние до най-близката съществуваща площадка: {nearestM.Value.ToString("N0", CultureInfo.InvariantCulture)} m."
                : "Разстояние до най-близката съществуваща площадка: —."
        );
        return string.Join(" ", parts);
    }

    private sealed record CandidateRow(
        long Id,
        double Lon,
        double Lat,
        double? NearestM,
        string? DistrictName
    );

    private sealed record CandidateCellRow(
        long CandidateId,
        long CellId,
        int Minutes,
        double PopTotal,
        double PopChild014,
        string? DistrictName
    );

    private sealed record DistrictStatRow(string Name, double TotalPop, double TotalChild);

    private sealed record DistrictKpi10Row(string Scope, double CoveredPop, double CoveredChild);

    private sealed class CandidateMetrics
    {
        public CandidateMetrics(
            CandidateRow candidate,
            double deltaPop,
            double deltaChild,
            double deltaTime,
            double equity,
            double districtDeltaPop
        )
        {
            Candidate = candidate;
            DeltaPop = deltaPop;
            DeltaChild = deltaChild;
            DeltaTime = deltaTime;
            Equity = equity;
            DistrictDeltaPop = districtDeltaPop;
        }

        public CandidateRow Candidate { get; }
        public double DeltaPop { get; }
        public double DeltaChild { get; }
        public double DeltaTime { get; }
        public double Equity { get; }
        public double DistrictDeltaPop { get; }
        public double NormPop { get; set; }
        public double NormTime { get; set; }
        public double NormEquity { get; set; }
        public double Score { get; set; }
    }
}
