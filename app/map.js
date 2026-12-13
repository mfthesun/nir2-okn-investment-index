// Подложка отделена от локальных данных и расчетов. Leaflet загружается локально.
let locationMap, objectMarkers, esriLayer, tileTimer;
const esriCredits =
  "Sources: Esri, HERE, Garmin, Intermap, increment P Corp., GEBCO, USGS, FAO, NPS, NRCAN, GeoBase, IGN, Kadaster NL, Ordnance Survey, Esri Japan, METI, Esri China (Hong Kong), © OpenStreetMap contributors, and the GIS User Community";
/**
 * Fits the map bounds to all catalog points with finite latitude and longitude,
 * applying 45px padding and a maximum zoom level of 15.
 * Does nothing if no points with finite coordinates exist.
 *
 * @returns {void}
 */
function fitObjects() {
  const points = Object.values(catalog.coordinates.points).filter(
    (p) => Number.isFinite(p.lat) && Number.isFinite(p.lon),
  );
  if (points.length)
    locationMap.fitBounds(
      points.map((p) => [p.lat, p.lon]),
      { padding: [45, 45], maxZoom: 15 },
    );
}
/**
 * Rebuilds the map basemap according to the current selector value.
 *
 * Clears the pending tile timer and removes any previously added Esri layer.
 * When `#basemap` is `"offline"`, leaves the map without a basemap, shows only
 * saved coordinates, and updates `#mapStatus`. Otherwise creates and adds a
 * Leaflet Esri World Topographic tile layer with a maximum zoom and native
 * zoom of 19, attribution combining the Esri link with `esriCredits`, and a
 * 12-second fallback timer.
 *
 * Tile events from stale layers are ignored. A loaded tile clears the fallback
 * timer and updates the status to online, or to a partial-availability message
 * if tile errors have occurred. Tile errors update the status and trigger
 * offline fallback when three errors occur before any tile has loaded; the
 * timer also triggers fallback if no tile loads within 12 seconds. Fallback
 * selects `"offline"`, rebuilds the basemap, and reports that Esri is
 * unavailable while points and calculations are preserved.
 *
 * Relies on outer-scope state: `tileTimer`, `esriLayer`, `locationMap`,
 * `esriCredits`, `$`, `L`, and the `#basemap` / `#mapStatus` DOM elements.
 *
 * @returns {void}
 */
function setBasemap() {
  clearTimeout(tileTimer);
  if (esriLayer) {
    locationMap.removeLayer(esriLayer);
    esriLayer = null;
  }
  if ($("basemap").value === "offline") {
    $("mapStatus").textContent =
      "Офлайн: показаны сохраненные координаты. Подложка не загружается.";
    return;
  }
  $("mapStatus").textContent = "Загрузка подложки Esri…";
  let errors = 0,
    loaded = 0;
  const layer = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
    {
      maxZoom: 19,
      maxNativeZoom: 19,
      attribution: `<a href="https://www.esri.com/" target="_blank" rel="noopener">Esri World Topographic Map</a> · ${esriCredits}`,
    },
  );
  esriLayer = layer;
  /**
   * Fallback handler for when the Esri basemap is unavailable. Sets the
   * basemap selector to "offline", applies it via setBasemap(), and updates
   * the map status text. Does nothing if the current layer is not esriLayer.
   */
  const fallback = () => {
    if (esriLayer !== layer) return;
    $("basemap").value = "offline";
    setBasemap();
    $("mapStatus").textContent =
      "Подложка Esri недоступна. Карта работает без нее; точки и расчеты сохранены. Для повторной попытки выберите Esri.";
  };
  layer.on("tileload", () => {
    if (esriLayer !== layer) return;
    loaded++;
    clearTimeout(tileTimer);
    $("mapStatus").textContent = errors
      ? "Часть подложки недоступна; точки и расчеты сохранены."
      : "Esri · онлайн. Координаты объектов и расчетные значения — из локальных данных НИР2.";
  });
  layer.on("tileerror", () => {
    if (esriLayer !== layer) return;
    errors++;
    $("mapStatus").textContent =
      "Часть подложки недоступна; точки и расчеты сохранены.";
    if (errors >= 3 && loaded === 0) fallback();
  });
  layer.addTo(locationMap);
  tileTimer = setTimeout(() => {
    if (!loaded) fallback();
  }, 12000);
}
/**
 * Initializes the Leaflet map on the first call and renders heritage object markers
 * with tooltips, popups, and legend text based on the selected IIP display mode.
 *
 * On the first call creates the map (div "mapCanvas", centered on [60.02, 30.29],
 * zoom 10, scroll-wheel zoom disabled), adds a metric scale control and a custom
 * "Север" (north) arrow control, creates a marker layer group, and wires up the
 * "fitMap" button and "basemap" selector (then fits and sets the basemap).
 *
 * On every call clears the marker layer and adds one div-icon marker for each
 * catalog object that has a point with finite coordinates. The marker color and
 * tooltip value come from the row in `current.rows` matching the object's
 * `kgiop_id` and the current `mapMode`: grey when the object has no row (excluded
 * or not selected), terracotta for negative values in "delta" mode, and green
 * otherwise. Each marker gets a permanent tooltip with the КГИОП number and
 * formatted value and a popup with the escaped name, address, IIP label
 * ("Изменение ИИП" / "Базовый ИИП" / "ИИП сценария"), the formatted value, and
 * either "Полный набор показателей" or the exclusion reason. Clicking a marker
 * selects the object in the "object" element and redraws its card.
 *
 * Finally updates the "mapLegend" element with the mode-specific value meaning
 * and lists the КГИОП ids of objects without coordinates (or "нет").
 *
 * Relies on module state: `locationMap`, `objectMarkers`, `catalog`,
 * `current` (`rows`, `excluded`), and helpers `fitObjects`, `setBasemap`,
 * `fmt`, `esc`, `drawCard`.
 *
 * @returns {void}
 */
