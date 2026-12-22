import type { Feature, FeatureCollection, MultiPolygon, Point, Polygon } from "geojson";

export interface OgcLink {
  href: string;
  rel: string;
  type?: string;
  title?: string;
}

export interface OgcFeatureCollection<TGeometry extends Point | MultiPolygon, TProperties>
  extends FeatureCollection<TGeometry, TProperties> {
  numberMatched: number;
  numberReturned: number;
  links: OgcLink[];
}

export interface AccessBucket {
  coveredPop: number;
  coveredChild: number;
  share: number | null;
  childShare: number | null;
}

export interface KpiMinutes {
  "5": AccessBucket;
  "10": AccessBucket;
  "15": AccessBucket;
}

export interface KpiResponse {
  meta: {
    sourceDate: string;
    populationSource: string;
    walkingSpeedKmh: number;
    thresholdsMinutes: number[];
    notes: string;
  };
  city: {
    scope: string;
    population: number;
    children014: number;
    minutes: KpiMinutes;
  };
  districts: Array<{
    name: string;
    population: number;
    children014: number;
    minutes: KpiMinutes;
  }>;
}

export interface PlaygroundProperties {
  id: number;
  sourceId: string;
  districtId: number | null;
  districtName: string | null;
  owner: string | null;
  ownership: string | null;
  areaM2: number | null;
  ageGroups: string[] | null;
  equipment: Record<string, boolean | null> | null;
  source: string;
  sourceDate: string | null;
  dataOrigin: string;
}

export interface DistrictProperties {
  id: number;
  name: string;
  popTotal: number | null;
  popChild: number | null;
  coveredPop5: number | null;
  coveredChild5: number | null;
  share5: number | null;
  childShare5: number | null;
  coveredPop10: number | null;
  coveredChild10: number | null;
  share10: number | null;
  childShare10: number | null;
  coveredPop15: number | null;
  coveredChild15: number | null;
  share15: number | null;
  childShare15: number | null;
}

export interface UnderservedCellProperties {
  id: number;
  popTotal: number;
  popChild014: number;
  districtId: number | null;
  districtName: string | null;
  source: string;
}

export interface PlaygroundAccess {
  cells: number;
  population: number;
  children014: number;
}

export interface PlaygroundDetail {
  id: number;
  sourceId: string;
  district: { id: number; name: string } | null;
  lon: number;
  lat: number;
  geometry: { type: "Point"; coordinates: [number, number] };
  attributes: Record<string, unknown>;
  normalized: {
    owner: string | null;
    ownership: string | null;
    areaM2: number | null;
    ageGroups: string[] | null;
    equipment: Record<string, boolean | null> | null;
  };
  source: string;
  sourceDate: string | null;
  dataOrigin: string;
  computed: {
    access: {
      "5": PlaygroundAccess;
      "10": PlaygroundAccess;
      "15": PlaygroundAccess;
    };
    criticality10: PlaygroundAccess;
    nearestOtherPlaygroundM: number | null;
  };
}

export type PlaygroundFeatureCollection = OgcFeatureCollection<Point, PlaygroundProperties>;
export type DistrictFeatureCollection = OgcFeatureCollection<MultiPolygon, DistrictProperties>;
export type UnderservedCellFeatureCollection = OgcFeatureCollection<Point, UnderservedCellProperties>;
export type PlaygroundFeature = Feature<Point, PlaygroundProperties>;
export type DistrictFeature = Feature<MultiPolygon, DistrictProperties>;
export type UnderservedCellFeature = Feature<Point, UnderservedCellProperties>;

