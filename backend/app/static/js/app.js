(function () {
  "use strict";

  const timelineList = document.getElementById("timeline-list");
  if (!timelineList) return; // logged-out page

  const rows = Array.from(document.querySelectorAll(".booking-row"));
  const tripSections = Array.from(document.querySelectorAll(".trip-section"));
  const searchInput = document.getElementById("search-input");
  const chips = Array.from(document.querySelectorAll("#category-chips .chip"));
  const syncBtn = document.getElementById("sync-btn");
  const viewTabs = document.getElementById("view-tabs");
  const timelinePanel = document.getElementById("timeline-panel");
  const mapPanel = document.getElementById("map-panel");
  const detailPanel = document.getElementById("detail-panel");

  // ---------------------------------------------------------------- //
  // Search + category filtering (client-side over the rendered rows)  //
  // ---------------------------------------------------------------- //

  let activeCategory = "";

  function applyFilters() {
    const query = searchInput.value.trim().toLowerCase();
    tripSections.forEach((section) => {
      let anyVisible = false;
      section.querySelectorAll(".booking-row").forEach((row) => {
        const matchesCategory = !activeCategory || row.dataset.category === activeCategory;
        const haystack = (row.dataset.title + " " + row.dataset.location + " " + row.dataset.category).toLowerCase();
        const matchesQuery = !query || haystack.includes(query);
        const visible = matchesCategory && matchesQuery;
        row.hidden = !visible;
        if (visible) anyVisible = true;
      });
      section.hidden = !anyVisible;
    });
  }

  searchInput.addEventListener("input", applyFilters);

  chips.forEach((chip) => {
    chip.addEventListener("click", () => {
      chips.forEach((c) => c.setAttribute("aria-pressed", "false"));
      chip.setAttribute("aria-pressed", "true");
      activeCategory = chip.dataset.category;
      applyFilters();
    });
  });

  // ---------------------------------------------------------------- //
  // Sync button                                                       //
  // ---------------------------------------------------------------- //

  syncBtn.addEventListener("click", async () => {
    syncBtn.disabled = true;
    syncBtn.classList.add("syncing");
    try {
      const res = await fetch("/sync/run", { method: "POST" });
      if (res.ok) {
        window.location.reload();
        return;
      }
    } catch (err) {
      // fall through to re-enable the button below
    }
    syncBtn.disabled = false;
    syncBtn.classList.remove("syncing");
  });

  // ---------------------------------------------------------------- //
  // Mobile Timeline/Map tabs                                          //
  // ---------------------------------------------------------------- //

  if (viewTabs) {
    viewTabs.querySelectorAll("button").forEach((tab) => {
      tab.addEventListener("click", () => {
        viewTabs.querySelectorAll("button").forEach((t) => t.setAttribute("aria-selected", "false"));
        tab.setAttribute("aria-selected", "true");
        const showMap = tab.dataset.view === "map";
        timelinePanel.hidden = showMap;
        mapPanel.hidden = !showMap;
        // The map panel is `display:none` while its tab is inactive, so
        // Mapbox's canvas is sized against a zero-width container unless we
        // force a resize once it's visible again.
        if (showMap && window.WAIG_MAP) {
          requestAnimationFrame(() => window.WAIG_MAP.resize());
        }
      });
    });
  }

  // ---------------------------------------------------------------- //
  // Detail panel                                                      //
  // ---------------------------------------------------------------- //

  const detailIcon = document.getElementById("detail-icon");
  const detailKindBadge = document.getElementById("detail-kind-badge");
  const detailKind = document.getElementById("detail-kind");
  const detailTitle = document.getElementById("detail-title");
  const detailAccent = document.getElementById("detail-accent");
  const detailWhen = document.getElementById("detail-when");
  const detailWhereRow = document.getElementById("detail-where-row");
  const detailWhere = document.getElementById("detail-where");
  const detailRefRow = document.getElementById("detail-ref-row");
  const detailRef = document.getElementById("detail-ref");
  const detailViewEmail = document.getElementById("detail-view-email");
  const detailAddCalendar = document.getElementById("detail-add-calendar");
  const detailClose = document.getElementById("detail-close");

  let selectedId = null;

  function formatWhen(startIso, endIso) {
    const start = new Date(startIso);
    const dateStr = start.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    const timeStr = start.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    return `${dateStr} · ${timeStr}`;
  }

  function toGCalDate(iso) {
    return new Date(iso).toISOString().replace(/[-:]|\.\d{3}/g, "");
  }

  function selectBooking(id) {
    const row = rows.find((r) => r.dataset.bookingId === id);
    if (!row) return;

    rows.forEach((r) => r.setAttribute("aria-selected", "false"));
    row.setAttribute("aria-selected", "true");
    selectedId = id;

    detailAccent.style.background = row.dataset.color;
    detailKindBadge.style.background = row.dataset.color;
    detailIcon.className = "ph-bold " + row.dataset.icon;
    detailKind.textContent = row.dataset.category;
    detailTitle.textContent = row.dataset.title;
    detailWhen.textContent = formatWhen(row.dataset.start, row.dataset.end);

    if (row.dataset.location) {
      detailWhere.textContent = row.dataset.location;
      detailWhereRow.hidden = false;
    } else {
      detailWhereRow.hidden = true;
    }

    if (row.dataset.confirmation) {
      detailRef.textContent = row.dataset.confirmation;
      detailRefRow.hidden = false;
    } else {
      detailRefRow.hidden = true;
    }

    detailViewEmail.href = "https://mail.google.com/mail/u/0/#all/" + row.dataset.emailId;

    const start = row.dataset.start;
    const end = row.dataset.end || new Date(new Date(start).getTime() + 60 * 60 * 1000).toISOString();
    const calParams = new URLSearchParams({
      action: "TEMPLATE",
      text: row.dataset.title,
      dates: toGCalDate(start) + "/" + toGCalDate(end),
    });
    if (row.dataset.location) calParams.set("location", row.dataset.location);
    detailAddCalendar.href = "https://calendar.google.com/calendar/render?" + calParams.toString();

    detailPanel.hidden = false;
    setActivePin(id);

    if (row.dataset.lat && row.dataset.lng && window.WAIG_MAP) {
      window.WAIG_MAP.flyTo({ center: [parseFloat(row.dataset.lng), parseFloat(row.dataset.lat)], zoom: 10 });
    }
  }

  function closeDetail() {
    selectedId = null;
    detailPanel.hidden = true;
    rows.forEach((r) => r.setAttribute("aria-selected", "false"));
    setActivePin(null);
  }

  rows.forEach((row) => {
    row.addEventListener("click", () => selectBooking(row.dataset.bookingId));
  });
  detailClose.addEventListener("click", closeDetail);

  // ---------------------------------------------------------------- //
  // Map (Mapbox GL, only if a token is configured)                    //
  // ---------------------------------------------------------------- //

  const markersById = {};

  function setActivePin(id) {
    Object.entries(markersById).forEach(([bookingId, marker]) => {
      marker.getElement().classList.toggle("active", bookingId === id);
    });
  }

  // Mapbox GL's WebGL paint properties need a real color (hex/rgb), not a
  // CSS custom property reference - resolve it once against the CSSOM so
  // path colors stay in sync with the same tokens.css values the pins use.
  function resolveColor(cssValue) {
    const match = /var\((--[\w-]+)\)/.exec(cssValue || "");
    if (!match) return cssValue;
    return getComputedStyle(document.documentElement).getPropertyValue(match[1]).trim();
  }

  function toRad(deg) {
    return (deg * Math.PI) / 180;
  }
  function toDeg(rad) {
    return (rad * 180) / Math.PI;
  }

  // Spherical interpolation along the great-circle between two points -
  // the natural-looking curved path on a globe, not a straight Mercator
  // line. Standard slerp formula (Ed Williams' Aviation Formulary).
  function greatCircleArc(start, end, numPoints) {
    numPoints = numPoints || 64;
    const [lng1, lat1] = start;
    const [lng2, lat2] = end;
    const phi1 = toRad(lat1);
    const lambda1 = toRad(lng1);
    const phi2 = toRad(lat2);
    const lambda2 = toRad(lng2);

    const d =
      2 *
      Math.asin(
        Math.sqrt(
          Math.sin((phi2 - phi1) / 2) ** 2 +
            Math.cos(phi1) * Math.cos(phi2) * Math.sin((lambda2 - lambda1) / 2) ** 2,
        ),
      );

    if (d === 0) return [start, end];

    const coords = [];
    for (let i = 0; i <= numPoints; i++) {
      const f = i / numPoints;
      const A = Math.sin((1 - f) * d) / Math.sin(d);
      const B = Math.sin(f * d) / Math.sin(d);
      const x = A * Math.cos(phi1) * Math.cos(lambda1) + B * Math.cos(phi2) * Math.cos(lambda2);
      const y = A * Math.cos(phi1) * Math.sin(lambda1) + B * Math.cos(phi2) * Math.sin(lambda2);
      const z = A * Math.sin(phi1) + B * Math.sin(phi2);
      coords.push([toDeg(Math.atan2(y, x)), toDeg(Math.atan2(z, Math.sqrt(x * x + y * y)))]);
    }
    return coords;
  }

  function waitForMapLoad(map) {
    if (map.loaded()) return Promise.resolve();
    return new Promise((resolve) => map.once("load", resolve));
  }

  function addDestinationPin(map, lngLat, color) {
    const el = document.createElement("div");
    el.className = "map-pin";
    el.style.background = color;
    new mapboxgl.Marker({ element: el }).setLngLat(lngLat).addTo(map);
  }

  function addBookingPaths(map, located) {
    const withPath = located.filter((b) => b.destination_lat != null && b.destination_lng != null);
    if (withPath.length === 0) return;

    const features = withPath.map((booking) => {
      const row = rows.find((r) => r.dataset.bookingId === booking.id);
      const color = resolveColor(row ? row.dataset.color : "var(--mood-blue)");
      const start = [booking.lng, booking.lat];
      const end = [booking.destination_lng, booking.destination_lat];
      addDestinationPin(map, end, color);
      return {
        type: "Feature",
        properties: { color },
        geometry: { type: "LineString", coordinates: greatCircleArc(start, end) },
      };
    });

    map.addSource("booking-paths", {
      type: "geojson",
      data: { type: "FeatureCollection", features },
    });
    map.addLayer({
      id: "booking-paths-line",
      type: "line",
      source: "booking-paths",
      layout: { "line-join": "round", "line-cap": "round" },
      paint: {
        "line-color": ["get", "color"],
        "line-width": 2,
        "line-opacity": 0.85,
        "line-dasharray": [2, 2],
      },
    });
  }

  async function initMap() {
    if (typeof mapboxgl === "undefined" || !window.WAIG.mapboxToken) return;

    mapboxgl.accessToken = window.WAIG.mapboxToken;
    const map = new mapboxgl.Map({
      container: "map-canvas",
      style: "mapbox://styles/mapbox/dark-v11",
      center: [10, 25],
      zoom: 1.3,
      projection: "globe",
    });
    window.WAIG_MAP = map;

    // Atmosphere glow around the globe's edge - colors picked to match the
    // dark, warm map-panel background rather than Mapbox's default day sky.
    map.on("style.load", () => {
      map.setFog({
        color: "rgb(70, 50, 40)",
        "high-color": "rgb(30, 18, 12)",
        "horizon-blend": 0.03,
        "space-color": "rgb(10, 6, 4)",
        "star-intensity": 0.4,
      });
    });

    let located = [];
    try {
      const res = await fetch("/api/bookings");
      const bookings = await res.json();
      const now = new Date();
      // Mirrors group_into_trips' past/upcoming split server-side: a
      // booking counts as past once its (end_at, or start_at if there's no
      // end) has gone by. Keeps the map in sync with the timeline, which no
      // longer lists past trips at all.
      const upcoming = bookings.filter((b) => new Date(b.end_at || b.start_at) >= now);
      located = upcoming.filter((b) => b.lat != null && b.lng != null);
    } catch (err) {
      located = [];
    }

    const note = document.getElementById("map-note");
    if (located.length === 0) {
      note.hidden = false;
      note.textContent = "No located bookings yet";
    } else {
      note.hidden = false;
      note.textContent = `${located.length} located booking${located.length === 1 ? "" : "s"}`;
    }

    located.forEach((booking) => {
      const row = rows.find((r) => r.dataset.bookingId === booking.id);
      const el = document.createElement("div");
      el.className = "map-pin";
      el.style.background = row ? row.dataset.color : "var(--mood-blue)";
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        selectBooking(booking.id);
      });
      const marker = new mapboxgl.Marker({ element: el }).setLngLat([booking.lng, booking.lat]).addTo(map);
      markersById[booking.id] = marker;
    });

    await waitForMapLoad(map);
    addBookingPaths(map, located);

    if (located.length > 0) {
      const bounds = new mapboxgl.LngLatBounds();
      located.forEach((b) => {
        bounds.extend([b.lng, b.lat]);
        if (b.destination_lat != null && b.destination_lng != null) {
          bounds.extend([b.destination_lng, b.destination_lat]);
        }
      });
      map.fitBounds(bounds, { padding: 80, maxZoom: 9, duration: 0 });
    }
  }

  initMap();

  // Default to the Timeline tab under the mobile breakpoint.
  if (window.matchMedia("(max-width: 900px)").matches) {
    mapPanel.hidden = true;
  }
})();