function drawMap() {
  if (!locationMap) {
    locationMap = L.map("mapCanvas", { scrollWheelZoom: false }).setView(
      [60.02, 30.29],
      10,
    );
    L.control
      .scale({ imperial: false, position: "bottomleft" })
      .addTo(locationMap);
    const north = L.control({ position: "topright" });
    north.onAdd = () => {
      const el = L.DomUtil.create("div", "map-north");
      el.innerHTML = "↑<br>С";
      el.setAttribute("aria-label", "Север");
      return el;
    };
    north.addTo(locationMap);
    objectMarkers = L.layerGroup().addTo(locationMap);
    $("fitMap").onclick = fitObjects;
    $("basemap").onchange = setBasemap;
    fitObjects();
    setBasemap();
  }
  objectMarkers.clearLayers();
  const mode = $("mapMode").value,
    pts = catalog.coordinates.points;
  for (const o of catalog.objects) {
    const p = pts[o.kgiop_id];
    if (!p || !Number.isFinite(p.lat) || !Number.isFinite(p.lon)) continue;
    const r = current.rows.find((r) => r.id === o.kgiop_id);
    const value = r
      ? mode === "base"
        ? r.baseline_iip
        : mode === "delta"
          ? r.delta
          : r.iip
      : null;
    const color =
      value === null
        ? "#a7aca4"
        : mode === "delta" && value < 0
          ? "#af6442"
          : "#235b4b";
    const marker = L.marker([p.lat, p.lon], {
      title: `Объект ${o.kgiop_id}: ${o.name}`,
      keyboard: true,
      icon: L.divIcon({
        className: "okn-marker",
        html: `<span style="background:${color}"></span>`,
        iconSize: [20, 20],
        iconAnchor: [10, 10],
      }),
    });
    marker.bindTooltip(`${o.kgiop_id} · ${fmt(value)}`, {
      permanent: true,
      direction: o.kgiop_id === "490" ? "bottom" : "top",
      offset: [0, o.kgiop_id === "490" ? 10 : -10],
    });
    marker.bindPopup(
      `<strong>${esc(o.name)}</strong><br>${esc(o.address)}<br>${mode === "delta" ? "Изменение ИИП" : mode === "base" ? "Базовый ИИП" : "ИИП сценария"}: ${fmt(value)}<br>${r ? "Полный набор показателей" : "Исключен: " + esc(current.excluded.find((e) => e.id === o.kgiop_id)?.reason || "не выбран")}`,
    );
    marker.on("click", () => {
      $("object").value = o.kgiop_id;
      drawCard();
    });
    marker.addTo(objectMarkers);
  }
  $("mapLegend").textContent =
    `Метка: номер КГИОП · ${mode === "delta" ? "изменение ИИП; зеленый — рост, терракотовый — снижение" : mode === "base" ? "базовый ИИП" : "ИИП сценария"}. Серый — исключен. Без координат: ${
      catalog.objects
        .filter((o) => !pts[o.kgiop_id])
        .map((o) => o.kgiop_id)
        .join(", ") || "нет"
    }.`;
}
