import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import * as maplibregl from "maplibre-gl";
import type { Feature, FeatureCollection, Point } from "geojson";
import {
  fetchDistricts,
  fetchKpi,
  fetchPlaygroundDetail,
  fetchPlaygrounds,
  fetchRecommendations,
  fetchUnderservedCells,
  simulateScenario,
  type DistrictFeatureCollection,
  type KpiResponse,
  type PlaygroundDetail,
  type PlaygroundFeatureCollection,
  type Recommendation,
  type RecommendationsResponse,
  type RecommendationWeights,
  type ScenarioChangeRequest,
  type ScenarioSimulationResponse,
  type UnderservedCellFeatureCollection,
} from "./api";

const SOFIA_BOUNDS: maplibregl.LngLatBoundsLike = [
  [23.05, 42.41],
  [23.68, 42.9],
];

const EQUIPMENT_LABELS: Record<string, string> = {
  lulki: "Люлки",
  igrovipanel: "Игрови панел",
  katerushka: "Катерушка",
  klatush_0_3: "Клатушка 0–3",
  klatushka_3_12: "Клатушка 3–12",
  kombsaor_0_3: "Комбинирано съоръжение 0–3",
  kombsaor_3_12: "Комбинирано съоръжение 3–12",
  pyasachnik: "Пясъчник",
  parkmebel: "Парково оборудване",
  ograda: "Ограда",
  inftabela: "Информационна табела",
};

const THRESHOLDS = ["5", "10", "15"] as const;

const DEFAULT_RECOMMENDATION_WEIGHTS: RecommendationWeights = {
  deltaPop: 0.5,
  deltaTime: 0.2,
  equity: 0.3,
};

type AddScenarioChange = {
  uid: string;
  changeType: "add";
  lon: number;
  lat: number;
  label?: string;
};

type PlaygroundScenarioChange = {
  uid: string;
  changeType: "remove" | "close";
  playgroundId: number;
  label?: string;
};

type ScenarioChange = AddScenarioChange | PlaygroundScenarioChange;

type MapInfoCardState =
  | { kind: "recommendation"; id: number; lngLat: [number, number] }
  | { kind: "playground"; playgroundId: number; lngLat: [number, number] }
  | { kind: "add"; uid: string; lngLat: [number, number] }
  | {
      kind: "affected";
      playgroundId: number;
      changeType: "close" | "remove";
      lngLat: [number, number];
    };

function toScenarioRequest(change: ScenarioChange): ScenarioChangeRequest {
  if (change.changeType === "add") {
    return {
      changeType: "add",
      lon: change.lon,
      lat: change.lat,
      label: change.label,
    };
  }
  return {
    changeType: change.changeType,
    playgroundId: change.playgroundId,
    label: change.label,
  };
}

function scenarioChangeLabel(change: ScenarioChange): string {
  if (change.changeType === "add") {
    const base = `Нова площадка (${change.lat.toFixed(5)}, ${change.lon.toFixed(5)})`;
    return change.label ? `${base} · ${change.label}` : base;
  }
  const base =
    change.changeType === "close"
      ? `Временно затворена площадка #${change.playgroundId}`
      : `Премахната площадка #${change.playgroundId}`;
  return change.label ? `${base} · ${change.label}` : base;
}

function formatSignedNumber(value: number, digits = 0): string {
  if (!Number.isFinite(value)) {
    return "—";
  }
  const tolerance = digits === 0 ? 0.05 : 0.5 * 10 ** -digits;
  if (Math.abs(value) < tolerance) {
    return formatNumber(0, digits);
  }
  return `${value > 0 ? "+" : "−"}${formatNumber(Math.abs(value), digits)}`;
}

function formatSignedPercentPoints(value: number): string {
  if (!Number.isFinite(value)) {
    return "—";
  }
  const points = value * 100;
  if (Math.abs(points) < 0.05) {
    return "0.0 pp";
  }
  return `${points > 0 ? "+" : "−"}${Math.abs(points).toFixed(1)} pp`;
}

function deltaClassName(value: number, digits = 0): string | undefined {
  const tolerance = digits === 0 ? 0.05 : 0.5 * 10 ** -digits;
  if (value > tolerance) {
    return "delta-positive";
  }
  if (value < -tolerance) {
    return "delta-negative";
  }
  return undefined;
}

function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value == null || !Number.isFinite(value)) {
    return "—";
  }
  return new Intl.NumberFormat("bg-BG", {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits,
  }).format(value);
}

function formatPercent(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) {
    return "—";
  }
  return `${(value * 100).toFixed(1)}%`;
}

function formatMeters(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) {
    return "—";
  }
  return `${formatNumber(value, 1)} m`;
}

function equipmentList(equipment: Record<string, boolean | null> | null): string[] {
  if (!equipment) {
    return [];
  }
  return Object.entries(equipment)
    .filter(([, value]) => value === true)
    .map(([key]) => EQUIPMENT_LABELS[key] ?? key);
}

function collectLonLat(values: unknown, out: Array<[number, number]>): void {
  if (!Array.isArray(values)) {
    return;
  }
  if (typeof values[0] === "number" && typeof values[1] === "number") {
    out.push([values[0], values[1]]);
    return;
  }
  for (const item of values) {
    collectLonLat(item, out);
  }
}

function MapInfoCard({
  map,
  lngLat,
  onClose,
  children,
}: {
  map: maplibregl.Map | null;
  lngLat: [number, number];
  onClose: () => void;
  children: ReactNode;
}) {
  const [position, setPosition] = useState<{
    x: number;
    y: number;
    below: boolean;
  } | null>(null);

  useEffect(() => {
    if (!map) {
      return;
    }
    const update = () => {
      const point = map.project(lngLat);
      const container = map.getContainer();
      const width = container.clientWidth;
      const height = container.clientHeight;
      const halfCard = 160;
      const x = Math.min(
        Math.max(point.x, halfCard + 12),
        Math.max(halfCard + 12, width - halfCard - 12),
      );
      setPosition({
        x,
        y: Math.min(Math.max(point.y, 0), height),
        below: point.y < 240,
      });
    };
    update();
    map.on("move", update);
    map.on("zoom", update);
    map.on("resize", update);
    return () => {
      map.off("move", update);
      map.off("zoom", update);
      map.off("resize", update);
    };
  }, [map, lngLat]);

  if (!position) {
    return null;
  }

  return (
    <div
      className={`map-info-card${position.below ? " below" : ""}`}
      style={{ left: position.x, top: position.y }}
      role="dialog"
      aria-label="Информационна карта"
    >
      <button
        type="button"
        className="icon-button map-info-close"
        onClick={onClose}
        aria-label="Затвори"
      >
        ×
      </button>
      {children}
    </div>
  );
}

