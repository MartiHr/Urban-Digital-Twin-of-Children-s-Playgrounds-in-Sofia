import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import type { Feature, FeatureCollection, Point } from "geojson";
import {
  fetchDistricts,
  fetchKpi,
  fetchPlaygroundDetail,
  fetchPlaygrounds,
  fetchUnderservedCells,
  type DistrictFeatureCollection,
  type KpiResponse,
  type PlaygroundDetail,
  type PlaygroundFeatureCollection,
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
  onClose,
}: {
  detail: PlaygroundDetail;
  loading: boolean;
  onClose: () => void;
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

  const [selectedDetail, setSelectedDetail] = useState<PlaygroundDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [selectedDistrict, setSelectedDistrict] = useState<string | null>(null);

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

    map.on("click", "playgrounds-layer", (event: maplibregl.MapLayerMouseEvent) => {
      const feature = event.features?.[0];
      if (!feature) {
        return;
      }
      const rawId = feature.properties?.id ?? feature.id;
      const id = Number(rawId);
      if (Number.isFinite(id)) {
        void selectPlayground(id);
      }
    });
    map.on("mouseenter", "playgrounds-layer", () => {
      map.getCanvas().style.cursor = "pointer";
    });
    map.on("mouseleave", "playgrounds-layer", () => {
      map.getCanvas().style.cursor = "";
    });

    map.on("click", "districts-fill", (event: maplibregl.MapLayerMouseEvent) => {
      if (map.queryRenderedFeatures(event.point, { layers: ["playgrounds-layer"] }).length > 0) {
        return;
      }
      const name = event.features?.[0]?.properties?.name;
      if (typeof name === "string") {
        setSelectedDetail(null);
        setSelectedDistrict(name);
      }
    });
    map.on("mouseenter", "districts-fill", () => {
      map.getCanvas().style.cursor = "pointer";
    });
    map.on("mouseleave", "districts-fill", () => {
      map.getCanvas().style.cursor = "";
    });

    map.fitBounds(SOFIA_BOUNDS, {
      padding: { top: 24, bottom: 24, left: 440, right: 24 },
      maxZoom: 12.5,
    });
  }, [mapLoaded, districts, playgrounds, underserved, selectPlayground]);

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
            onClose={() => setSelectedDetail(null)}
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

        <section className="panel">
          <h2>Слоеве</h2>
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
            Плътните сини точки са площадки (клик за детайли). Клик върху район избира района
            и показва неговите KPI. Червените точки са 100 m клетки с население без достъп до
            площадка за 10 минути пеша.
          </p>
        </section>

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
