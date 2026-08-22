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
  // Sync button - streams newline-delimited progress events from       //
  // /sync/run so failures (e.g. expired Gmail auth) show up instead of //
  // silently resetting the button with no explanation.                 //
  // ---------------------------------------------------------------- //

  const syncStatus = document.getElementById("sync-status");
  const syncLabel = document.getElementById("sync-label");

  function setSyncLabel(text, title) {
    syncLabel.textContent = text;
    syncLabel.title = title || text;
  }

  syncBtn.addEventListener("click", async () => {
    syncBtn.disabled = true;
    syncBtn.classList.add("syncing");
    syncStatus.classList.remove("error");
    syncStatus.classList.add("active");
    setSyncLabel("Starting sync…");

    let sawError = false;
    let summary = null;

    try {
      const res = await fetch("/sync/run", { method: "POST" });
      if (!res.ok || !res.body) throw new Error("sync request failed");

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop(); // last line may be incomplete - wait for more

        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line);
          if (event.event === "start") {
            setSyncLabel(event.total > 0 ? `Checking 0 of ${event.total}…` : "Up to date");
          } else if (event.event === "progress") {
            setSyncLabel(`Checking ${event.checked} of ${event.total}…`);
          } else if (event.event === "booking_found") {
            setSyncLabel(`Found: ${event.title}`);
          } else if (event.event === "error") {
            sawError = true;
            syncStatus.classList.add("error");
            setSyncLabel(event.detail);
          } else if (event.event === "done") {
            summary = event.summary;
          }
        }
      }
    } catch (err) {
      sawError = true;
      syncStatus.classList.add("error");
      setSyncLabel("Sync failed - try again shortly.");
    }

    syncBtn.disabled = false;
    syncBtn.classList.remove("syncing");

    if (sawError) return; // leave the error message showing, don't reload over it

    if (summary) {
      const n = summary.bookings_found;
      setSyncLabel(n > 0 ? `${n} new booking${n === 1 ? "" : "s"} found` : "Up to date");
    }
    setTimeout(() => window.location.reload(), 900);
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

  // Mapbox paint properties want a hex/rgb string; deck.gl accessors want an
  // [r, g, b, a] array - both ultimately come from the same resolveColor()
  // output.
  function hexToRgb(hex) {
    const m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || "");
    if (!m) return [91, 169, 244]; // fallback: --mood-blue
    return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
  }

  function addBookingPaths(map, located) {
    const withPath = located.filter((b) => b.destination_lat != null && b.destination_lng != null);
    if (withPath.length === 0) return;

    const groundFeatures = [];
    const flightArcs = [];

    withPath.forEach((booking) => {
      const row = rows.find((r) => r.dataset.bookingId === booking.id);
      const color = resolveColor(row ? row.dataset.color : "var(--mood-blue)");
      const start = [booking.lng, booking.lat];
      const end = [booking.destination_lng, booking.destination_lat];
      addDestinationPin(map, end, color);

      const isFlight = (booking.category || "").trim().toLowerCase() === "flight";
      if (isFlight) {
        flightArcs.push({ sourcePosition: start, targetPosition: end, color: [...hexToRgb(color), 217] });
      } else {
        groundFeatures.push({
          type: "Feature",
          properties: { color },
          geometry: { type: "LineString", coordinates: greatCircleArc(start, end) },
        });
      }
    });

    if (groundFeatures.length > 0) {
      map.addSource("booking-paths", {
        type: "geojson",
        data: { type: "FeatureCollection", features: groundFeatures },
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

    // Flights get a real elevated arc instead of a flat line. Mapbox's own
    // line-z-offset only works in Mercator, not the globe projection we
    // used to be on - deck.gl's ArcLayer is purpose-built for exactly this
    // (source -> target with a great-circle ground track and real height),
    // interleaved into the same WebGL context via MapboxOverlay rather than
    // hand-rolling geometry in a custom layer.
    if (flightArcs.length > 0 && typeof deck !== "undefined") {
      const flightLayer = new deck.ArcLayer({
        id: "flight-arcs",
        data: flightArcs,
        greatCircle: true,
        getSourcePosition: (d) => d.sourcePosition,
        getTargetPosition: (d) => d.targetPosition,
        getSourceColor: (d) => d.color,
        getTargetColor: (d) => d.color,
        getWidth: 2,
        // ArcLayer's default (1) scales height to the point of looking like
        // a spike rather than a gentle arc - this is a starting point, not
        // a measured value, tune further once it's visible live.
        getHeight: 0.35,
      });
      map.addControl(new deck.MapboxOverlay({ interleaved: true, layers: [flightLayer] }));
    }
  }

  async function initMap() {
    if (typeof mapboxgl === "undefined" || !window.WAIG.mapboxToken) return;

    mapboxgl.accessToken = window.WAIG.mapboxToken;
    // Flat Mercator, not globe - deck.gl's ArcLayer (used below for elevated
    // flight arcs) only interleaves correctly with Mapbox in Mercator mode.
    // Pitch matters here, not just style: at pitch 0 the camera looks
    // straight down, so vertical elevation points almost directly at the
    // camera instead of sideways - an arc reads as a spike shooting up and
    // vanishing, not a curve. A tilted camera is what actually makes 3D
    // elevation visible as an arc shape at all.
    const map = new mapboxgl.Map({
      container: "map-canvas",
      style: "mapbox://styles/mapbox/light-v11",
      center: [10, 25],
      zoom: 1.3,
      pitch: 45,
      // Newer Mapbox styles default to globe themselves - omitting this
      // doesn't get you Mercator back, it just inherits that default. Has
      // to be explicit.
      projection: "mercator",
    });
    window.WAIG_MAP = map;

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