function DistrictPanel({
  district,
  onClose,
}: {
  district: KpiResponse["districts"][number];
  onClose: () => void;
}) {
  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2>Район {district.name}</h2>
          <p className="muted">Базово състояние · 18.04.2019</p>
        </div>
        <button className="icon-button" onClick={onClose} aria-label="Затвори">
          ×
        </button>
      </div>

      <dl className="facts">
        <div>
          <dt>Население</dt>
          <dd>{formatNumber(district.population)}</dd>
        </div>
        <div>
          <dt>Деца 0–14</dt>
          <dd>{formatNumber(district.children014)}</dd>
        </div>
      </dl>

      <h3>Достъпност</h3>
      <table className="mini-table">
        <thead>
          <tr>
            <th>Праг</th>
            <th>Жители</th>
            <th>Дял</th>
            <th>Деца 0–14</th>
            <th>Дял деца</th>
          </tr>
        </thead>
        <tbody>
          {THRESHOLDS.map((threshold) => {
            const bucket = district.minutes[threshold];
            return (
              <tr key={threshold}>
                <td>{threshold} мин</td>
                <td>{formatNumber(bucket.coveredPop)}</td>
                <td>{formatPercent(bucket.share)}</td>
                <td>{formatNumber(bucket.coveredChild)}</td>
                <td>{formatPercent(bucket.childShare)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="hint">
        Население по 100 m клетки: WorldPop 2023 (статистическа оценка, не преброяване).
      </p>
    </section>
  );
}

function PlaygroundPanel({
  detail,
  loading,
  scenarioState,
  onClose,
  onScenarioClose,
  onScenarioRemove,
}: {
  detail: PlaygroundDetail;
  loading: boolean;
  scenarioState: "none" | "close" | "remove";
  onClose: () => void;
  onScenarioClose: () => void;
  onScenarioRemove: () => void;
}) {
  const equipment = equipmentList(detail.normalized.equipment);
  const rawAttributeCount = Object.keys(detail.attributes ?? {}).length;
  return (
    <section className="panel playground-panel" aria-busy={loading}>
      <div className="panel-header">
        <div>
          <h2>Площадка #{detail.id}</h2>
          <p className="muted">№ {detail.sourceId}</p>
        </div>
        <button className="icon-button" onClick={onClose} aria-label="Затвори">
          ×
        </button>
      </div>

      <dl className="facts">
        <div>
          <dt>Район</dt>
          <dd>{detail.district?.name ?? "—"}</dd>
        </div>
        <div>
          <dt>Координати (WGS84)</dt>
          <dd>
            {detail.lat.toFixed(5)}, {detail.lon.toFixed(5)}
          </dd>
        </div>
        <div>
          <dt>Собственик</dt>
          <dd>{detail.normalized.owner ?? "—"}</dd>
        </div>
        <div>
          <dt>Вид собственост</dt>
          <dd>{detail.normalized.ownership ?? "—"}</dd>
        </div>
        <div>
          <dt>Площ</dt>
          <dd>
            {detail.normalized.areaM2 == null
              ? "—"
              : `${formatNumber(detail.normalized.areaM2, 0)} m²`}
          </dd>
        </div>
        <div>
          <dt>Възрастови групи</dt>
          <dd>
            {detail.normalized.ageGroups?.length
              ? detail.normalized.ageGroups.join(", ")
              : "—"}
          </dd>
        </div>
      </dl>

      <h3>Сценарий</h3>
      {scenarioState === "none" ? (
        <div className="button-row">
          <button type="button" className="action-button" onClick={onScenarioClose}>
            Затвори временно
          </button>
          <button type="button" className="action-button danger" onClick={onScenarioRemove}>
            Премахни
          </button>
        </div>
      ) : (
        <p className="hint">
          Площадката е {scenarioState === "close" ? "временно затворена" : "премахната"} в
          текущия сценарий. Базовото състояние не се променя; промяната може да се махне от
          панела „Сценарий“.
        </p>
      )}

      <h3>Изчислени показатели</h3>
      <table className="mini-table">
        <thead>
          <tr>
            <th>Праг</th>
            <th>Клетки</th>
            <th>Жители</th>
            <th>Деца 0–14</th>
          </tr>
        </thead>
        <tbody>
          {THRESHOLDS.map((threshold) => {
            const bucket = detail.computed.access[threshold];
            return (
              <tr key={threshold}>
                <td>{threshold} мин</td>
                <td>{formatNumber(bucket.cells)}</td>
                <td>{formatNumber(bucket.population)}</td>
                <td>{formatNumber(bucket.children014)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="hint">
        Критичност (10 мин):{" "}
        <strong>{formatNumber(detail.computed.criticality10.population)}</strong> жители и{" "}
        <strong>{formatNumber(detail.computed.criticality10.children014)}</strong> деца 0–14
        достигат до площадка само през нея.
        <br />
        Най-близка друга площадка: <strong>{formatMeters(detail.computed.nearestOtherPlaygroundM)}</strong>.
      </p>

      <h3>Оборудване</h3>
      {equipment.length ? (
        <div className="chips">
          {equipment.map((label) => (
            <span className="chip" key={label}>
              {label}
            </span>
          ))}
        </div>
      ) : (
        <p className="muted">Няма отбелязано оборудване.</p>
      )}

      <h3>Произход</h3>
      <p className="hint">
        {detail.source} · към {detail.sourceDate ?? "—"} · тип: {detail.dataOrigin}
      </p>
      <details>
        <summary>Сурови атрибути ({rawAttributeCount})</summary>
        <pre>{JSON.stringify(detail.attributes, null, 2)}</pre>
      </details>
    </section>
  );
}

function ScenarioPanel({
  changes,
  result,
  loading,
  error,
  addMode,
  onToggleAddMode,
  onRemoveChange,
  onClear,
  onRetry,
}: {
  changes: ScenarioChange[];
  result: ScenarioSimulationResponse | null;
  loading: boolean;
  error: string | null;
  addMode: boolean;
  onToggleAddMode: () => void;
  onRemoveChange: (uid: string) => void;
  onClear: () => void;
  onRetry: () => void;
}) {
  const cityDiff = result?.diffs.find((diff) => diff.scope === "city") ?? null;

  const affectedDistricts = useMemo(() => {
    if (!result) {
      return [];
    }
    const items: Array<{
      name: string;
      baselineShare: number | null;
      scenarioShare: number | null;
      net5: number;
      net10: number;
      net15: number;
    }> = [];
    for (const diff of result.diffs) {
      if (diff.scope === "city") {
        continue;
      }
      const baselineDistrict = result.baseline.districts.find((d) => d.name === diff.scope);
      const scenarioDistrict = result.scenario.districts.find((d) => d.name === diff.scope);
      if (!baselineDistrict || !scenarioDistrict) {
        continue;
      }
      const changed = THRESHOLDS.some((threshold) => {
        const item = diff.thresholds[threshold];
        return (
          item.lostPop > 0.05 ||
          item.gainedPop > 0.05 ||
          item.lostChild > 0.05 ||
          item.gainedChild > 0.05
        );
      });
      if (!changed) {
        continue;
      }
      const net = (threshold: (typeof THRESHOLDS)[number]) =>
        diff.thresholds[threshold].gainedPop - diff.thresholds[threshold].lostPop;
      items.push({
        name: diff.scope,
        baselineShare: baselineDistrict.minutes["10"].share,
        scenarioShare: scenarioDistrict.minutes["10"].share,
        net5: net("5"),
        net10: net("10"),
        net15: net("15"),
      });
    }
    items.sort(
      (a, b) =>
        Math.max(Math.abs(b.net5), Math.abs(b.net10), Math.abs(b.net15)) -
        Math.max(Math.abs(a.net5), Math.abs(a.net10), Math.abs(a.net15)),
    );
    return items;
  }, [result]);

  return (
    <section className="panel scenario-panel" aria-busy={loading}>
      <h2>Сценарий (what-if)</h2>
      <p className="hint">
        Затваряне, премахване или добавяне на площадка само в сценария — базовото състояние
        остава непроменено. За затваряне/премахване изберете площадка на картата.
      </p>

      <div className="button-row">
        <button
          type="button"
          className={`action-button${addMode ? " active" : ""}`}
          onClick={onToggleAddMode}
        >
          {addMode ? "Кликнете на картата…" : "Добави площадка"}
        </button>
        <button
          type="button"
          className="action-button"
          onClick={onClear}
          disabled={!changes.length && !addMode}
        >
          Изчисти
        </button>
      </div>

      {addMode && (
        <p className="hint emphasis">Режим „добавяне“: кликнете на желаното място в картата.</p>
      )}

      {changes.length > 0 && (
        <ul className="change-list">
          {changes.map((change) => (
            <li key={change.uid}>
              <span>{scenarioChangeLabel(change)}</span>
              <button
                type="button"
                className="link-button"
                onClick={() => onRemoveChange(change.uid)}
                aria-label="Премахни промяната от сценария"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}

      {loading && <div className="loading">Изчисляване на сценария…</div>}
      {error && (
        <div className="error">
          {error}{" "}
          <button type="button" className="link-button" onClick={onRetry}>
            Опитай отново
          </button>
        </div>
      )}

      {result && (
        <>
          <h3>Град: базово срещу сценарий</h3>
          <div className="table-wrap">
            <table className="mini-table scenario-table">
              <thead>
                <tr>
                  <th>Праг</th>
                  <th>Базово</th>
                  <th>Сценарий</th>
                  <th>Δ жители</th>
                  <th>Δ деца</th>
                </tr>
              </thead>
              <tbody>
                {THRESHOLDS.map((threshold) => {
                  const baselineBucket = result.baseline.city.minutes[threshold];
                  const scenarioBucket = result.scenario.city.minutes[threshold];
                  const diff = cityDiff?.thresholds[threshold];
                  const netPop = (diff?.gainedPop ?? 0) - (diff?.lostPop ?? 0);
                  const netChild = (diff?.gainedChild ?? 0) - (diff?.lostChild ?? 0);
                  const shareDelta =
                    baselineBucket.share != null && scenarioBucket.share != null
                      ? scenarioBucket.share - baselineBucket.share
                      : 0;
                  return (
                    <tr key={threshold}>
                      <td>{threshold} мин</td>
                      <td>{formatPercent(baselineBucket.share)}</td>
                      <td>
                        {formatPercent(scenarioBucket.share)}
                        <small className={deltaClassName(shareDelta, 3)}>
                          {formatSignedPercentPoints(shareDelta)}
                        </small>
                      </td>
                      <td className={deltaClassName(netPop)}>{formatSignedNumber(netPop, 1)}</td>
                      <td className={deltaClassName(netChild)}>
                        {formatSignedNumber(netChild, 1)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <h3>Промени по райони</h3>
          {affectedDistricts.length > 0 ? (
            <div className="table-wrap">
              <table className="mini-table">
                <thead>
                  <tr>
                    <th>Район</th>
                    <th>10 мин (баз. → сц.)</th>
                    <th>Δ 5</th>
                    <th>Δ 10</th>
                    <th>Δ 15</th>
                  </tr>
                </thead>
                <tbody>
                  {affectedDistricts.map((item) => (
                    <tr key={item.name}>
                      <td>{item.name}</td>
                      <td>
                        {formatPercent(item.baselineShare)} → {formatPercent(item.scenarioShare)}
                      </td>
                      <td className={deltaClassName(item.net5)}>
                        {formatSignedNumber(item.net5, 1)}
                      </td>
                      <td className={deltaClassName(item.net10)}>
                        {formatSignedNumber(item.net10, 1)}
                      </td>
                      <td className={deltaClassName(item.net15)}>
                        {formatSignedNumber(item.net15, 1)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="hint">Няма засегнати райони.</p>
          )}
          <p className="hint">
            Показани са само районите с промяна. Новите изохрони (5/10/15 мин) са очертани в
            синьо на картата; новите площадки — в зелено, засегнатите — с червен кръг.
          </p>
        </>
      )}
    </section>
  );
}

function RecommendationsPanel({
  result,
  loading,
  error,
  count,
  weights,
  appliedIds,
  onChangeCount,
  onChangeWeights,
  onRequest,
  onApply,
}: {
  result: RecommendationsResponse | null;
  loading: boolean;
  error: string | null;
  count: number;
  weights: RecommendationWeights;
  appliedIds: Set<number>;
  onChangeCount: (count: number) => void;
  onChangeWeights: (weights: RecommendationWeights) => void;
  onRequest: () => void;
  onApply: (recommendation: Recommendation) => void;
}) {
  const setWeight = (key: keyof RecommendationWeights, raw: string) => {
    const value = Number(raw);
    onChangeWeights({
      ...weights,
      [key]: Number.isFinite(value) ? Math.max(0, value) : 0,
    });
  };

  return (
    <section className="panel recommendations-panel" aria-busy={loading}>
      <h2>Препоръки за нови площадки</h2>
      <p className="hint">
        Аналитични предложения по предварително изчислени кандидати (greedy избор). Оценката е
        нормализирана сума от Δ население, Δ време и равнопоставеност; теглата са регулируеми.
      </p>

      <div className="rec-controls">
        <label>
          Брой
          <select value={count} onChange={(event) => onChangeCount(Number(event.target.value))}>
            {[3, 5, 10].map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </label>
        <label>
          Δ население
          <input
            type="number"
            min="0"
            max="1"
            step="0.1"
            value={weights.deltaPop}
            onChange={(event) => setWeight("deltaPop", event.target.value)}
          />
        </label>
        <label>
          Δ време
          <input
            type="number"
            min="0"
            max="1"
            step="0.1"
            value={weights.deltaTime}
            onChange={(event) => setWeight("deltaTime", event.target.value)}
          />
        </label>
        <label>
          Равнопоставеност
          <input
            type="number"
            min="0"
            max="1"
            step="0.1"
            value={weights.equity}
            onChange={(event) => setWeight("equity", event.target.value)}
          />
        </label>
      </div>

      <button
        type="button"
        className="action-button primary"
        onClick={onRequest}
        disabled={loading}
      >
        {loading ? "Изчисляване…" : "Предложи площадки"}
      </button>

      {error && <div className="error">{error}</div>}

      {result && (
        <>
          <ol className="recommendation-list">
            {result.recommendations.map((recommendation, index) => {
              const applied = appliedIds.has(recommendation.id);
              return (
                <li key={recommendation.id} className="recommendation-item">
                  <div className="recommendation-header">
                    <strong>
                      #{index + 1} · кандидат {recommendation.id}
                    </strong>
                    <span className="score">Оценка {recommendation.score.toFixed(3)}</span>
                  </div>
                  <div className="recommendation-metrics">
                    <span>+{formatNumber(recommendation.deltaPop, 0)} жители</span>
                    <span>+{formatNumber(recommendation.deltaChild, 0)} деца</span>
                    <span>Δ време {formatNumber(recommendation.deltaTime, 1)} мин</span>
                    <span>Равнопоставеност {recommendation.equity.toFixed(2)}</span>
                  </div>
                  <p className="hint">{recommendation.explanation}</p>
                  <button
                    type="button"
                    className="action-button"
                    onClick={() => onApply(recommendation)}
                    disabled={applied}
                  >
                    {applied ? "Приложено в сценария" : "Приложи в сценария"}
                  </button>
                </li>
              );
            })}
          </ol>
          <p className="warning">{result.warning}</p>
        </>
      )}
    </section>
  );
}

export default function App() {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const layersAddedRef = useRef(false);
  const [mapLoaded, setMapLoaded] = useState(false);

  const [kpi, setKpi] = useState<KpiResponse | null>(null);
  const [districts, setDistricts] = useState<DistrictFeatureCollection | null>(null);
  const [playgrounds, setPlaygrounds] = useState<PlaygroundFeatureCollection | null>(null);
  const [underserved, setUnderserved] = useState<UnderservedCellFeatureCollection | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [showDistricts, setShowDistricts] = useState(true);
  const [showPlaygrounds, setShowPlaygrounds] = useState(true);
  const [showUnderserved, setShowUnderserved] = useState(true);
  const [showLayerPanel, setShowLayerPanel] = useState(false);

  const [selectedDetail, setSelectedDetail] = useState<PlaygroundDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [selectedDistrict, setSelectedDistrict] = useState<string | null>(null);
  const [mapCard, setMapCard] = useState<MapInfoCardState | null>(null);

  const [scenarioChanges, setScenarioChanges] = useState<ScenarioChange[]>([]);
  const [scenarioResult, setScenarioResult] = useState<ScenarioSimulationResponse | null>(null);
  const [scenarioLoading, setScenarioLoading] = useState(false);
  const [scenarioError, setScenarioError] = useState<string | null>(null);
  const [scenarioNonce, setScenarioNonce] = useState(0);
  const [addMode, setAddMode] = useState(false);
  const addModeRef = useRef(false);
  const scenarioRequestRef = useRef(0);

  const [recommendations, setRecommendations] = useState<RecommendationsResponse | null>(null);
  const [recLoading, setRecLoading] = useState(false);
  const [recError, setRecError] = useState<string | null>(null);
  const [recCount, setRecCount] = useState(5);
  const [recWeights, setRecWeights] = useState<RecommendationWeights>(
    DEFAULT_RECOMMENDATION_WEIGHTS,
  );

  useEffect(() => {
    if (!mapContainerRef.current) {
      return;
    }
    layersAddedRef.current = false;
    const map = new maplibregl.Map({
      container: mapContainerRef.current,
      style: {
        version: 8,
        sources: {
          "osm-basemap": {
            type: "raster",
            tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
            tileSize: 256,
            maxzoom: 19,
            attribution: "© OpenStreetMap contributors",
          },
        },
        layers: [
          {
            id: "background",
            type: "background",
            paint: { "background-color": "#e7edf3" },
          },
          {
            id: "osm-basemap",
            type: "raster",
            source: "osm-basemap",
            paint: { "raster-opacity": 0.85 },
          },
        ],
      },
      center: [23.3219, 42.6977],
      zoom: 11.2,
      attributionControl: false,
    });
    map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");
    map.addControl(new maplibregl.NavigationControl(), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
    map.on("load", () => setMapLoaded(true));
    mapRef.current = map;

    return () => {
      setMapLoaded(false);
      map.remove();
      mapRef.current = null;
      layersAddedRef.current = false;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function loadAll() {
      setLoading(true);
      try {
        const [kpiData, districtsData, playgroundsData, underservedData] = await Promise.all([
          fetchKpi(),
          fetchDistricts(),
          fetchPlaygrounds(),
          fetchUnderservedCells(),
        ]);
        if (cancelled) {
          return;
        }
        setKpi(kpiData);
        setDistricts(districtsData);
        setPlaygrounds(playgroundsData);
        setUnderserved(underservedData);
        setError(null);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    void loadAll();
    return () => {
      cancelled = true;
    };
  }, []);

  const selectPlayground = useCallback(async (id: number) => {
    setSelectedDistrict(null);
    setDetailLoading(true);
    try {
      const detail = await fetchPlaygroundDetail(id);
      setSelectedDetail(detail);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const addScenarioChange = useCallback((change: ScenarioChange) => {
    setScenarioChanges((prev) => {
      if (
        change.changeType !== "add" &&
        prev.some(
          (item) => item.changeType !== "add" && item.playgroundId === change.playgroundId,
        )
      ) {
        return prev;
      }
      return [...prev, change];
    });
  }, []);

  const addPlaygroundScenarioChange = useCallback(
    (changeType: "close" | "remove", playgroundId: number) => {
      addScenarioChange({
        uid: crypto.randomUUID(),
        changeType,
        playgroundId,
      });
    },
    [addScenarioChange],
  );

  const handleAddPoint = useCallback(
    (lon: number, lat: number) => {
      addScenarioChange({
        uid: crypto.randomUUID(),
        changeType: "add",
        lon: Number(lon.toFixed(6)),
        lat: Number(lat.toFixed(6)),
      });
      setAddMode(false);
    },
    [addScenarioChange],
  );

  const removeScenarioChange = useCallback((uid: string) => {
    setScenarioChanges((prev) => prev.filter((change) => change.uid !== uid));
  }, []);

  const clearScenario = useCallback(() => {
    setScenarioChanges([]);
    setAddMode(false);
  }, []);

  useEffect(() => {
    addModeRef.current = addMode;
    const map = mapRef.current;
    if (map) {
      map.getCanvas().style.cursor = addMode ? "crosshair" : "";
    }
  }, [addMode, mapLoaded]);

  const selectedPlaygroundScenarioState = useMemo<"none" | "close" | "remove">(() => {
    if (!selectedDetail) {
      return "none";
    }
    const change = scenarioChanges.find(
      (item): item is PlaygroundScenarioChange =>
        item.changeType !== "add" && item.playgroundId === selectedDetail.id,
    );
    return change ? change.changeType : "none";
  }, [selectedDetail, scenarioChanges]);

  useEffect(() => {
    if (scenarioChanges.length === 0) {
      scenarioRequestRef.current += 1;
      setScenarioResult(null);
      setScenarioLoading(false);
      setScenarioError(null);
      return;
    }
    const requestId = ++scenarioRequestRef.current;
    setScenarioLoading(true);
    setScenarioError(null);
    void simulateScenario({
      name: "Уеб сценарий",
      changes: scenarioChanges.map(toScenarioRequest),
    })
      .then((result) => {
        if (scenarioRequestRef.current === requestId) {
          setScenarioResult(result);
        }
      })
      .catch((err: unknown) => {
        if (scenarioRequestRef.current === requestId) {
          setScenarioResult(null);
          setScenarioError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (scenarioRequestRef.current === requestId) {
          setScenarioLoading(false);
        }
      });
  }, [scenarioChanges, scenarioNonce]);

  const requestRecommendations = useCallback(async () => {
    setRecLoading(true);
    setRecError(null);
    try {
      const result = await fetchRecommendations({ count: recCount, weights: recWeights });
      setRecommendations(result);
    } catch (err) {
      setRecError(err instanceof Error ? err.message : String(err));
    } finally {
      setRecLoading(false);
    }
  }, [recCount, recWeights]);

  const applyRecommendation = useCallback(
    (recommendation: Recommendation) => {
      addScenarioChange({
        uid: crypto.randomUUID(),
        changeType: "add",
        lon: recommendation.lon,
        lat: recommendation.lat,
        label: `Препоръка #${recommendation.id}`,
      });
      const map = mapRef.current;
      if (map) {
        map.easeTo({
          center: [recommendation.lon, recommendation.lat],
          zoom: Math.max(map.getZoom(), 12.5),
          duration: 600,
        });
      }
    },
    [addScenarioChange],
  );

  const appliedRecommendationIds = useMemo(() => {
    const ids = new Set<number>();
    if (!recommendations) {
      return ids;
    }
    for (const recommendation of recommendations.recommendations) {
      const applied = scenarioChanges.some(
        (change) =>
          change.changeType === "add" &&
          Math.abs(change.lon - recommendation.lon) < 1e-9 &&
          Math.abs(change.lat - recommendation.lat) < 1e-9,
      );
      if (applied) {
        ids.add(recommendation.id);
      }
    }
    return ids;
  }, [recommendations, scenarioChanges]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapLoaded || !districts || !playgrounds || !underserved || layersAddedRef.current) {
      return;
    }
    layersAddedRef.current = true;

    map.addSource("districts", { type: "geojson", data: districts });
    map.addSource("playgrounds", { type: "geojson", data: playgrounds });
    map.addSource("underserved-cells", { type: "geojson", data: underserved });
    map.addSource("selected-playground", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });
    map.addSource("scenario-isochrones", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });
    map.addSource("scenario-adds", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });
    map.addSource("scenario-affected", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });
    map.addSource("recommendations", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });

    map.addLayer({
      id: "districts-fill",
      type: "fill",
      source: "districts",
      paint: {
        "fill-color": [
          "interpolate",
          ["linear"],
          ["coalesce", ["get", "share10"], 0],
          0,
          "#f6d2bd",
          0.5,
          "#f0b184",
          1,
          "#9bcfb0",
        ],
        "fill-opacity": 0.42,
      },
    });
    map.addLayer({
      id: "districts-line",
      type: "line",
      source: "districts",
      paint: { "line-color": "#4f5d6b", "line-width": 1.2 },
    });
    map.addLayer({
      id: "selected-district-line",
      type: "line",
      source: "districts",
      filter: ["==", ["get", "name"], ""],
      paint: { "line-color": "#14213d", "line-width": 3 },
    });
    map.addLayer({
      id: "underserved-layer",
      type: "circle",
      source: "underserved-cells",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 1.6, 14, 4],
        "circle-color": "#d9482b",
        "circle-opacity": 0.42,
        "circle-stroke-width": 0,
      },
    });
    map.addLayer({
      id: "scenario-isochrones-fill",
      type: "fill",
      source: "scenario-isochrones",
      paint: {
        "fill-color": [
          "match",
          ["get", "minutes"],
          5,
          "#8ecae6",
          10,
          "#219ebc",
          15,
          "#126782",
          "#6a4c93",
        ],
        "fill-opacity": 0.22,
      },
    });
    map.addLayer({
      id: "scenario-isochrones-line",
      type: "line",
      source: "scenario-isochrones",
      paint: {
        "line-color": [
          "match",
          ["get", "minutes"],
          5,
          "#8ecae6",
          10,
          "#219ebc",
          15,
          "#126782",
          "#6a4c93",
        ],
        "line-width": 1.6,
      },
    });
    map.addLayer({
      id: "playgrounds-layer",
      type: "circle",
      source: "playgrounds",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 2.2, 14, 5.2],
        "circle-color": "#1d6fd8",
        "circle-opacity": 0.9,
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 0.7,
      },
    });
    map.addLayer({
      id: "scenario-affected-layer",
      type: "circle",
      source: "scenario-affected",
      paint: {
        "circle-radius": 8,
        "circle-color": "rgba(217, 72, 43, 0)",
        "circle-stroke-color": "#d9482b",
        "circle-stroke-width": 2.5,
      },
    });
    map.addLayer({
      id: "recommendations-layer",
      type: "circle",
      source: "recommendations",
      paint: {
        "circle-radius": 8,
        "circle-color": "#6a4c93",
        "circle-opacity": 0.9,
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 2,
      },
    });
    map.addLayer({
      id: "scenario-adds-layer",
      type: "circle",
      source: "scenario-adds",
      paint: {
        "circle-radius": 7.5,
        "circle-color": "#2a9d8f",
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 2,
      },
    });
    map.addLayer({
      id: "selected-playground-layer",
      type: "circle",
      source: "selected-playground",
      paint: {
        "circle-radius": 7,
        "circle-color": "#ffb703",
        "circle-stroke-color": "#14213d",
        "circle-stroke-width": 2,
      },
    });

    const markerLayers = [
      "playgrounds-layer",
      "recommendations-layer",
      "scenario-adds-layer",
      "scenario-affected-layer",
      "selected-playground-layer",
    ];
    const setMarkerCursor = (layerId: string) => {
      map.on("mouseenter", layerId, () => {
        if (!addModeRef.current) {
          map.getCanvas().style.cursor = "pointer";
        }
      });
      map.on("mouseleave", layerId, () => {
        if (!addModeRef.current) {
          map.getCanvas().style.cursor = "";
        }
      });
    };

    map.on("click", "playgrounds-layer", (event: maplibregl.MapLayerMouseEvent) => {
      if (addModeRef.current) {
        return;
      }
      const feature = event.features?.[0];
      if (!feature) {
        return;
      }
      const rawId = feature.properties?.id ?? feature.id;
      const id = Number(rawId);
      const geometry = feature.geometry;
      if (!Number.isFinite(id) || geometry?.type !== "Point") {
        return;
      }
      if (
        map.queryRenderedFeatures(event.point, {
          layers: ["recommendations-layer", "scenario-adds-layer", "scenario-affected-layer"],
        }).length > 0
      ) {
        return;
      }
      const [lon, lat] = geometry.coordinates as [number, number];
      setMapCard({ kind: "playground", playgroundId: id, lngLat: [lon, lat] });
      void selectPlayground(id);
    });
    setMarkerCursor("playgrounds-layer");

    map.on("click", "recommendations-layer", (event: maplibregl.MapLayerMouseEvent) => {
      if (addModeRef.current) {
        return;
      }
      const feature = event.features?.[0];
      const id = Number(feature?.properties?.id);
      const geometry = feature?.geometry;
      if (!Number.isFinite(id) || geometry?.type !== "Point") {
        return;
      }
      const [lon, lat] = geometry.coordinates as [number, number];
      setMapCard({ kind: "recommendation", id, lngLat: [lon, lat] });
    });
    setMarkerCursor("recommendations-layer");

    map.on("click", "scenario-adds-layer", (event: maplibregl.MapLayerMouseEvent) => {
      if (addModeRef.current) {
        return;
      }
      const feature = event.features?.[0];
      const uid = feature?.properties?.uid;
      const geometry = feature?.geometry;
      if (typeof uid !== "string" || geometry?.type !== "Point") {
        return;
      }
      const [lon, lat] = geometry.coordinates as [number, number];
      setMapCard({ kind: "add", uid, lngLat: [lon, lat] });
    });
    setMarkerCursor("scenario-adds-layer");

    map.on("click", "scenario-affected-layer", (event: maplibregl.MapLayerMouseEvent) => {
      if (addModeRef.current) {
        return;
      }
      const feature = event.features?.[0];
      const id = Number(feature?.properties?.id);
      const geometry = feature?.geometry;
      if (!Number.isFinite(id) || geometry?.type !== "Point") {
        return;
      }
      const changeType =
        feature?.properties?.changeType === "remove"
          ? ("remove" as const)
          : ("close" as const);
      const [lon, lat] = geometry.coordinates as [number, number];
      setMapCard({ kind: "affected", playgroundId: id, changeType, lngLat: [lon, lat] });
    });
    setMarkerCursor("scenario-affected-layer");

    map.on("click", "districts-fill", (event: maplibregl.MapLayerMouseEvent) => {
      if (addModeRef.current) {
        return;
      }
      if (map.queryRenderedFeatures(event.point, { layers: markerLayers }).length > 0) {
        return;
      }
      const name = event.features?.[0]?.properties?.name;
      if (typeof name === "string") {
        setSelectedDetail(null);
        setSelectedDistrict(name);
        setMapCard(null);
      }
    });
    setMarkerCursor("districts-fill");

    map.on("click", (event: maplibregl.MapMouseEvent) => {
      if (addModeRef.current) {
        setMapCard(null);
        handleAddPoint(event.lngLat.lng, event.lngLat.lat);
        return;
      }
      if (map.queryRenderedFeatures(event.point, { layers: markerLayers }).length === 0) {
        setMapCard(null);
      }
    });

    map.fitBounds(SOFIA_BOUNDS, {
      padding: { top: 24, bottom: 24, left: 440, right: 24 },
      maxZoom: 12.5,
    });
  }, [mapLoaded, districts, playgrounds, underserved, selectPlayground, handleAddPoint]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersAddedRef.current) {
      return;
    }
    const setVisibility = (layerId: string, visible: boolean) => {
      if (map.getLayer(layerId)) {
        map.setLayoutProperty(layerId, "visibility", visible ? "visible" : "none");
      }
    };
    setVisibility("districts-fill", showDistricts);
    setVisibility("districts-line", showDistricts);
    setVisibility("selected-district-line", showDistricts);
    setVisibility("playgrounds-layer", showPlaygrounds);
    setVisibility("underserved-layer", showUnderserved);
  }, [showDistricts, showPlaygrounds, showUnderserved, mapLoaded, districts, playgrounds, underserved]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersAddedRef.current) {
      return;
    }
    const source = map.getSource("selected-playground") as
      | { setData: (data: FeatureCollection | Feature) => void }
      | undefined;
    if (!source) {
      return;
    }
    if (selectedDetail) {
      const feature: Feature<Point> = {
        type: "Feature",
        geometry: {
          type: "Point",
          coordinates: [selectedDetail.lon, selectedDetail.lat],
        },
        properties: { id: selectedDetail.id },
      };
      source.setData(feature);
    } else {
      source.setData({ type: "FeatureCollection", features: [] });
    }
  }, [selectedDetail, mapLoaded]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersAddedRef.current || !map.getLayer("selected-district-line")) {
      return;
    }
    map.setFilter("selected-district-line", ["==", ["get", "name"], selectedDistrict ?? ""]);
  }, [selectedDistrict, mapLoaded, districts, playgrounds, underserved]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersAddedRef.current) {
      return;
    }
    const source = map.getSource("scenario-isochrones") as
      | { setData: (data: unknown) => void }
      | undefined;
    if (!source) {
      return;
    }
    source.setData(
      scenarioResult?.newIsochrones ?? { type: "FeatureCollection", features: [] },
    );
  }, [scenarioResult, mapLoaded, districts, playgrounds, underserved]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersAddedRef.current) {
      return;
    }
    const source = map.getSource("scenario-adds") as
      | { setData: (data: unknown) => void }
      | undefined;
    if (!source) {
      return;
    }
    const features: Array<Feature<Point>> = [];
    for (const change of scenarioChanges) {
      if (change.changeType === "add") {
        features.push({
          type: "Feature",
          geometry: { type: "Point", coordinates: [change.lon, change.lat] },
          properties: { label: change.label ?? null, uid: change.uid },
        });
      }
    }
    source.setData({ type: "FeatureCollection", features });
  }, [scenarioChanges, mapLoaded, districts, playgrounds, underserved]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersAddedRef.current || !playgrounds) {
      return;
    }
    const source = map.getSource("scenario-affected") as
      | { setData: (data: unknown) => void }
      | undefined;
    if (!source) {
      return;
    }
    const affected = new Map<number, string>();
    for (const change of scenarioChanges) {
      if (change.changeType !== "add") {
        affected.set(change.playgroundId, change.changeType);
      }
    }
    const features: Array<Feature<Point>> = [];
    for (const feature of playgrounds.features) {
      const id = Number(feature.properties?.id ?? feature.id);
      const changeType = affected.get(id);
      if (changeType && feature.geometry.type === "Point") {
        features.push({
          type: "Feature",
          geometry: feature.geometry,
          properties: { id, changeType },
        });
      }
    }
    source.setData({ type: "FeatureCollection", features });
  }, [scenarioChanges, playgrounds, mapLoaded, districts, underserved]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersAddedRef.current) {
      return;
    }
    const source = map.getSource("recommendations") as
      | { setData: (data: unknown) => void }
      | undefined;
    if (!source) {
      return;
    }
    const features: Array<Feature<Point>> = (recommendations?.recommendations ?? []).map(
      (recommendation) => ({
        type: "Feature",
        geometry: {
          type: "Point",
          coordinates: [recommendation.lon, recommendation.lat],
        },
        properties: { id: recommendation.id, score: recommendation.score },
      }),
    );
    source.setData({ type: "FeatureCollection", features });
  }, [recommendations, mapLoaded, districts, playgrounds, underserved]);

  const focusDistrict = useCallback(
    (name: string) => {
      setSelectedDetail(null);
      setSelectedDistrict(name);
      const map = mapRef.current;
      const feature = districts?.features.find((item) => item.properties?.name === name);
      if (!map || !feature) {
        return;
      }
      const positions: Array<[number, number]> = [];
      collectLonLat(feature.geometry.coordinates, positions);
      if (!positions.length) {
        return;
      }
      let minLon = Infinity;
      let minLat = Infinity;
      let maxLon = -Infinity;
      let maxLat = -Infinity;
      for (const [lon, lat] of positions) {
        minLon = Math.min(minLon, lon);
        maxLon = Math.max(maxLon, lon);
        minLat = Math.min(minLat, lat);
        maxLat = Math.max(maxLat, lat);
      }
      map.fitBounds(
        [
          [minLon, minLat],
          [maxLon, maxLat],
        ],
        {
          padding: { top: 40, bottom: 40, left: 460, right: 40 },
          maxZoom: 13.5,
          duration: 600,
        },
      );
    },
    [districts],
  );

  const selectedDistrictKpi = useMemo(() => {
    if (!kpi || !selectedDistrict) {
      return null;
    }
    return kpi.districts.find((district) => district.name === selectedDistrict) ?? null;
  }, [kpi, selectedDistrict]);

  const sortedDistricts = useMemo(() => {
    if (!kpi) {
      return [];
    }
    return [...kpi.districts].sort(
      (a, b) => (a.minutes["10"].share ?? 0) - (b.minutes["10"].share ?? 0),
    );
  }, [kpi]);

  return (
    <div className="app">
      <div ref={mapContainerRef} className="map" />
      <div className="map-layer-controls">
        <button
          type="button"
          className="map-layer-toggle"
          onClick={() => setShowLayerPanel((value) => !value)}
          aria-expanded={showLayerPanel}
          aria-label="Панел за слоеве"
        >
          Слоеве
        </button>
        {showLayerPanel && (
          <div className="map-layer-panel" role="dialog" aria-label="Слоеве">
            <h3>Слоеве</h3>
            <div className="toggles">
              <label>
                <input
                  type="checkbox"
                  checked={showDistricts}
                  onChange={(event) => setShowDistricts(event.target.checked)}
                />
                Райони (цвят по 10-мин обхват)
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={showPlaygrounds}
                  onChange={(event) => setShowPlaygrounds(event.target.checked)}
                />
                Детски площадки ({playgrounds?.features.length ?? "…"})
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={showUnderserved}
                  onChange={(event) => setShowUnderserved(event.target.checked)}
                />
                Необслужени клетки ≤10 мин ({underserved?.features.length ?? "…"})
              </label>
            </div>
            <p className="hint">
              Плътните сини точки са площадки (клик за детайли и информационна карта). Клик върху
              район избира района и показва неговите KPI. Червените точки са 100 m клетки с
              население без достъп до площадка за 10 минути пеша. Лилавите кръгчета са
              препоръчани кандидати, зелените — добавени в сценария площадки, а червените
              кръгове — засегнати площадки; клик върху тях отваря информационна карта с
              детайли.
            </p>
          </div>
        )}
      </div>

      {mapCard &&
        (() => {
          const card = mapCard;
          if (card.kind === "recommendation") {
            const index =
              recommendations?.recommendations.findIndex((item) => item.id === card.id) ?? -1;
            const recommendation =
              index >= 0 ? recommendations?.recommendations[index] ?? null : null;
            if (!recommendation) {
              return null;
            }
            const applied = appliedRecommendationIds.has(recommendation.id);
            return (
              <MapInfoCard
                map={mapRef.current}
                lngLat={card.lngLat}
                onClose={() => setMapCard(null)}
              >
                <div className="map-info-header">
                  <div>
                    <span className="map-info-kicker">Препоръка #{index + 1}</span>
                    <strong>Кандидат #{recommendation.id}</strong>
                  </div>
                  <span className="map-info-score">
                    Оценка {recommendation.score.toFixed(3)}
                  </span>
                </div>
                <dl className="info-facts">
                  <div>
                    <dt>Δ жители (10 мин)</dt>
                    <dd>+{formatNumber(recommendation.deltaPop, 1)}</dd>
                  </div>
                  <div>
                    <dt>Δ деца 0–14</dt>
                    <dd>+{formatNumber(recommendation.deltaChild, 0)}</dd>
                  </div>
                  <div>
                    <dt>Δ време</dt>
                    <dd>{formatNumber(recommendation.deltaTime, 1)} мин</dd>
                  </div>
                  <div>
                    <dt>Равнопоставеност</dt>
                    <dd>{recommendation.equity.toFixed(2)}</dd>
                  </div>
                  <div>
                    <dt>До най-близка площадка</dt>
                    <dd>{formatMeters(recommendation.distanceToNearestExistingPlaygroundM)}</dd>
                  </div>
                  <div>
                    <dt>Координати</dt>
                    <dd>
                      {recommendation.lat.toFixed(5)}, {recommendation.lon.toFixed(5)}
                    </dd>
                  </div>
                </dl>
                <p className="hint">{recommendation.explanation}</p>
                <p className="warning">
                  Аналитично предложение — не е проверено на терен (собственост, земя,
                  регулации).
                </p>
                <div className="button-row">
                  <button
                    type="button"
                    className="action-button"
                    onClick={() => {
                      applyRecommendation(recommendation);
                      setMapCard(null);
                    }}
                    disabled={applied}
                  >
                    {applied ? "Приложено в сценария" : "Приложи в сценария"}
                  </button>
                </div>
              </MapInfoCard>
            );
          }
          if (card.kind === "playground") {
            const feature = playgrounds?.features.find(
              (item) => Number(item.properties?.id ?? item.id) === card.playgroundId,
            );
            const properties = feature?.properties;
            const detail =
              selectedDetail?.id === card.playgroundId ? selectedDetail : null;
            const geometry = feature?.geometry;
            const coordinates =
              geometry?.type === "Point"
                ? (geometry.coordinates as [number, number])
                : detail
                  ? [detail.lon, detail.lat]
                  : null;
            const equipment = equipmentList(
              detail?.normalized.equipment ?? properties?.equipment ?? null,
            );
            const scenarioChange = scenarioChanges.find(
              (item): item is PlaygroundScenarioChange =>
                item.changeType !== "add" && item.playgroundId === card.playgroundId,
            );
            const criticality = detail?.computed.criticality10;
            const access10 = detail?.computed.access["10"];
            return (
              <MapInfoCard
                map={mapRef.current}
                lngLat={card.lngLat}
                onClose={() => setMapCard(null)}
              >
                <div className="map-info-header">
                  <div>
                    <span className="map-info-kicker">Площадка</span>
                    <strong>Площадка #{card.playgroundId}</strong>
                  </div>
                </div>
                <dl className="info-facts">
                  <div>
                    <dt>Район</dt>
                    <dd>{properties?.districtName ?? detail?.district?.name ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Координати</dt>
                    <dd>
                      {coordinates
                        ? `${coordinates[1].toFixed(5)}, ${coordinates[0].toFixed(5)}`
                        : "—"}
                    </dd>
                  </div>
                  <div>
                    <dt>Собственик</dt>
                    <dd>{detail?.normalized.owner ?? properties?.owner ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Вид собственост</dt>
                    <dd>{detail?.normalized.ownership ?? properties?.ownership ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Площ</dt>
                    <dd>
                      {(detail?.normalized.areaM2 ?? properties?.areaM2) == null
                        ? "—"
                        : `${formatNumber(detail?.normalized.areaM2 ?? properties?.areaM2, 0)} m²`}
                    </dd>
                  </div>
                  <div>
                    <dt>Оборудване</dt>
                    <dd>
                      {equipment.length > 0
                        ? `${equipment.length} ${equipment.length === 1 ? "елемент" : "елемента"}`
                        : "—"}
                    </dd>
                  </div>
                  {(detail?.normalized.ageGroups ?? properties?.ageGroups)?.length ? (
                    <div>
                      <dt>Възрастови групи</dt>
                      <dd>
                        {(detail?.normalized.ageGroups ?? properties?.ageGroups)?.join(", ")}
                      </dd>
                    </div>
                  ) : null}
                </dl>
                {criticality && (
                  <p className="hint">
                    Критичност (10 мин): <strong>{formatNumber(criticality.population)}</strong>{" "}
                    жители и <strong>{formatNumber(criticality.children014)}</strong> деца 0–14
                    достигат само до тази площадка.
                    {access10 && (
                      <>
                        {" "}
                        Достъп 10 мин: <strong>{formatNumber(access10.population)}</strong> жители.
                      </>
                    )}
                  </p>
                )}
                {scenarioChange && (
                  <p className="hint">
                    В текущия сценарий:{" "}
                    {scenarioChange.changeType === "close"
                      ? "временно затворена"
                      : "премахната"}
                    .
                  </p>
                )}
                <p className="hint">Пълният профил е в страничния панел.</p>
              </MapInfoCard>
            );
          }
          if (card.kind === "add") {
            const change = scenarioChanges.find(
              (item): item is AddScenarioChange =>
                item.changeType === "add" && item.uid === card.uid,
            );
            if (!change) {
              return null;
            }
            const cityDiff10 = scenarioResult?.diffs.find(
              (diff) => diff.scope === "city",
            )?.thresholds["10"];
            const cityNet10 = cityDiff10
              ? cityDiff10.gainedPop - cityDiff10.lostPop
              : null;
            const scenarioShare10 = scenarioResult?.scenario.city.minutes["10"].share;
            return (
              <MapInfoCard
                map={mapRef.current}
                lngLat={card.lngLat}
                onClose={() => setMapCard(null)}
              >
                <div className="map-info-header">
                  <div>
                    <span className="map-info-kicker">Сценарий · нова площадка</span>
                    <strong>{change.label ?? "Ръчно добавена точка"}</strong>
                  </div>
                </div>
                <dl className="info-facts">
                  <div>
                    <dt>Координати</dt>
                    <dd>
                      {change.lat.toFixed(5)}, {change.lon.toFixed(5)}
                    </dd>
                  </div>
                  <div>
                    <dt>Тип</dt>
                    <dd>Добавена (add)</dd>
                  </div>
                  {scenarioShare10 != null && (
                    <div>
                      <dt>Градско покритие 10 мин</dt>
                      <dd>{formatPercent(scenarioShare10)}</dd>
                    </div>
                  )}
                  {cityNet10 != null && (
                    <div>
                      <dt>Общо сценарий Δ жители (10 мин)</dt>
                      <dd className={deltaClassName(cityNet10, 1)}>
                        {formatSignedNumber(cityNet10, 1)}
                      </dd>
                    </div>
                  )}
                </dl>
                <p className="hint">
                  Новата площадка участва само в текущия сценарий; базовото състояние не се
                  променя.
                </p>
                <div className="button-row">
                  <button
                    type="button"
                    className="action-button danger"
                    onClick={() => {
                      removeScenarioChange(change.uid);
                      setMapCard(null);
                    }}
                  >
                    Премахни от сценария
                  </button>
                </div>
              </MapInfoCard>
            );
          }
          const change = scenarioChanges.find(
            (item): item is PlaygroundScenarioChange =>
              item.changeType !== "add" &&
              item.playgroundId === card.playgroundId &&
              item.changeType === card.changeType,
          );
          const feature = playgrounds?.features.find(
            (item) => Number(item.properties?.id ?? item.id) === card.playgroundId,
          );
          const properties = feature?.properties;
          const changeTitle =
            card.changeType === "close" ? "Временно затворена" : "Премахната";
          const equipmentCount = equipmentList(properties?.equipment ?? null).length;
          return (
            <MapInfoCard
              map={mapRef.current}
              lngLat={card.lngLat}
              onClose={() => setMapCard(null)}
            >
              <div className="map-info-header">
                <div>
                  <span className="map-info-kicker">
                    Сценарий ·{" "}
                    {card.changeType === "close" ? "временно затваряне" : "премахване"}
                  </span>
                  <strong>Площадка #{card.playgroundId}</strong>
                </div>
              </div>
              <dl className="info-facts">
                <div>
                  <dt>Район</dt>
                  <dd>{properties?.districtName ?? "—"}</dd>
                </div>
                <div>
                  <dt>Статус в сценария</dt>
                  <dd>{changeTitle}</dd>
                </div>
                <div>
                  <dt>Собственик</dt>
                  <dd>{properties?.owner ?? "—"}</dd>
                </div>
                <div>
                  <dt>Вид собственост</dt>
                  <dd>{properties?.ownership ?? "—"}</dd>
                </div>
                <div>
                  <dt>Площ</dt>
                  <dd>
                    {properties?.areaM2 == null
                      ? "—"
                      : `${formatNumber(properties.areaM2, 0)} m²`}
                  </dd>
                </div>
                <div>
                  <dt>Оборудване</dt>
                  <dd>
                    {equipmentCount > 0
                      ? `${equipmentCount} ${equipmentCount === 1 ? "елемент" : "елемента"}`
                      : "—"}
                  </dd>
                </div>
              </dl>
              <p className="hint">
                Базовото състояние остава непроменено. Пълният профил е достъпен встрани.
              </p>
              <div className="button-row">
                <button
                  type="button"
                  className="action-button"
                  onClick={() => {
                    void selectPlayground(card.playgroundId);
                    setMapCard(null);
                  }}
                >
                  Отвори профила
                </button>
                {change && (
                  <button
                    type="button"
                    className="action-button danger"
                    onClick={() => {
                      removeScenarioChange(change.uid);
                      setMapCard(null);
                    }}
                  >
                    Махни промяната
                  </button>
                )}
              </div>
            </MapInfoCard>
          );
        })()}

      <aside className="sidebar">
        <header className="sidebar-header">
          <h1>Детски площадки в София</h1>
          <p className="subtitle">Дигитален двойник · базово състояние (18.04.2019)</p>
        </header>

        {error && <div className="error">{error}</div>}
        {(loading || detailLoading) && (
          <div className="loading">
            {loading ? "Зареждане на данните…" : "Зареждане на площадката…"}
          </div>
        )}

        {selectedDetail && (
          <PlaygroundPanel
            detail={selectedDetail}
            loading={detailLoading}
            scenarioState={selectedPlaygroundScenarioState}
            onClose={() => setSelectedDetail(null)}
            onScenarioClose={() => addPlaygroundScenarioChange("close", selectedDetail.id)}
            onScenarioRemove={() => addPlaygroundScenarioChange("remove", selectedDetail.id)}
          />
        )}

        {selectedDistrictKpi && (
          <DistrictPanel
            district={selectedDistrictKpi}
            onClose={() => setSelectedDistrict(null)}
          />
        )}

        {kpi && (
          <section className="panel">
            <h2>Достъп в града</h2>
            <p className="hint">
              Дял от населението (и децата 0–14), достигащи пеша за съответното време.
            </p>
            <div className="kpi-cards">
              {THRESHOLDS.map((threshold) => {
                const bucket = kpi.city.minutes[threshold];
                return (
                  <div className="kpi-card" key={threshold}>
                    <span className="kpi-threshold">{threshold} мин</span>
                    <strong>{formatPercent(bucket.share)}</strong>
                    <span className="kpi-detail">
                      {formatNumber(bucket.coveredPop)} жители
                    </span>
                    <span className="kpi-detail">
                      деца: {formatPercent(bucket.childShare)}
                    </span>
                  </div>
                );
              })}
            </div>
          </section>
        )}

        <ScenarioPanel
          changes={scenarioChanges}
          result={scenarioResult}
          loading={scenarioLoading}
          error={scenarioError}
          addMode={addMode}
          onToggleAddMode={() => setAddMode((value) => !value)}
          onRemoveChange={removeScenarioChange}
          onClear={clearScenario}
          onRetry={() => setScenarioNonce((value) => value + 1)}
        />

        <RecommendationsPanel
          result={recommendations}
          loading={recLoading}
          error={recError}
          count={recCount}
          weights={recWeights}
          appliedIds={appliedRecommendationIds}
          onChangeCount={setRecCount}
          onChangeWeights={setRecWeights}
          onRequest={() => void requestRecommendations()}
          onApply={applyRecommendation}
        />

        {kpi && (
          <section className="panel">
            <h2>KPI по райони</h2>
            <p className="hint">Подредени по 10-минутен обхват (най-нисък първо).</p>
            <div className="table-wrap">
              <table className="district-table">
                <thead>
                  <tr>
                    <th>Район</th>
                    <th>5 мин</th>
                    <th>10 мин</th>
                    <th>15 мин</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedDistricts.map((district) => (
                    <tr
                      key={district.name}
                      className={selectedDistrict === district.name ? "selected" : undefined}
                      onClick={() => focusDistrict(district.name)}
                      title={`Население: ${formatNumber(district.population)} · деца 0–14: ${formatNumber(
                        district.children014,
                      )} · 10 мин: ${formatNumber(
                        district.minutes["10"].coveredPop,
                      )} жители`}
                    >
                      <td>{district.name}</td>
                      <td>{formatPercent(district.minutes["5"].share)}</td>
                      <td>{formatPercent(district.minutes["10"].share)}</td>
                      <td>{formatPercent(district.minutes["15"].share)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        <footer className="attribution">
          <p>
            Данни: Sofia Urban Data (CC BY 4.0, 2019-04-18) · © OpenStreetMap contributors
            (ODbL) · WorldPop 2023 (оценка) · Valhalla
          </p>
          {kpi && <p className="hint">{kpi.meta.notes}</p>}
        </footer>
      </aside>
    </div>
  );
}