export async function fetchJson<T>(url: string): Promise<T> {
  const response = await fetch(url, { headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new Error(`Заявката неуспешна (${response.status}): ${url}`);
  }
  return (await response.json()) as T;
}

export async function fetchCollection<TGeometry extends Point | MultiPolygon, TProperties>(
  collectionId: string,
  limit: number,
): Promise<OgcFeatureCollection<TGeometry, TProperties>> {
  const features: Array<Feature<TGeometry, TProperties>> = [];
  let url = `/ogc/collections/${collectionId}/items?limit=${limit}&f=json`;
  let pages = 0;
  let numberMatched = 0;
  while (url && pages < 100) {
    const page = await fetchJson<OgcFeatureCollection<TGeometry, TProperties>>(url);
    numberMatched = page.numberMatched;
    features.push(...page.features);
    const nextLink = page.links?.find((link) => link.rel === "next");
    url = nextLink?.href ?? "";
    pages += 1;
  }
  return {
    type: "FeatureCollection",
    features,
    numberMatched,
    numberReturned: features.length,
    links: [],
  };
}

export function fetchKpi(): Promise<KpiResponse> {
  return fetchJson<KpiResponse>("/api/kpi");
}

export function fetchPlaygroundDetail(id: number): Promise<PlaygroundDetail> {
  return fetchJson<PlaygroundDetail>(`/api/playgrounds/${id}`);
}

export function fetchDistricts(): Promise<DistrictFeatureCollection> {
  return fetchCollection<MultiPolygon, DistrictProperties>("districts", 100);
}

export function fetchPlaygrounds(): Promise<PlaygroundFeatureCollection> {
  return fetchCollection<Point, PlaygroundProperties>("playgrounds", 1000);
}

export function fetchUnderservedCells(): Promise<UnderservedCellFeatureCollection> {
  return fetchCollection<Point, UnderservedCellProperties>("underserved-cells", 50000);
}

export type ScenarioChangeType = "add" | "remove" | "close";

export interface ScenarioChangeRequest {
  changeType: ScenarioChangeType;
  playgroundId?: number;
  lon?: number;
  lat?: number;
  label?: string;
}

export interface ScenarioThresholdDiff {
  lostPop: number;
  lostChild: number;
  gainedPop: number;
  gainedChild: number;
}

export interface ScenarioDiff {
  scope: string;
  thresholds: Record<"5" | "10" | "15", ScenarioThresholdDiff>;
}

export interface ScenarioSimulationRequest {
  name?: string;
  changes: ScenarioChangeRequest[];
}

export interface ScenarioIsochroneProperties {
  changeType: string;
  minutes: number;
  label?: string | null;
}

export interface ScenarioSimulationResponse {
  name: string | null;
  baseline: KpiResponse;
  scenario: KpiResponse;
  diffs: ScenarioDiff[];
  changes: Array<{
    changeType: ScenarioChangeType;
    playgroundId: number | null;
    label: string | null;
  }>;
  newIsochrones: FeatureCollection<
    Polygon | MultiPolygon,
    ScenarioIsochroneProperties
  > | null;
}

export interface RecommendationWeights {
  deltaPop: number;
  deltaTime: number;
  equity: number;
}

export interface RecommendationsRequest {
  count?: number;
  weights?: Partial<RecommendationWeights>;
}

export interface Recommendation {
  id: number;
  lon: number;
  lat: number;
  deltaPop: number;
  deltaChild: number;
  deltaTime: number;
  equity: number;
  score: number;
  explanation: string;
  distanceToNearestExistingPlaygroundM: number | null;
}

export interface RecommendationsResponse {
  meta: {
    count: number;
    weights: RecommendationWeights;
  };
  recommendations: Recommendation[];
  warning: string;
}

async function postJson<T>(url: string, payload: unknown): Promise<T> {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    let message = `Заявката неуспешна (${response.status}): ${url}`;
    try {
      const body = (await response.json()) as { error?: string; message?: string };
      if (body?.message) {
        message = body.message;
      }
    } catch {
      // keep generic message when the response has no JSON body
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function simulateScenario(
  request: ScenarioSimulationRequest,
): Promise<ScenarioSimulationResponse> {
  return postJson<ScenarioSimulationResponse>("/api/scenarios/simulate", request);
}

export function fetchRecommendations(
  request: RecommendationsRequest,
): Promise<RecommendationsResponse> {
  return postJson<RecommendationsResponse>("/api/recommendations", request);
}
