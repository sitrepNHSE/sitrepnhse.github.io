// South East Incident Plotting Table — main application
(function () {
  "use strict";

  const UNIT_TYPES = [
    { id: "patrol",   label: "Patrol 4×4",  accent: "#facc15", lightbar: "#f59e0b", cheqA: "#facc15", cheqB: "#111827" },
    { id: "police",   label: "Police",      accent: "#3b82f6", lightbar: "#3b82f6", cheqA: "#facc15", cheqB: "#1d4ed8" },
    { id: "fire",     label: "Fire/Rescue", accent: "#ef4444", lightbar: "#ef4444", cheqA: "#facc15", cheqB: "#b91c1c" },
    { id: "ambulance", label: "Ambulance",  accent: "#22c55e", lightbar: "#3b82f6", cheqA: "#facc15", cheqB: "#16a34a" },
    { id: "recovery", label: "Recovery",    accent: "#10b981", lightbar: "#10b981", cheqA: "#facc15", cheqB: "#065f46" },
    { id: "tm",       label: "Contractor",  accent: "#a855f7", lightbar: "#f59e0b", cheqA: "#facc15", cheqB: "#581c87" },
    { id: "command",  label: "Command",     accent: "#e2e8f0", lightbar: "#facc15", cheqA: "#e2e8f0", cheqB: "#0f172a" },
  ];
  const TYPE_BY_ID = Object.fromEntries(UNIT_TYPES.map((t) => [t.id, t]));

  // Obviously fake demo preset call signs only (DEMO-01 to DEMO-08)
  const SEED_CALL_SIGNS = [
    { id: "cs-demo-1", callSign: "DEMO-01", group: "Demo Group A", type: "patrol" },
    { id: "cs-demo-2", callSign: "DEMO-02", group: "Demo Group A", type: "patrol" },
    { id: "cs-demo-3", callSign: "DEMO-03", group: "Demo Group A", type: "patrol" },
    { id: "cs-demo-4", callSign: "DEMO-04", group: "Demo Group A", type: "police" },
    { id: "cs-demo-5", callSign: "DEMO-05", group: "Demo Group B", type: "patrol" },
    { id: "cs-demo-6", callSign: "DEMO-06", group: "Demo Group B", type: "recovery" },
    { id: "cs-demo-7", callSign: "DEMO-07", group: "Demo Group B", type: "tm" },
    { id: "cs-demo-8", callSign: "DEMO-08", group: "Demo Group B", type: "command" },
  ];

  // 4 clearly labelled DEMO counters on M25 J6–J8 and M23 J9
  function makeSeedUnits() {
    const now = Date.now();
    return [
      {
        id: "demo-u1",
        callSign: "DEMO-01",
        type: "patrol",
        lat: 51.26267,
        lon: -0.12856,
        road: "M25",
        junction: "J7",
        postRef: "CR3",
        locationLabel: "M25 J7 northbound exit slip",
        snapKind: "slip",
        isDemo: true,
        updatedBy: "Demo Desk",
        updatedAt: now - 10 * 60 * 1000,
      },
      {
        id: "demo-u2",
        callSign: "DEMO-02",
        type: "patrol",
        lat: 51.25856,
        lon: -0.06261,
        road: "M25",
        junction: "J6",
        postRef: "P41/4A",
        locationLabel: "M25 J6 clockwise exit slip (Eastbourne)",
        snapKind: "slip",
        isDemo: true,
        updatedBy: "Demo Desk",
        updatedAt: now - 18 * 60 * 1000,
      },
      {
        id: "demo-u3",
        callSign: "DEMO-03",
        type: "patrol",
        lat: 51.25844,
        lon: -0.19684,
        road: "M25",
        junction: "J8",
        postRef: "P51/3A",
        locationLabel: "M25 J8 clockwise exit slip (Reigate)",
        snapKind: "slip",
        isDemo: true,
        updatedBy: "Demo Desk",
        updatedAt: now - 25 * 60 * 1000,
      },
      {
        id: "demo-u4",
        callSign: "DEMO-04",
        type: "police",
        lat: 51.15931,
        lon: -0.15337,
        road: "M23",
        junction: "J9",
        postRef: "P44/2L",
        locationLabel: "M23 J9 westbound exit slip (South Terminal)",
        snapKind: "slip",
        isDemo: true,
        updatedBy: "Demo Desk",
        updatedAt: now - 32 * 60 * 1000,
      },
    ];
  }

  // Original custom SVG: side-on 4x4 patrol vehicle with hi-vis yellow & black Battenburg-style chequers
  const WHEEL = (cx) =>
    '<circle cx="' + cx + '" cy="21.2" r="4.4" fill="#0f172a" stroke="#cbd5e1" stroke-width="1.1"/>' +
    '<circle cx="' + cx + '" cy="21.2" r="1.7" fill="#94a3b8"/>';
  const svgWrap = (inner) =>
    '<svg class="unit-svg" viewBox="0 0 56 28" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' + inner + "</svg>";

  // Battenburg band of alternating blocks (2 rows) between x0 and x1
  function battenburg(x0, x1, y, h, a, b, n) {
    const w = (x1 - x0) / n;
    let s = "";
    for (let i = 0; i < n; i++) {
      const x = (x0 + i * w).toFixed(2);
      s += '<rect x="' + x + '" y="' + y + '" width="' + (w + 0.05).toFixed(2) + '" height="' + h / 2 + '" fill="' + (i % 2 ? b : a) + '"/>';
      s += '<rect x="' + x + '" y="' + (y + h / 2) + '" width="' + (w + 0.05).toFixed(2) + '" height="' + h / 2 + '" fill="' + (i % 2 ? a : b) + '"/>';
    }
    return s;
  }

  function patrolSvg(t) {
    return `<svg class="unit-svg" viewBox="0 0 56 28" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <!-- Lightbar -->
      <rect x="20" y="1.5" width="13" height="3.2" rx="1.5" fill="${t.lightbar}" stroke="#0f172a" stroke-width="1"/>
      <rect x="25" y="1.8" width="3" height="2.6" fill="#ffffff" opacity="0.85"/>
      <!-- 4x4 Body silhouette -->
      <path d="M5 19 L5 13.5 L12 12 L16.5 5.5 L39 5.5 L45 11.5 L51 12.5 L52 19 Z" fill="#1e293b" stroke="#0f172a" stroke-width="1.4" stroke-linejoin="round"/>
      <!-- Hi-vis yellow roof & bonnet stripe -->
      <path d="M17 6.5 L38.5 6.5 L38.5 7.7 L16.5 7.7 Z" fill="${t.cheqA}"/>
      <path d="M6 13.4 L12.5 12.4 L12.5 14 L6 14.5 Z" fill="${t.cheqA}"/>
      <!-- Windows -->
      <path d="M17.5 7.8 L25 7.8 L25 12 L14.5 12 Z" fill="#93c5fd" opacity="0.88"/>
      <rect x="26.5" y="7.8" width="8.5" height="4.2" rx="0.6" fill="#93c5fd" opacity="0.88"/>
      <path d="M36.5 7.8 L39 7.8 L43.2 12 L36.5 12 Z" fill="#93c5fd" opacity="0.88"/>
      <!-- Battenburg-style chequered flank (2 rows) -->
      <rect x="11" y="13.2" width="5.5" height="2.6" fill="${t.cheqA}"/>
      <rect x="16.5" y="13.2" width="5.5" height="2.6" fill="${t.cheqB}"/>
      <rect x="22" y="13.2" width="5.5" height="2.6" fill="${t.cheqA}"/>
      <rect x="27.5" y="13.2" width="5.5" height="2.6" fill="${t.cheqB}"/>
      <rect x="33" y="13.2" width="5.5" height="2.6" fill="${t.cheqA}"/>
      <rect x="38.5" y="13.2" width="5.5" height="2.6" fill="${t.cheqB}"/>
      <rect x="44" y="13.2" width="5.5" height="2.6" fill="${t.cheqA}"/>

      <rect x="11" y="15.8" width="5.5" height="2.6" fill="${t.cheqB}"/>
      <rect x="16.5" y="15.8" width="5.5" height="2.6" fill="${t.cheqA}"/>
      <rect x="22" y="15.8" width="5.5" height="2.6" fill="${t.cheqB}"/>
      <rect x="27.5" y="15.8" width="5.5" height="2.6" fill="${t.cheqA}"/>
      <rect x="33" y="15.8" width="5.5" height="2.6" fill="${t.cheqB}"/>
      <rect x="38.5" y="15.8" width="5.5" height="2.6" fill="${t.cheqA}"/>
      <rect x="44" y="15.8" width="5.5" height="2.6" fill="${t.cheqB}"/>
      <!-- Headlight & taillight -->
      <rect x="5.2" y="14.5" width="2.4" height="2.2" rx="0.5" fill="#fef08a"/>
      <rect x="49.5" y="14" width="2.2" height="2.4" rx="0.5" fill="#ef4444"/>
      <!-- Wheels -->
      <circle cx="15" cy="21" r="4.8" fill="#0f172a" stroke="#e2e8f0" stroke-width="1.2"/>
      <circle cx="15" cy="21" r="1.9" fill="#94a3b8"/>
      <circle cx="42" cy="21" r="4.8" fill="#0f172a" stroke="#e2e8f0" stroke-width="1.2"/>
      <circle cx="42" cy="21" r="1.9" fill="#94a3b8"/>
    </svg>`;
  }

  // Contractor: UK traffic-management IPV-style panel van (front to the left),
  // white cab, yellow box body, amber beacon bar, red/yellow chevrons on the rear.
  let ipvClipSeq = 0;
  function ipvSvg() {
    const cid = "ipv-rear-" + (++ipvClipSeq);
    let chev = '<clipPath id="' + cid + '"><rect x="46.2" y="8.6" width="6.6" height="10.8"/></clipPath>';
    chev += '<g clip-path="url(#' + cid + ')">';
    for (let i = -3; i < 7; i++) {
      const y = 8.6 + i * 2.2;
      chev += '<polygon points="46.2,' + y + ' 49.5,' + (y + 1.8) + ' 52.8,' + y + ' 52.8,' + (y + 1.1) + ' 49.5,' + (y + 2.9) + ' 46.2,' + (y + 1.1) + '" fill="' + (i % 2 ? "#facc15" : "#dc2626") + '"/>';
    }
    chev += "</g>";
    return svgWrap(
      // amber beacon bar
      '<rect x="12" y="1.4" width="12" height="3" rx="1.3" fill="#f59e0b" stroke="#0f172a" stroke-width="0.9"/>' +
      '<rect x="16.5" y="1.8" width="3" height="2.2" fill="#fde68a"/>' +
      // body
      '<path d="M3 19.4 L3 12.6 L5.5 11.4 L8.2 5 L24 5 L26 8 L52.8 8 L52.8 19.4 Z" fill="#facc15" stroke="#0f172a" stroke-width="1.3" stroke-linejoin="round"/>' +
      // white cab
      '<path d="M3.6 18.8 L3.6 12.9 L5.9 11.8 L8.6 5.6 L15.6 5.6 L15.6 18.8 Z" fill="#f8fafc"/>' +
      // windscreen & cab window
      '<path d="M9 6.4 L14.8 6.4 L14.8 11.2 L6.8 11.2 Z" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.6"/>' +
      '<line x1="15.6" y1="5.6" x2="15.6" y2="19" stroke="#0f172a" stroke-width="0.6"/>' +
      // yellow reflective band along box
      '<rect x="17" y="13.6" width="28.6" height="2" fill="#fef08a"/>' +
      '<rect x="17" y="16.2" width="28.6" height="1" fill="#f97316"/>' +
      chev +
      '<rect x="46.2" y="8.6" width="6.6" height="10.8" fill="none" stroke="#0f172a" stroke-width="0.6"/>' +
      // headlight, bumper
      '<rect x="3.1" y="13.4" width="2" height="2.2" rx="0.4" fill="#fef9c3" stroke="#0f172a" stroke-width="0.4"/>' +
      '<rect x="2.4" y="17.4" width="3" height="2" fill="#334155"/>' +
      WHEEL(14) + WHEEL(42)
    );
  }

  // Police: UK police car (front to the left), white body, blue/yellow Battenburg, blue light bar.
  function policeSvg() {
    return svgWrap(
      '<rect x="21" y="1.4" width="12" height="3" rx="1.3" fill="#2563eb" stroke="#0f172a" stroke-width="0.9"/>' +
      '<rect x="22" y="1.8" width="3" height="2.2" fill="#93c5fd"/>' +
      '<rect x="29" y="1.8" width="3" height="2.2" fill="#93c5fd"/>' +
      '<path d="M3.5 19.2 L3.5 15 L6 13.6 L14 12.6 L19.5 6.6 L35.5 6.4 L41.5 12.4 L50.5 13.4 L52.5 15.2 L52.5 19.2 Z" fill="#f8fafc" stroke="#0f172a" stroke-width="1.3" stroke-linejoin="round"/>' +
      // windows
      '<path d="M20.4 7.4 L26.8 7.3 L26.8 12.2 L16.4 12.2 Z" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      '<path d="M27.8 7.3 L34.8 7.2 L39.4 12.2 L27.8 12.2 Z" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      battenburg(6, 50.5, 13.6, 4.8, "#facc15", "#1d4ed8", 9) +
      '<rect x="3.6" y="14.6" width="2.2" height="1.8" rx="0.4" fill="#fef9c3"/>' +
      '<rect x="50.6" y="14.4" width="1.8" height="2.2" rx="0.4" fill="#ef4444"/>' +
      WHEEL(14.5) + WHEEL(42)
    );
  }

  // Fire: red fire engine (cab to the left) with ladder on top and blue lights.
  function fireSvg() {
    let rungs = "";
    for (let x = 18; x <= 50; x += 3.2) rungs += '<line x1="' + x + '" y1="3.2" x2="' + x + '" y2="5.6" stroke="#cbd5e1" stroke-width="0.7"/>';
    let lockers = "";
    for (const x of [19, 27.5, 36]) lockers += '<rect x="' + x + '" y="11.4" width="7.4" height="7" rx="0.6" fill="#b91c1c" stroke="#7f1d1d" stroke-width="0.5"/><line x1="' + (x + 1.5) + '" y1="12.6" x2="' + (x + 5.9) + '" y2="12.6" stroke="#e2e8f0" stroke-width="0.6"/>';
    return svgWrap(
      // ladder
      '<rect x="16" y="3" width="36.5" height="0.9" fill="#e2e8f0"/>' +
      '<rect x="16" y="5.4" width="36.5" height="0.9" fill="#e2e8f0"/>' +
      rungs +
      // blue light bar on cab
      '<rect x="6.5" y="3.2" width="8" height="2.8" rx="1.2" fill="#2563eb" stroke="#0f172a" stroke-width="0.8"/>' +
      '<rect x="9.3" y="3.6" width="2.4" height="2" fill="#bfdbfe"/>' +
      // body
      '<path d="M3 19.4 L3 9.2 L4.6 6.4 L15.5 6.4 L16.5 8 L52.8 8 L52.8 19.4 Z" fill="#dc2626" stroke="#0f172a" stroke-width="1.3" stroke-linejoin="round"/>' +
      // cab windscreen & door window
      '<path d="M4.4 9.4 L5.4 7.2 L9.4 7.2 L9.4 11.4 L4.4 11.4 Z" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      '<rect x="10.2" y="7.2" width="4.6" height="4.2" rx="0.4" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      lockers +
      // yellow reflective stripe
      '<rect x="3.4" y="18" width="49" height="1.2" fill="#facc15"/>' +
      '<rect x="3.1" y="12.6" width="1.6" height="2.2" rx="0.3" fill="#fef9c3"/>' +
      WHEEL(12.5) + WHEEL(43.5)
    );
  }

  // Ambulance: UK box ambulance (cab to the left), yellow body, green/yellow Battenburg, blue lights.
  function ambulanceSvg() {
    return svgWrap(
      '<rect x="9" y="1.2" width="9" height="2.8" rx="1.2" fill="#2563eb" stroke="#0f172a" stroke-width="0.8"/>' +
      '<rect x="12.2" y="1.6" width="2.6" height="2" fill="#bfdbfe"/>' +
      '<rect x="30" y="1.2" width="7" height="2.6" rx="1.1" fill="#2563eb" stroke="#0f172a" stroke-width="0.8"/>' +
      // body: cab + box
      '<path d="M3 19.4 L3 12.4 L5 11.2 L8 4.6 L19 4.6 L20 7 L52.8 7 L52.8 19.4 Z" fill="#facc15" stroke="#0f172a" stroke-width="1.3" stroke-linejoin="round"/>' +
      // windscreen & cab door window
      '<path d="M8.6 5.4 L13.6 5.4 L13.6 10.8 L6.2 10.8 Z" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      '<rect x="14.4" y="5.4" width="4" height="5.4" rx="0.4" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      // box side window
      '<rect x="24" y="8.4" width="9" height="3.4" rx="0.4" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      battenburg(20.5, 52.2, 12.8, 5.4, "#facc15", "#16a34a", 6) +
      // green stripe on cab
      '<rect x="3.4" y="14" width="16.6" height="1.6" fill="#16a34a"/>' +
      '<rect x="3.1" y="12.8" width="1.8" height="2" rx="0.3" fill="#fef9c3"/>' +
      WHEEL(13.5) + WHEEL(43)
    );
  }


  // Recovery: UK flatbed / slide-deck recovery truck (cab to the left),
  // white cab, yellow flat bed, amber beacons on the cab roof, red/yellow chevrons at the rear.
  let recoveryClipSeq = 0;
  function recoverySvg() {
    const cid = "rec-rear-" + (++recoveryClipSeq);
    let chev = '<clipPath id="' + cid + '"><rect x="49.2" y="13.2" width="4.4" height="6.4"/></clipPath>';
    chev += '<g clip-path="url(#' + cid + ')">';
    for (let i = -2; i < 6; i++) {
      const y = 13.2 + i * 1.8;
      chev += '<polygon points="49.2,' + y + ' 51.4,' + (y + 1.4) + ' 53.6,' + y + ' 53.6,' + (y + 0.9) + ' 51.4,' + (y + 2.3) + ' 49.2,' + (y + 0.9) + '" fill="' + (i % 2 ? "#facc15" : "#dc2626") + '"/>';
    }
    chev += "</g>";
    return svgWrap(
      // twin amber beacons on cab roof
      '<rect x="6.2" y="2.2" width="3.6" height="3" rx="0.9" fill="#f59e0b" stroke="#0f172a" stroke-width="0.8"/>' +
      '<rect x="12.4" y="2.2" width="3.6" height="3" rx="0.9" fill="#f59e0b" stroke="#0f172a" stroke-width="0.8"/>' +
      '<rect x="7.2" y="2.7" width="1.6" height="2" fill="#fde68a"/>' +
      '<rect x="13.4" y="2.7" width="1.6" height="2" fill="#fde68a"/>' +
      // chassis rail
      '<rect x="3" y="17.6" width="50.6" height="2" fill="#334155" stroke="#0f172a" stroke-width="0.6"/>' +
      // flat bed / slide deck with side rail
      '<path d="M19.5 12.2 L53.6 12.2 L53.6 17.8 L19.5 17.8 Z" fill="#facc15" stroke="#0f172a" stroke-width="1.1" stroke-linejoin="round"/>' +
      '<rect x="19.5" y="12.2" width="34.1" height="1.4" fill="#fef9c3"/>' +
      '<rect x="20.2" y="15.2" width="28.4" height="1.4" fill="#f97316"/>' +
      chev +
      '<rect x="49.2" y="13.2" width="4.4" height="6.4" fill="none" stroke="#0f172a" stroke-width="0.5"/>' +
      // cab (white) with sloped bonnet
      '<path d="M2.6 18.2 L2.6 12.4 L4.4 11.2 L6.4 5.2 L18.4 5.2 L18.4 18.2 Z" fill="#f8fafc" stroke="#0f172a" stroke-width="1.2" stroke-linejoin="round"/>' +
      // windscreen and door window
      '<path d="M6.9 6.1 L11.6 6.1 L11.6 11 L5 11 Z" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      '<rect x="12.4" y="6.1" width="5" height="4.9" rx="0.4" fill="#7dd3fc" stroke="#0f172a" stroke-width="0.5"/>' +
      // yellow cab stripe
      '<rect x="3" y="13.2" width="15" height="1.8" fill="#facc15"/>' +
      // headlight and bumper
      '<rect x="2.7" y="12.6" width="1.8" height="2" rx="0.3" fill="#fef9c3" stroke="#0f172a" stroke-width="0.4"/>' +
      '<rect x="2" y="16.6" width="2.6" height="1.8" fill="#334155"/>' +
      // headboard behind cab
      '<rect x="18.6" y="9.2" width="1.6" height="3.2" fill="#64748b" stroke="#0f172a" stroke-width="0.4"/>' +
      WHEEL(11.5) + WHEEL(42.5)
    );
  }

  function vehicleSvg(typeId) {
    const t = TYPE_BY_ID[typeId] || UNIT_TYPES[0];
    if (t.id === "tm") return ipvSvg();
    if (t.id === "police") return policeSvg();
    if (t.id === "fire") return fireSvg();
    if (t.id === "ambulance") return ambulanceSvg();
    if (t.id === "recovery") return recoverySvg();
    return patrolSvg(t);
  }

  // State
  let map;
  let store;
  let units = [];
  let callSigns = [];
  let selectedUnitId = null;
  let markersById = new Map();
  let slipOverlayLayer;
  let postOverlayLayer;
  let searchHighlightLayer;

  // Spatial datasets
  let roads = [];
  let tns = [];
  let posts = [];       // [roadIdx, ref, tnIdx, lat, lon, lt]
  let junctions = [];   // [road, junc, lat, lon]
  let slips = [];       // [id, road, junc, label, postRef, midLat, midLon, coords]
  let jpoints = [];     // [road, junction, junctionLabel, kind, direction, label, lat, lon, nearestPostRef, junctionName]
  let jGrid = new Map();
  let postGrid = new Map();
  let mainGrid = new Map(); // main-carriageway P posts (standard P ref, not slip/link records)
  let slipGrid = new Map();

  // Add/Edit state
  let editingUnitId = null;
  let selectedTypeId = "patrol";
  let pendingPlace = null; // { callSign, type }
  let chosenDirectLoc = null; // { lat, lon, road, junction, postRef, locationLabel, snapKind }

  // Settings
  function getDeskName() {
    return localStorage.getItem("nh_se_desk_name") || (store && store.mode === "supabase" ? "Desk" : "Demo Desk");
  }
  function setDeskName(name) {
    const clean = (name || "").trim();
    if (clean) localStorage.setItem("nh_se_desk_name", clean);
  }
  function getAutoClearHours() {
    const saved = localStorage.getItem("nh_se_autoclear_hours");
    if (saved !== null) return Number(saved);
    return Number((window.INCIDENT_MAP_CONFIG && window.INCIDENT_MAP_CONFIG.defaultAutoClearHours) ?? 12);
  }
  function setAutoClearHours(h) {
    localStorage.setItem("nh_se_autoclear_hours", String(h));
  }

  // Formatting (Europe/London)
  function formatLondonTime(ts) {
    const d = new Date(ts);
    const now = new Date();
    const fmtTime = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/London",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(d);
    const sameDay =
      new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", dateStyle: "short" }).format(d) ===
      new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", dateStyle: "short" }).format(now);
    if (sameDay) return fmtTime + " UK";
    const fmtDate = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/London",
      day: "2-digit",
      month: "short",
    }).format(d);
    return fmtDate + " " + fmtTime + " UK";
  }

  function uid(prefix) {
    return prefix + "-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 7);
  }

  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }


  // ---------- Visible errors for shared (Supabase) storage ----------
  function errMsg(err) {
    if (!err) return "unknown error";
    if (typeof err === "string") return err;
    return err.message || err.error_description || err.details || err.hint || String(err);
  }
  function reportStoreError(action, err) {
    console.warn(action, err);
    const shared = store && store.mode === "supabase";
    showToast((shared ? "Couldn't save to shared table" : "Couldn't save") + " (" + action + "): " + errMsg(err), true);
  }
  function showLoadBanner(msg) {
    const b = document.getElementById("load-banner");
    if (!b) return;
    if (msg) { b.textContent = msg; b.classList.remove("hidden"); }
    else b.classList.add("hidden");
  }
  // Runs a storage write; on failure shows a toast and returns false.
  async function tryStore(action, fn) {
    try { await fn(); return true; }
    catch (err) { reportStoreError(action, err); return false; }
  }

  let toastTimer = null;
  function showToast(msg, isError) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.toggle("toast-error", Boolean(isError));
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), isError ? 7000 : 2800);
  }

  // Fast equirectangular distance in metres
  function distM(lat1, lon1, lat2, lon2) {
    const dy = (lat2 - lat1) * 111320;
    const dx = (lon2 - lon1) * 111320 * Math.cos(((lat1 + lat2) * Math.PI) / 360);
    return Math.hypot(dx, dy);
  }

  function buildSpatialGrids() {
    postGrid.clear();
    for (let i = 0; i < posts.length; i++) {
      const p = posts[i];
      const key = Math.floor(p[3] * 100) + "," + Math.floor(p[4] * 100);
      let arr = postGrid.get(key);
      if (!arr) { arr = []; postGrid.set(key, arr); }
      arr.push(i);
    }
    // Main-carriageway posts: standard P<km>/<tenth><letter> refs that are not slip/link records.
    // Slip/link markers (e.g. CR3, or P posts recorded as SLIP) stay valid and are never replaced.
    mainGrid.clear();
    for (let i = 0; i < posts.length; i++) {
      const p = posts[i];
      if (p[5] === "S" || !/^P\d+\/\d[A-Z]$/.test(p[1])) continue;
      const key = Math.floor(p[3] * 100) + "," + Math.floor(p[4] * 100);
      let arr = mainGrid.get(key);
      if (!arr) { arr = []; mainGrid.set(key, arr); }
      arr.push(i);
    }
    slipGrid.clear();
    for (let i = 0; i < slips.length; i++) {
      const s = slips[i];
      const key = Math.floor(s[5] * 100) + "," + Math.floor(s[6] * 100);
      let arr = slipGrid.get(key);
      if (!arr) { arr = []; slipGrid.set(key, arr); }
      arr.push(i);
    }
  }

  function buildJunctionGrid() {
    jGrid.clear();
    for (let i = 0; i < jpoints.length; i++) {
      const p = jpoints[i];
      const key = Math.floor(p[6] * 100) + "," + Math.floor(p[7] * 100);
      let arr = jGrid.get(key);
      if (!arr) { arr = []; jGrid.set(key, arr); }
      arr.push(i);
    }
  }

  // Position saved for a junction plot point (roundabout / junction centre / entry or exit slip).
  // Same fields as any other position, so it is stored exactly like a marker post or slip position.
  function junctionPointSnap(p) {
    const slip = p[3] === "entry" || p[3] === "exit";
    return {
      lat: p[6],
      lon: p[7],
      road: p[0],
      junction: p[1] || "",
      postRef: p[8] || "",
      locationLabel: p[5],
      snapKind: slip ? "slip" : "junction",
    };
  }

  function nearestJunctionPoint(lat, lon, maxM) {
    const gx = Math.floor(lat * 100), gy = Math.floor(lon * 100);
    let best = null, bd = maxM;
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        const arr = jGrid.get((gx + dx) + "," + (gy + dy));
        if (!arr) continue;
        for (const idx of arr) {
          const p = jpoints[idx];
          const d = distM(lat, lon, p[6], p[7]);
          if (d < bd) { bd = d; best = p; }
        }
      }
    }
    return best ? { p: best, d: bd } : null;
  }

  function nearestPostDist(lat, lon, maxM) {
    const gx = Math.floor(lat * 100), gy = Math.floor(lon * 100);
    let bd = maxM;
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        const arr = postGrid.get((gx + dx) + "," + (gy + dy));
        if (!arr) continue;
        for (const idx of arr) {
          const p = posts[idx];
          const d = distM(lat, lon, p[3], p[4]);
          if (d < bd) bd = d;
        }
      }
    }
    return bd;
  }

  const JPOINT_SNAP_M = 45;   // tap within 45 m of a junction plot point
  const POST_KEEP_M = 15;     // ...unless a marker post (incl. CR3-style slip/link markers) is within 15 m

  // Snap lat/lon to nearest slip road (within 65 m) or nearest marker post (within 800 m).
  // Junction plot points win when the tap is close to one and not on a marker post.
  function snapLocation(lat, lon) {
    const jp = nearestJunctionPoint(lat, lon, JPOINT_SNAP_M);
    if (jp && nearestPostDist(lat, lon, POST_KEEP_M + 1) > POST_KEEP_M) {
      return junctionPointSnap(jp.p);
    }
    return snapLegacy(lat, lon);
  }

  function snapLegacy(lat, lon) {
    const gx = Math.floor(lat * 100);
    const gy = Math.floor(lon * 100);

    // 1. Check nearby slip roads first
    let bestSlip = null;
    let bestSlipDist = 65;
    let bestSlipPt = null;
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        const arr = slipGrid.get((gx + dx) + "," + (gy + dy));
        if (!arr) continue;
        for (const idx of arr) {
          const s = slips[idx];
          const coords = s[7];
          for (let k = 0; k < coords.length; k++) {
            const d = distM(lat, lon, coords[k][0], coords[k][1]);
            if (d < bestSlipDist) {
              bestSlipDist = d;
              bestSlip = s;
              bestSlipPt = coords[k];
            }
          }
        }
      }
    }
    if (bestSlip) {
      return {
        lat: bestSlip[5],
        lon: bestSlip[6],
        road: bestSlip[1],
        junction: bestSlip[2],
        postRef: bestSlip[4],
        locationLabel: bestSlip[3],
        snapKind: "slip",
      };
    }

    // 2. Otherwise snap to nearest marker post within 800 m
    let bestPost = null;
    let bestPostDist = 800;
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        const arr = postGrid.get((gx + dx) + "," + (gy + dy));
        if (!arr) continue;
        for (const idx of arr) {
          const p = posts[idx];
          const d = distM(lat, lon, p[3], p[4]);
          if (d < bestPostDist) {
            bestPostDist = d;
            bestPost = p;
          }
        }
      }
    }
    if (bestPost) {
      const road = roads[bestPost[0]];
      const tn = tns[bestPost[2]];
      const jm = tn.match(/\bJ(\d+[A-Z]?)\b/i);
      const junc = jm ? "J" + jm[1].toUpperCase() : "";
      return {
        lat: bestPost[3],
        lon: bestPost[4],
        road,
        junction: junc,
        postRef: bestPost[1],
        locationLabel: road + " " + tn + " (" + bestPost[1] + ")",
        snapKind: "post",
      };
    }

    // 3. Fallback if dropped far from any NH South East road
    return {
      lat: Number(lat.toFixed(5)),
      lon: Number(lon.toFixed(5)),
      road: "",
      junction: "",
      postRef: "Off-network",
      locationLabel: lat.toFixed(4) + ", " + lon.toFixed(4),
      snapKind: "free",
    };
  }


  // Nearest main-carriageway P post to a point (same road preferred). Secondary info only.
  function nearestCarriagewayPost(lat, lon, road) {
    let bestSame = null, bestSameD = 3000, bestAny = null, bestAnyD = 3000;
    const gx = Math.floor(lat * 100), gy = Math.floor(lon * 100);
    for (let dx = -3; dx <= 3; dx++) {
      for (let dy = -3; dy <= 3; dy++) {
        const arr = mainGrid.get((gx + dx) + "," + (gy + dy));
        if (!arr) continue;
        for (const idx of arr) {
          const p = posts[idx];
          const d = distM(lat, lon, p[3], p[4]);
          if (d < bestAnyD) { bestAnyD = d; bestAny = p; }
          if (road && roads[p[0]] === road && d < bestSameD) { bestSameD = d; bestSame = p; }
        }
      }
    }
    const b = bestSame || bestAny;
    return b ? { road: roads[b[0]], ref: b[1] } : null;
  }

  // True when a unit's primary marker is a slip/link marker rather than a main-carriageway post.
  function isSlipOrLinkMarker(u) {
    if (u.snapKind === "slip") return true;
    const ref = u.postRef || "";
    if (!ref || ref === "Off-network") return false;
    if (!/^P\d+\/\d[A-Z]$/.test(ref)) return true;
    return posts.some((p) => p[1] === ref && roads[p[0]] === u.road && p[5] === "S");
  }

  // Search junctions, marker posts, and slips
  function searchLocations(query, limit = 12) {
    const q = (query || "").replace(/-/g, " ").trim().toUpperCase();
    if (!q) return [];
    const tokens = q.split(/\s+/).filter(Boolean);
    const out = [];

    // 1. Junctions (exact/prefix matches like "M25 J7" or "J7")
    for (let i = 0; i < junctions.length && out.length < limit; i++) {
      const j = junctions[i];
      const full = (j[0] + " " + j[1]).toUpperCase();
      if (tokens.every((t) => full.includes(t))) {
        out.push({
          kind: "Junction",
          title: j[0] + " " + j[1],
          lat: j[2],
          lon: j[3],
          zoom: 15,
          snap: () => snapLocation(j[2], j[3]),
        });
      }
    }

    // 1b. Junction plot points ("M25 J5 roundabout", "M25 J5 CW entry slip")
    const jMatches = [];
    for (let i = 0; i < jpoints.length; i++) {
      const p = jpoints[i];
      const hay = (p[5] + " " + (p[9] || "") + " " + p[2] + (p[10] ? " " + p[10] + " SLIP" : "")).toUpperCase().replace(/-/g, " ").replace(/ANTI-CLOCKWISE/g, "ACW").replace(/CLOCKWISE/g, "CW");
      const hay2 = hay.replace(/\bACW\b/g, "ANTI-CLOCKWISE").replace(/\bCW\b/g, "CLOCKWISE");
      const words = (hay + " " + hay2).split(/\s+/);
      if (tokens.every((t) => t.length === 1 ? words.includes(t) : (hay.includes(t) || hay2.includes(t)))) {
        jMatches.push(p);
      }
    }
    const kindName = { roundabout: "Roundabout", junction: "Junction", entry: "Entry slip", exit: "Exit slip" };
    for (const p of jMatches) {
      if (out.length >= limit + 8) break;
      out.push({
        kind: kindName[p[3]] || "Junction",
        title: p[5] + (p[9] && !p[5].includes(p[9]) ? " · " + p[9] : ""),
        lat: p[6],
        lon: p[7],
        zoom: 16,
        snap: () => junctionPointSnap(p),
      });
    }

    // 2. Marker posts (like "M25 P45/6A" or "P45/6A" or "P150")
    for (let i = 0; i < posts.length && out.length < limit; i++) {
      const p = posts[i];
      const road = roads[p[0]];
      const ref = p[1];
      const tn = tns[p[2]];
      const hay = (road + " " + ref + " " + tn).toUpperCase();
      if (tokens.every((t) => hay.includes(t))) {
        out.push({
          kind: "Post",
          title: road + " " + ref + " · " + tn,
          lat: p[3],
          lon: p[4],
          zoom: 16,
          snap: () => {
            const jm = tn.match(/\bJ(\d+[A-Z]?)\b/i);
            return {
              lat: p[3],
              lon: p[4],
              road,
              junction: jm ? "J" + jm[1].toUpperCase() : "",
              postRef: ref,
              locationLabel: road + " " + tn + " (" + ref + ")",
              snapKind: "post",
            };
          },
        });
      }
    }

    // 3. Slip roads
    for (let i = 0; i < slips.length && out.length < limit; i++) {
      const s = slips[i];
      const hay = (s[3] + " " + s[4]).toUpperCase();
      if (tokens.every((t) => hay.includes(t))) {
        out.push({
          kind: "Slip",
          title: s[3],
          lat: s[5],
          lon: s[6],
          zoom: 16,
          snap: () => ({
            lat: s[5],
            lon: s[6],
            road: s[1],
            junction: s[2],
            postRef: s[4],
            locationLabel: s[3],
            snapKind: "slip",
          }),
        });
      }
    }

    return out;
  }

  let jpointLayer = null;
  function drawJunctionPoints() {
    if (!map) return;
    if (!jpointLayer) jpointLayer = L.layerGroup().addTo(map);
    jpointLayer.clearLayers();
    const z = map.getZoom();
    if (z < 14) return;
    const bounds = map.getBounds();
    for (let i = 0; i < jpoints.length; i++) {
      const p = jpoints[i];
      if (!bounds.contains([p[6], p[7]])) continue;
      const centre = p[3] === "roundabout" || p[3] === "junction";
      const m = L.circleMarker([p[6], p[7]], {
        radius: z >= 16 ? 6 : 5,
        color: centre ? "#7c3aed" : "#0369a1",
        weight: 1.5,
        fillColor: "#ffffff",
        fillOpacity: 0.45,
        opacity: 0.6,
        interactive: true,
        bubblingMouseEvents: false,
        className: "jpoint-dot",
      }).addTo(jpointLayer);
      m.bindPopup("<b>" + escapeHtml(p[5]) + "</b>" + (p[9] ? "<br>" + escapeHtml(p[9]) : "") + "<br><span class='muted'>Junction plot point (OpenStreetMap)</span>");
      m.on("click", (ev) => {
        L.DomEvent.stopPropagation(ev);
        if (relocatingId) { finishRelocate(junctionPointSnap(p)); return; }
        if (pendingPlace) { placePendingSnap(junctionPointSnap(p)); return; }
        m.openPopup();
      });
    }
  }

  // Render map overlays (slips at zoom >= 12, marker posts at zoom >= 14)
  function updateOverlays() {
    if (!map) return;
    const z = map.getZoom();
    const bounds = map.getBounds();
    const showSlips = document.getElementById("toggle-slips").checked;
    const showPosts = document.getElementById("toggle-posts").checked;

    slipOverlayLayer.clearLayers();
    if (showSlips && z >= 12) {
      for (let i = 0; i < slips.length; i++) {
        const s = slips[i];
        if (!bounds.contains([s[5], s[6]])) continue;
        L.polyline(s[7], {
          color: "#0ea5e9",
          weight: z >= 14 ? 4 : 2.5,
          opacity: 0.72,
          dashArray: "5 4",
          interactive: false,
        }).addTo(slipOverlayLayer);
      }
    }

    drawJunctionPoints();

    postOverlayLayer.clearLayers();
    if (showPosts && z >= 14) {
      let count = 0;
      for (let i = 0; i < posts.length; i++) {
        const p = posts[i];
        if (!bounds.contains([p[3], p[4]])) continue;
        const pm = L.circleMarker([p[3], p[4]], {
          radius: z >= 16 ? 5 : 4,
          color: "#0f172a",
          weight: 1,
          fillColor: "#facc15",
          fillOpacity: 0.9,
          interactive: true,
          bubblingMouseEvents: false,
          className: "post-dot",
        }).addTo(postOverlayLayer);
        bindPostInfo(pm, i);
        if (++count > 450) break;
      }
    }
  }


  // ---------- Marker post info: hover tooltip (mouse) / tap popup (touch), plus what3words link ----------
  const LT_WORDS = { B: "Between junctions", W: "Within junction", S: "Slip / link road", T: "Tunnel" };
  const POST_REF_RE = /^P\d+\/\d[A-Z]$/;

  function w3wUrl(lat, lon) {
    // No-key link: what3words resolves map?lat=&lng= to the 3 word address for that point.
    return "https://what3words.com/" + Number(lat).toFixed(5) + "," + Number(lon).toFixed(5);
  }

  // WGS84 lat/lon -> OSGB36 National Grid reference (e.g. "TQ 31268 53122").
  function osGridRef(lat, lon) {
    const rad = Math.PI / 180;
    // WGS84 -> cartesian
    const a1 = 6378137.0, b1 = 6356752.3142;
    const e1 = 1 - (b1 * b1) / (a1 * a1);
    let phi = lat * rad, lam = lon * rad;
    let sf = Math.sin(phi), cf = Math.cos(phi);
    let nu = a1 / Math.sqrt(1 - e1 * sf * sf);
    let x = nu * cf * Math.cos(lam), y = nu * cf * Math.sin(lam), z = (1 - e1) * nu * sf;
    // Helmert WGS84 -> OSGB36
    const tx = -446.448, ty = 125.157, tz = -542.06, s = 20.4894e-6;
    const rx = (-0.1502 / 3600) * rad, ry = (-0.247 / 3600) * rad, rz = (-0.8421 / 3600) * rad;
    const x2 = tx + (1 + s) * x - rz * y + ry * z;
    const y2 = ty + rz * x + (1 + s) * y - rx * z;
    const z2 = tz - ry * x + rx * y + (1 + s) * z;
    // cartesian -> OSGB36 lat/lon
    const a = 6377563.396, b = 6356256.909;
    const e2 = 1 - (b * b) / (a * a);
    const p = Math.sqrt(x2 * x2 + y2 * y2);
    phi = Math.atan2(z2, p * (1 - e2));
    let prev = 1e9;
    for (let i = 0; i < 12 && Math.abs(phi - prev) > 1e-12; i++) {
      prev = phi;
      sf = Math.sin(phi);
      nu = a / Math.sqrt(1 - e2 * sf * sf);
      phi = Math.atan2(z2 + e2 * nu * sf, p);
    }
    lam = Math.atan2(y2, x2);
    // lat/lon -> easting/northing (Transverse Mercator)
    const F0 = 0.9996012717, lat0 = 49 * rad, lon0 = -2 * rad, N0 = -100000, E0 = 400000;
    const n = (a - b) / (a + b), n2 = n * n, n3 = n * n * n;
    sf = Math.sin(phi); cf = Math.cos(phi); const tf = Math.tan(phi);
    nu = a * F0 / Math.sqrt(1 - e2 * sf * sf);
    const rho = a * F0 * (1 - e2) / Math.pow(1 - e2 * sf * sf, 1.5);
    const eta2 = nu / rho - 1;
    const M =
      b * F0 *
      ((1 + n + 1.25 * n2 + 1.25 * n3) * (phi - lat0) -
        (3 * n + 3 * n2 + 2.625 * n3) * Math.sin(phi - lat0) * Math.cos(phi + lat0) +
        (1.875 * n2 + 1.875 * n3) * Math.sin(2 * (phi - lat0)) * Math.cos(2 * (phi + lat0)) -
        (35 / 24) * n3 * Math.sin(3 * (phi - lat0)) * Math.cos(3 * (phi + lat0)));
    const t2 = tf * tf, t4 = t2 * t2;
    const I = M + N0;
    const II = (nu / 2) * sf * cf;
    const III = (nu / 24) * sf * cf * cf * cf * (5 - t2 + 9 * eta2);
    const IIIA = (nu / 720) * sf * Math.pow(cf, 5) * (61 - 58 * t2 + t4);
    const IV = nu * cf;
    const V = (nu / 6) * cf * cf * cf * (nu / rho - t2);
    const VI = (nu / 120) * Math.pow(cf, 5) * (5 - 18 * t2 + t4 + 14 * eta2 - 58 * t2 * eta2);
    const dl = lam - lon0;
    const N = I + II * dl * dl + III * Math.pow(dl, 4) + IIIA * Math.pow(dl, 6);
    const E = E0 + IV * dl + V * Math.pow(dl, 3) + VI * Math.pow(dl, 5);
    if (E < 0 || N < 0 || E >= 700000 || N >= 1300000) return null;
    const e100 = Math.floor(E / 100000), n100 = Math.floor(N / 100000);
    const l1 = (19 - n100) - ((19 - n100) % 5) + Math.floor((e100 + 10) / 5);
    const l2 = (((19 - n100) * 5) % 25) + (e100 % 5);
    let L1 = String.fromCharCode(l1 + "A".charCodeAt(0)); if (l1 >= 8) L1 = String.fromCharCode(l1 + 1 + "A".charCodeAt(0));
    let L2 = String.fromCharCode(l2 + "A".charCodeAt(0)); if (l2 >= 8) L2 = String.fromCharCode(l2 + 1 + "A".charCodeAt(0));
    const es = String(Math.round(E) % 100000).padStart(5, "0");
    const ns = String(Math.round(N) % 100000).padStart(5, "0");
    return L1 + L2 + " " + es + " " + ns;
  }

  function carriagewayText(road, ref, tn) {
    if (!POST_REF_RE.test(ref)) return "Slip / link road marker";
    const suf = ref.slice(-1);
    let txt = "Carriageway " + suf;
    if (road === "M25") {
      if (suf === "A") txt += " (clockwise)";
      if (suf === "B") txt += " (anticlockwise)";
    }
    const side = (tn || "").match(/\b([A-Z])SIDE\b/);
    if (side && side[1] !== suf) txt += " · " + side[1] + " side";
    return txt;
  }

  function junctionText(tn) {
    const t = (tn || "").trim();
    if (!t) return "";
    const m = t.match(/^J(\d+[A-Z]?)\/(\d+[A-Z]?)$/);
    if (m) return "Between J" + m[1] + " and J" + m[2];
    const s = t.match(/^J(\d+[A-Z]?)\s+([A-Z])SIDE$/);
    if (s) return "J" + s[1] + " (" + s[2] + " side)";
    return t;
  }

  function w3wLinkHtml(lat, lon) {
    return '<a class="w3w-link" href="' + w3wUrl(lat, lon) + '" target="_blank" rel="noopener noreferrer">what3words ↗</a>';
  }

  function postInfoHtml(idx) {
    const p = posts[idx];
    const road = roads[p[0]], ref = p[1], tn = tns[p[2]], lat = p[3], lon = p[4], lt = p[5];
    const slip = lt === "S" || !POST_REF_RE.test(ref);
    const grid = osGridRef(lat, lon);
    const rows = [
      ["Road", road],
      ["Carriageway", carriagewayText(road, ref, tn)],
      ["Location", junctionText(tn)],
      ["Type", LT_WORDS[lt] || lt],
      ["Lat / long", lat.toFixed(5) + ", " + lon.toFixed(5)],
    ];
    if (grid) rows.push(["OS grid", grid]);
    return '<div class="post-info">' +
      '<div class="post-info-title">' + escapeHtml(road + " " + ref) + (slip ? ' <span class="post-info-slip">(slip)</span>' : "") + "</div>" +
      rows.map((r) => '<div class="post-info-row"><span>' + escapeHtml(r[0]) + '</span><span>' + escapeHtml(r[1]) + "</span></div>").join("") +
      '<div class="post-info-links">' + w3wLinkHtml(lat, lon) + "</div></div>";
  }

  const isTouchLike = () => window.matchMedia && window.matchMedia("(hover: none), (pointer: coarse)").matches;

  function bindPostInfo(marker, idx) {
    const html = postInfoHtml(idx);
    marker.bindTooltip(html, { className: "post-tooltip", direction: "top", offset: [0, -4], opacity: 1 });
    marker.bindPopup(html, { className: "post-popup", offset: [0, -2], closeButton: true, autoPan: true });
    marker.off("click", marker._openPopup, marker); // we open the popup ourselves so placement taps don't open it
    marker.on("mouseover", () => {
      if (isTouchLike() || pendingPlace || relocatingId) return;
      marker.closePopup();
      marker.openTooltip();
    });
    marker.on("mouseout", () => marker.closeTooltip());
    // invisible larger hit area so posts are easy to tap on a phone
    const hit = L.circleMarker(marker.getLatLng(), { radius: 11, stroke: false, fill: true, fillOpacity: 0, interactive: true, bubblingMouseEvents: false, className: "post-hit" });
    hit.on("mouseover", () => marker.fire("mouseover"));
    hit.on("mouseout", () => marker.fire("mouseout"));
    hit.on("click", (ev) => marker.fire("click", ev));
    hit.addTo(postOverlayLayer);
    marker.on("click", (ev) => {
      L.DomEvent.stopPropagation(ev);
      marker.closeTooltip();
      if (relocatingId) {
        finishRelocate(snapLocation(posts[idx][3], posts[idx][4]));
        return;
      }
      if (pendingPlace) {
        // In placement mode a tap on a post places the counter there (snapped), as a map tap would.
        placePendingAt(posts[idx][3], posts[idx][4]);
        return;
      }
      marker.openPopup();
    });
  }

  async function placePendingSnap(snapped) {
    if (!pendingPlace) return;
    const unit = {
      id: uid("u"),
      callSign: pendingPlace.callSign,
      type: pendingPlace.type,
      ...snapped,
      isDemo: false,
      updatedBy: getDeskName(),
      updatedAt: Date.now(),
    };
    exitPlaceMode();
    const ok = await tryStore("adding " + unit.callSign, () => store.add(unit));
    if (!ok) return;
    selectUnit(unit.id);
    showToast("Placed " + unit.callSign + " at " + snapped.locationLabel);
  }

  async function placePendingAt(lat, lng) {
    if (!pendingPlace) return;
    const snapped = snapLocation(lat, lng);
    const unit = {
      id: uid("u"),
      callSign: pendingPlace.callSign,
      type: pendingPlace.type,
      ...snapped,
      isDemo: false,
      updatedBy: getDeskName(),
      updatedAt: Date.now(),
    };
    exitPlaceMode();
    const ok = await tryStore("adding " + unit.callSign, () => store.add(unit));
    if (!ok) return;
    selectUnit(unit.id);
    showToast("Placed " + unit.callSign + " at " + snapped.locationLabel);
  }

  // Render counter markers on the map
  function makeCounterIcon(unit, isSelected) {
    const t = TYPE_BY_ID[unit.type] || UNIT_TYPES[0];
    const html = `<div class="unit-counter${isSelected ? " selected" : ""}">
      ${vehicleSvg(unit.type)}
      <div class="unit-label" style="border-color:${t.accent}">${escapeHtml(unit.callSign)}</div>
    </div>`;
    return L.divIcon({
      className: "unit-marker-wrap",
      html,
      iconSize: [0, 0],
      iconAnchor: [0, 0],
    });
  }


  // ---------- Fan-out of overlapping counters (display only; stored positions never change) ----------
  let leaderLayer = null;
  let draggingId = null;
  const expandedClusters = new Set();
  const FAN_COLLAPSE_ABOVE = 6;

  function counterBox(u) {
    // Approximate on-screen box of a counter (vehicle + call-sign label), relative to its anchor point.
    const labelW = Math.ceil((u.callSign || "").length * 7.6) + 20;
    const w = Math.max(48, labelW) + 6;
    const h = 48;
    return { w, h, top: -0.62 * h, bottom: 0.38 * h };
  }

  function boxesOverlap(a, b, pa, pb) {
    const gap = 3;
    const ax1 = pa.x - a.w / 2 - gap, ax2 = pa.x + a.w / 2 + gap;
    const bx1 = pb.x - b.w / 2 - gap, bx2 = pb.x + b.w / 2 + gap;
    const ay1 = pa.y + a.top - gap, ay2 = pa.y + a.bottom + gap;
    const by1 = pb.y + b.top - gap, by2 = pb.y + b.bottom + gap;
    return ax1 < bx2 && bx1 < ax2 && ay1 < by2 && by1 < ay2;
  }

  function clusterUnits(items) {
    // items: [{u, pt, box}] ; union-find on overlapping boxes (transitive: chains group together)
    const parent = items.map((_, i) => i);
    const find = (i) => (parent[i] === i ? i : (parent[i] = find(parent[i])));
    for (let i = 0; i < items.length; i++) {
      for (let j = i + 1; j < items.length; j++) {
        if (boxesOverlap(items[i].box, items[j].box, items[i].pt, items[j].pt)) {
          parent[find(i)] = find(j);
        }
      }
    }
    const groups = new Map();
    items.forEach((it, i) => {
      const r = find(i);
      if (!groups.has(r)) groups.set(r, []);
      groups.get(r).push(it);
    });
    return Array.from(groups.values());
  }

  function fanPositions(group, centre) {
    // Returns display points (layer pixels) for each member, arranged so boxes don't overlap.
    const n = group.length;
    const maxW = Math.max(...group.map((g) => g.box.w));
    const maxH = Math.max(...group.map((g) => g.box.h));
    if (n === 2) {
      const dx = maxW / 2 + 5;
      return [L.point(centre.x - dx, centre.y), L.point(centre.x + dx, centre.y)];
    }
    // Ring(s): radius large enough that neighbours on the ring are at least maxW+8 apart,
    // and at least enough to clear the anchor dot.
    const out = [];
    let placed = 0;
    let ring = 0;
    while (placed < n) {
      const remaining = n - placed;
      const cap = ring === 0 ? Math.min(remaining, 8) : Math.min(remaining, 8 + ring * 4);
      const count = cap;
      const spacing = maxW + 8;
      let radius = count > 1 ? spacing / (2 * Math.sin(Math.PI / count)) : 0;
      radius = Math.max(radius, maxH * 0.9 + 14) + ring * (maxH + 10);
      const start = -Math.PI / 2 + (ring % 2 ? Math.PI / count : 0);
      for (let k = 0; k < count; k++) {
        const ang = start + (2 * Math.PI * k) / count;
        out.push(L.point(centre.x + radius * Math.cos(ang), centre.y + radius * Math.sin(ang) * 0.92));
      }
      placed += count;
      ring++;
    }
    return out;
  }

  function isCollapsed(group) {
    if (group.length <= FAN_COLLAPSE_ABOVE) return false;
    const key = group.map((g) => g.u.id).sort().join("|");
    return !expandedClusters.has(key);
  }

  function groupCentre(group) {
    const cx = group.reduce((s, g) => s + g.pt.x, 0) / group.length;
    const cy = group.reduce((s, g) => s + g.pt.y, 0) / group.length;
    return L.point(cx, cy);
  }

  // Display placements for a group: [{box, pt}] in layer pixels (badge box if collapsed).
  function groupPlacements(group) {
    if (group.length === 1) return [{ box: group[0].box, pt: group[0].pt }];
    const centre = groupCentre(group);
    if (isCollapsed(group)) return [{ box: { w: 120, h: 42, top: -21, bottom: 21 }, pt: centre }];
    const disp = fanPositions(group, centre);
    const out = group.map((g, i) => ({ box: g.box, pt: disp[i] }));
    if (group.length > FAN_COLLAPSE_ABOVE) {
      const topY = Math.min(...disp.map((p) => p.y)) - 44;
      out.push({ box: { w: 120, h: 36, top: -18, bottom: 18 }, pt: L.point(centre.x, topY) });
    }
    return out;
  }

  function layoutCounters() {
    if (!map || draggingId) return;
    if (!leaderLayer) leaderLayer = L.layerGroup().addTo(map);
    leaderLayer.clearLayers();
    for (const b of badgeMarkers) map.removeLayer(b);
    badgeMarkers = [];

    const items = units
      .filter((u) => markersById.has(u.id))
      .map((u) => ({ u, pt: map.latLngToLayerPoint([u.lat, u.lon]), box: counterBox(u) }));
    let groups = clusterUnits(items);

    // Fanned counters can land on neighbouring counters: merge any groups whose display
    // placements overlap and lay out again, until nothing overlaps.
    for (let iter = 0; iter < 25 && groups.length > 1; iter++) {
      const placements = groups.map(groupPlacements);
      const parent = groups.map((_, i) => i);
      const find = (i) => (parent[i] === i ? i : (parent[i] = find(parent[i])));
      let merged = false;
      for (let i = 0; i < groups.length; i++) {
        for (let j = i + 1; j < groups.length; j++) {
          if (find(i) === find(j)) continue;
          let hit = false;
          for (const a of placements[i]) {
            for (const b of placements[j]) {
              if (boxesOverlap(a.box, b.box, a.pt, b.pt)) { hit = true; break; }
            }
            if (hit) break;
          }
          if (hit) { parent[find(i)] = find(j); merged = true; }
        }
      }
      if (!merged) break;
      const byRoot = new Map();
      groups.forEach((g, i) => {
        const r = find(i);
        if (!byRoot.has(r)) byRoot.set(r, []);
        byRoot.get(r).push(...g);
      });
      groups = Array.from(byRoot.values());
    }

    for (const group of groups) {
      if (group.length === 1) {
        const m = markersById.get(group[0].u.id);
        if (!map.hasLayer(m)) m.addTo(map);
        m.setLatLng([group[0].u.lat, group[0].u.lon]);
        continue;
      }
      // stable order: by call sign, then id
      group.sort((x, y) => String(x.u.callSign).localeCompare(String(y.u.callSign)) || String(x.u.id).localeCompare(String(y.u.id)));
      const centre = groupCentre(group);
      const key = group.map((g) => g.u.id).sort().join("|");
      const centreLL = map.layerPointToLatLng(centre);

      // anchor dots at each true position
      const seen = new Set();
      for (const g of group) {
        const k = g.u.lat.toFixed(5) + "," + g.u.lon.toFixed(5);
        if (seen.has(k)) continue;
        seen.add(k);
        L.circleMarker([g.u.lat, g.u.lon], { radius: 4, color: "#0f172a", weight: 1.5, fillColor: "#facc15", fillOpacity: 1, interactive: false }).addTo(leaderLayer);
      }

      if (isCollapsed(group)) {
        for (const g of group) {
          const m = markersById.get(g.u.id);
          if (map.hasLayer(m)) map.removeLayer(m);
        }
        const badge = L.marker(centreLL, {
          icon: L.divIcon({
            className: "unit-marker-wrap",
            html: '<div class="cluster-badge" role="button" aria-label="' + group.length + ' counters here, tap to expand"><span class="cluster-badge-car"></span>' + group.length + ' counters</div>',
            iconSize: [0, 0],
            iconAnchor: [0, 0],
          }),
          keyboard: true,
          zIndexOffset: 300,
        }).addTo(map);
        badge.on("click", (ev) => {
          L.DomEvent.stopPropagation(ev);
          expandedClusters.add(key);
          layoutCounters();
        });
        badgeMarkers.push(badge);
        continue;
      }

      const disp = fanPositions(group, centre);
      group.forEach((g, i) => {
        const m = markersById.get(g.u.id);
        if (!map.hasLayer(m)) m.addTo(map);
        const dll = map.layerPointToLatLng(disp[i]);
        m.setLatLng(dll);
        L.polyline([[g.u.lat, g.u.lon], dll], { color: "#0f172a", weight: 1.5, opacity: 0.75, interactive: false, className: "leader-line" }).addTo(leaderLayer);
      });

      if (group.length > FAN_COLLAPSE_ABOVE) {
        const topY = Math.min(...disp.map((p) => p.y)) - 44;
        const chip = L.marker(map.layerPointToLatLng(L.point(centre.x, topY)), {
          icon: L.divIcon({ className: "unit-marker-wrap", html: '<div class="cluster-badge cluster-collapse">' + group.length + ' counters ✕</div>', iconSize: [0, 0], iconAnchor: [0, 0] }),
          keyboard: true,
          zIndexOffset: 300,
        }).addTo(map);
        chip.on("click", (ev) => {
          L.DomEvent.stopPropagation(ev);
          expandedClusters.delete(key);
          layoutCounters();
        });
        badgeMarkers.push(chip);
      }
    }
  }

  function setBadgeOnMarker(marker, n) { /* reserved */ }
  let badgeMarkers = [];

  function renderMarkers() {
    const currentIds = new Set(units.map((u) => u.id));
    for (const [id, marker] of markersById.entries()) {
      if (!currentIds.has(id)) {
        map.removeLayer(marker);
        markersById.delete(id);
      }
    }

    for (const u of units) {
      const isSel = u.id === selectedUnitId;
      let marker = markersById.get(u.id);
      if (!marker) {
        marker = L.marker([u.lat, u.lon], {
          draggable: true,
          icon: makeCounterIcon(u, isSel),
          zIndexOffset: isSel ? 500 : 100,
        }).addTo(map);

        marker.on("click", (ev) => {
          L.DomEvent.stopPropagation(ev);
          selectUnit(u.id);
        });

        marker.on("dragstart", () => {
          draggingId = u.id;
          if (leaderLayer) leaderLayer.clearLayers();
        });

        marker.on("dragend", async () => {
          draggingId = null;
          const ll = marker.getLatLng();
          const snapped = snapLocation(ll.lat, ll.lng);
          marker.setLatLng([snapped.lat, snapped.lon]);
          const ok = await tryStore("moving " + u.callSign, () => store.update(u.id, {
            ...snapped,
            updatedBy: getDeskName(),
            updatedAt: Date.now(),
          }));
          if (ok) showToast(u.callSign + " snapped to " + snapped.locationLabel);
          layoutCounters();
        });

        markersById.set(u.id, marker);
      } else {
        marker.setLatLng([u.lat, u.lon]);
        marker.setIcon(makeCounterIcon(u, isSel));
        marker.setZIndexOffset(isSel ? 500 : 100);
      }
    }

    layoutCounters();

    document.getElementById("unit-count").textContent = String(units.length);
    document.getElementById("list-count").textContent = String(units.length);

    if (selectedUnitId) {
      const sel = units.find((u) => u.id === selectedUnitId);
      if (sel) renderDetailSheet(sel);
      else closeDetailSheet();
    }
    if (!document.getElementById("list-overlay").classList.contains("hidden")) {
      renderUnitsList();
    }
  }

  function selectUnit(id) {
    selectedUnitId = id;
    renderMarkers();
    const u = units.find((x) => x.id === id);
    if (u) renderDetailSheet(u);
  }

  // ---------- Relocate: move an existing counter by tapping its new position ----------
  let relocatingId = null;
  function startRelocate(id) {
    const u = units.find((x) => x.id === id);
    if (!u) return;
    exitPlaceMode();
    relocatingId = id;
    closeDetailSheet();
    document.getElementById("place-banner-text").textContent =
      "Tap new position, or Cancel";
    document.getElementById("place-banner").classList.remove("hidden");
  }
  function cancelRelocate() {
    if (!relocatingId) return;
    relocatingId = null;
    document.getElementById("place-banner").classList.add("hidden");
  }
  async function finishRelocate(snapped) {
    const id = relocatingId;
    if (!id) return;
    const u = units.find((x) => x.id === id);
    relocatingId = null;
    document.getElementById("place-banner").classList.add("hidden");
    if (!u) return;
    // Same update path and fields as dragging a counter.
    const ok = await tryStore("moving " + u.callSign, () => store.update(u.id, {
      ...snapped,
      updatedBy: getDeskName(),
      updatedAt: Date.now(),
    }));
    if (ok) showToast(u.callSign + " moved to " + snapped.locationLabel);
    selectUnit(u.id);
    layoutCounters();
  }

  function renderDetailSheet(u) {
    const t = TYPE_BY_ID[u.type] || UNIT_TYPES[0];
    document.getElementById("detail-icon").innerHTML = vehicleSvg(u.type);
    document.getElementById("detail-callsign").textContent = u.callSign;
    document.getElementById("detail-demo-badge").classList.toggle("hidden", !u.isDemo);
    document.getElementById("detail-type").textContent = t.label;
    document.getElementById("detail-location").textContent = u.locationLabel || "Unknown location";
    document.getElementById("detail-post").textContent =
      (u.road ? u.road + " " : "") + (u.postRef || "—") + (u.snapKind === "slip" ? " (slip)" : "");
    const cwRow = document.getElementById("detail-carriageway-row");
    const cw = isSlipOrLinkMarker(u) ? nearestCarriagewayPost(u.lat, u.lon, u.road) : null;
    if (cw) {
      document.getElementById("detail-carriageway").textContent = cw.road + " " + cw.ref;
      cwRow.classList.remove("hidden");
    } else {
      cwRow.classList.add("hidden");
    }
    const w3wA = document.getElementById("detail-w3w");
    if (w3wA) w3wA.href = w3wUrl(u.lat, u.lon);
    document.getElementById("detail-moved").textContent =
      "Moved by " + (u.updatedBy || "Desk") + " at " + formatLondonTime(u.updatedAt);
    document.getElementById("unit-sheet").classList.remove("hidden");
  }

  function closeDetailSheet() {
    selectedUnitId = null;
    document.getElementById("unit-sheet").classList.add("hidden");
    renderMarkers();
  }

  // Units list drawer (Call sign + location ONLY)
  function renderUnitsList() {
    const container = document.getElementById("units-list");
    if (!units.length) {
      container.innerHTML = '<p class="muted" style="text-align:center;padding:24px 0;">No counters on the map.</p>';
      return;
    }
    container.innerHTML = units
      .map((u) => {
        const t = TYPE_BY_ID[u.type] || UNIT_TYPES[0];
        return `<button class="unit-row" data-id="${escapeHtml(u.id)}">
          <div class="unit-row-left">
            <span class="type-thumb type-thumb-list">${vehicleSvg(t.id)}</span>
            <div style="min-width:0">
              <div class="unit-row-cs">${escapeHtml(u.callSign)}${u.isDemo ? ' <span class="demo-chip">DEMO</span>' : ""}</div>
              <div class="unit-row-loc">${escapeHtml(u.locationLabel || u.postRef || "")}</div>
            </div>
          </div>
          <span class="muted">›</span>
        </button>`;
      })
      .join("");

    container.querySelectorAll(".unit-row").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.id;
        const u = units.find((x) => x.id === id);
        document.getElementById("list-overlay").classList.add("hidden");
        if (u) {
          map.setView([u.lat, u.lon], Math.max(map.getZoom(), 15), { animate: true });
          selectUnit(u.id);
        }
      });
    });
  }

  // Add / Edit Counter Modal
  function renderTypePicker() {
    const el = document.getElementById("type-picker");
    el.innerHTML = UNIT_TYPES.map(
      (t) => `<button type="button" class="type-btn${t.id === selectedTypeId ? " active" : ""}" data-type="${t.id}">
        <span class="type-thumb">${vehicleSvg(t.id)}</span>
        <span>${escapeHtml(t.label)}</span>
      </button>`
    ).join("");
    el.querySelectorAll(".type-btn").forEach((b) => {
      b.addEventListener("click", () => {
        selectedTypeId = b.dataset.type;
        renderTypePicker();
      });
    });
  }

  function renderCallSignPicker(filterText) {
    const el = document.getElementById("cs-picker");
    const q = (filterText || "").trim().toUpperCase();
    const onMapSet = new Set(
      units.filter((u) => u.id !== editingUnitId).map((u) => u.callSign.trim().toUpperCase())
    );

    const groups = new Map();
    for (const c of callSigns) {
      if (q && !c.callSign.toUpperCase().includes(q) && !(c.group || "").toUpperCase().includes(q)) continue;
      const g = c.group || "General";
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(c);
    }

    if (groups.size === 0) {
      el.innerHTML = q
        ? '<div class="muted small" style="padding:12px;">No preset match — free-text call sign <strong>' +
          escapeHtml(filterText.trim()) +
          "</strong> will be used.</div>"
        : '<div class="muted small" style="padding:12px;">No preset call signs yet. Add them in Call signs manager, or type any call sign above.</div>';
      return;
    }

    let html = "";
    const curVal = document.getElementById("add-cs-input").value.trim().toUpperCase();
    for (const [grp, items] of groups.entries()) {
      html += `<div class="cs-group-head">${escapeHtml(grp)}</div>`;
      for (const item of items) {
        const key = item.callSign.toUpperCase();
        const onMap = onMapSet.has(key);
        const isSel = curVal === key;
        html += `<button type="button" class="cs-option${isSel ? " selected" : ""}" data-cs="${escapeHtml(item.callSign)}" data-type="${escapeHtml(item.type || "patrol")}" ${onMap ? "disabled" : ""}>
          <span>${escapeHtml(item.callSign)}</span>
          ${onMap ? '<span class="cs-onmap-tag">On map</span>' : ""}
        </button>`;
      }
    }
    el.innerHTML = html;

    el.querySelectorAll(".cs-option:not(:disabled)").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("add-cs-input").value = btn.dataset.cs;
        selectedTypeId = btn.dataset.type || "patrol";
        renderTypePicker();
        renderCallSignPicker(document.getElementById("add-cs-input").value);
      });
    });
  }

  function openAddModal(editUnit) {
    editingUnitId = editUnit ? editUnit.id : null;
    chosenDirectLoc = null;
    document.getElementById("add-title").textContent = editUnit ? "Edit counter" : "Add counter";
    document.getElementById("add-cs-input").value = editUnit ? editUnit.callSign : "";
    selectedTypeId = editUnit ? editUnit.type : "patrol";
    document.getElementById("add-loc-input").value = "";
    document.getElementById("add-loc-results").classList.add("hidden");
    document.getElementById("add-error").classList.add("hidden");

    document.getElementById("add-location-section").classList.toggle("hidden", Boolean(editUnit));
    document.getElementById("btn-place-tap").classList.toggle("hidden", Boolean(editUnit));
    document.getElementById("btn-place-loc").classList.add("hidden");
    document.getElementById("btn-save-edit").classList.toggle("hidden", !editUnit);

    renderTypePicker();
    renderCallSignPicker(editUnit ? editUnit.callSign : "");
    document.getElementById("add-overlay").classList.remove("hidden");
    setTimeout(() => document.getElementById("add-cs-input").focus(), 60);
  }

  function enterPlaceMode(callSign, type) {
    pendingPlace = { callSign, type };
    cancelRelocate();
    document.getElementById("place-banner-text").textContent =
      "Tap map to place " + callSign + " (snaps to nearest post, slip or junction point)";
    document.getElementById("place-banner").classList.remove("hidden");
    document.getElementById("add-overlay").classList.add("hidden");
    closeDetailSheet();
  }

  function exitPlaceMode() {
    pendingPlace = null;
    document.getElementById("place-banner").classList.add("hidden");
  }

  function newCsType() {
    const sel = document.getElementById("cs-new-type");
    return sel && TYPE_BY_ID[sel.value] ? sel.value : "patrol";
  }

  // Accept a type id ("tm") or label ("Contractor", "Ambulance", "Fire") from bulk paste
  function parseTypeName(raw) {
    if (!raw) return null;
    const k = raw.trim().toLowerCase();
    const hit = UNIT_TYPES.find((t) => t.id === k || t.label.toLowerCase() === k || t.label.toLowerCase().split("/")[0] === k);
    return hit ? hit.id : null;
  }

  // Call Signs Manager
  function renderCallSignManager() {
    const filter = (document.getElementById("cs-filter").value || "").trim().toUpperCase();
    const el = document.getElementById("cs-manage-list");
    const filtered = callSigns.filter(
      (c) => !filter || c.callSign.toUpperCase().includes(filter) || (c.group || "").toUpperCase().includes(filter)
    );
    if (!filtered.length) {
      el.innerHTML = '<p class="muted small" style="text-align:center;padding:16px;">No call signs match.</p>';
      return;
    }
    el.innerHTML = filtered
      .map(
        (c) => `<div class="cs-manage-row">
          <div class="cs-manage-meta">
            <div class="cs-manage-sign">${escapeHtml(c.callSign)}</div>
            <div class="cs-manage-group">${escapeHtml(c.group || "General")} · ${escapeHtml((TYPE_BY_ID[c.type] || UNIT_TYPES[0]).label)}</div>
          </div>
          <select class="cs-type-select" data-id="${escapeHtml(c.id)}" aria-label="Vehicle type for ${escapeHtml(c.callSign)}">
            ${UNIT_TYPES.map((t) => `<option value="${t.id}"${t.id === (TYPE_BY_ID[c.type] ? c.type : "patrol") ? " selected" : ""}>${escapeHtml(t.label)}</option>`).join("")}
          </select>
          <div class="cs-manage-btns">
            <button type="button" class="btn btn-sm btn-surface cs-edit-btn" data-id="${escapeHtml(c.id)}">Edit</button>
            <button type="button" class="btn btn-sm btn-danger cs-del-btn" data-id="${escapeHtml(c.id)}">✕</button>
          </div>
        </div>`
      )
      .join("");

    el.querySelectorAll(".cs-del-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        await tryStore("removing call sign", () => store.removeCallSign(b.dataset.id));
      });
    });

    el.querySelectorAll(".cs-type-select").forEach((sel) => {
      sel.addEventListener("change", async () => {
        const item = callSigns.find((x) => x.id === sel.dataset.id);
        const ok = await tryStore("changing vehicle type", () => store.updateCallSign(sel.dataset.id, { type: sel.value }));
        if (ok && item) showToast(item.callSign + " set to " + (TYPE_BY_ID[sel.value] || UNIT_TYPES[0]).label);
      });
    });

    el.querySelectorAll(".cs-edit-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        const item = callSigns.find((x) => x.id === b.dataset.id);
        if (!item) return;
        const nextSign = prompt("Call sign:", item.callSign);
        if (nextSign === null || !nextSign.trim()) return;
        const nextGroup = prompt("Group / outstation:", item.group || "General");
        if (nextGroup === null) return;
        await tryStore("editing call sign", () => store.updateCallSign(item.id, {
          callSign: nextSign.trim(),
          group: nextGroup.trim() || "General",
        }));
      });
    });
  }

  // Auto-clear expired units
  async function runAutoClear() {
    const hours = getAutoClearHours();
    if (!hours || hours <= 0) return;
    const cutoff = Date.now() - hours * 3600 * 1000;
    const expired = units.filter((u) => (u.updatedAt || 0) < cutoff);
    if (!expired.length) return;
    for (const u of expired) {
      try { await store.remove(u.id); }
      catch (err) { console.warn("auto-clear failed", err); return; }
    }
    showToast(`Auto-cleared ${expired.length} counter${expired.length > 1 ? "s" : ""} older than ${hours}h`);
  }

  // Export & Import JSON
  function exportJson() {
    const payload = {
      exportedAt: new Date().toISOString(),
      units,
      callSigns,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "se-plotting-table-" + new Date().toISOString().slice(0, 10) + ".json";
    a.click();
    URL.revokeObjectURL(a.href);
    showToast("Exported " + units.length + " counters");
  }

  async function importJsonFile(file) {
    try {
      const text = await file.text();
      const data = JSON.parse(text);
      const importedUnits = Array.isArray(data) ? data : Array.isArray(data.units) ? data.units : null;
      if (!importedUnits) throw new Error("Invalid JSON format");
      await store.clear();
      for (const u of importedUnits) {
        if (!u.callSign || typeof u.lat !== "number" || typeof u.lon !== "number") continue;
        await store.add({
          id: u.id || uid("u"),
          callSign: String(u.callSign).slice(0, 20),
          type: TYPE_BY_ID[u.type] ? u.type : "patrol",
          lat: u.lat,
          lon: u.lon,
          road: u.road || "",
          junction: u.junction || "",
          postRef: u.postRef || "",
          locationLabel: u.locationLabel || "",
          snapKind: u.snapKind || "post",
          isDemo: Boolean(u.isDemo),
          updatedBy: u.updatedBy || getDeskName(),
          updatedAt: u.updatedAt || Date.now(),
        });
      }
      if (Array.isArray(data.callSigns) && data.callSigns.length) {
        await store.bulkImportCallSigns(
          data.callSigns.map((c) => ({
            id: c.id || uid("cs"),
            callSign: String(c.callSign || "").trim(),
            group: String(c.group || "General").trim(),
            type: TYPE_BY_ID[c.type] ? c.type : "patrol",
          }))
        );
      }
      showToast("Imported " + importedUnits.length + " counters");
    } catch (e) {
      showToast("Import failed: " + errMsg(e), true);
    }
  }

  // Bind all UI events

  // Show/hide password on the login screen
  function setPasswordVisible(show) {
    const input = document.getElementById("login-password");
    const btn = document.getElementById("login-password-toggle");
    if (!input || !btn) return;
    input.type = show ? "text" : "password";
    btn.setAttribute("aria-pressed", show ? "true" : "false");
    btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
    btn.querySelector(".eye-open").classList.toggle("hidden", show);
    btn.querySelector(".eye-off").classList.toggle("hidden", !show);
  }

  // "Signs to check" link in Tools & settings: created only while a desk session is signed in,
  // removed on sign-out, so it is never in the page when signed out (Andrew, 27 Dec 2026).
  function setSignsToCheckLink(signedIn) {
    const existing = document.getElementById("link-signs-to-check");
    if (!signedIn) {
      if (existing) existing.remove();
      return;
    }
    if (existing) return;
    const link = document.createElement("a");
    link.id = "link-signs-to-check";
    link.className = "btn btn-surface btn-block";
    link.href = "../tm-check/";
    link.textContent = "Signs to check";
    const clearBtn = document.getElementById("btn-clear-all");
    if (clearBtn && clearBtn.parentNode) clearBtn.parentNode.insertBefore(link, clearBtn);
  }

  function bindEvents() {

    const pwToggle = document.getElementById("login-password-toggle");
    if (pwToggle) {
      pwToggle.addEventListener("click", (e) => {
        e.preventDefault();
        const input = document.getElementById("login-password");
        setPasswordVisible(input.type === "password");
        input.focus({ preventScroll: true });
      });
    }

    // Generic close buttons
    document.querySelectorAll(".close-overlay").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById(btn.dataset.close).classList.add("hidden");
      });
    });
    document.querySelectorAll(".overlay").forEach((ov) => {
      ov.addEventListener("click", (e) => {
        if (e.target === ov && ov.id !== "login-overlay") ov.classList.add("hidden");
      });
    });

    // Top search bar
    const searchInput = document.getElementById("search-input");
    const searchClear = document.getElementById("search-clear");
    const searchResults = document.getElementById("search-results");

    searchInput.addEventListener("input", () => {
      const q = searchInput.value;
      searchClear.classList.toggle("hidden", !q);
      const matches = searchLocations(q, 10);
      if (!matches.length) {
        searchResults.classList.add("hidden");
        return;
      }
      searchResults.innerHTML = matches
        .map(
          (m, idx) => `<button type="button" class="search-item" data-idx="${idx}">
            <span>${escapeHtml(m.title)}</span>
            <span class="search-tag">${escapeHtml(m.kind)}</span>
          </button>`
        )
        .join("");
      searchResults.classList.remove("hidden");
      searchResults.querySelectorAll(".search-item").forEach((btn) => {
        btn.addEventListener("click", () => {
          const m = matches[Number(btn.dataset.idx)];
          searchInput.value = m.title;
          searchResults.classList.add("hidden");
          map.setView([m.lat, m.lon], m.zoom, { animate: true });
          searchHighlightLayer.clearLayers();
          L.circleMarker([m.lat, m.lon], {
            radius: 14,
            color: "#facc15",
            weight: 3,
            fillColor: "#facc15",
            fillOpacity: 0.2,
          }).addTo(searchHighlightLayer);
          setTimeout(() => searchHighlightLayer.clearLayers(), 4500);
        });
      });
    });

    searchClear.addEventListener("click", () => {
      searchInput.value = "";
      searchClear.classList.add("hidden");
      searchResults.classList.add("hidden");
    });

    document.addEventListener("click", (e) => {
      if (!e.target.closest(".search-wrap")) searchResults.classList.add("hidden");
    });

    // Bottom action buttons
    document.getElementById("btn-add").addEventListener("click", () => openAddModal(null));
    document.getElementById("btn-list").addEventListener("click", () => {
      renderUnitsList();
      document.getElementById("list-overlay").classList.remove("hidden");
    });
    const csNewType = document.getElementById("cs-new-type");
    if (csNewType) csNewType.innerHTML = UNIT_TYPES.map((t) => `<option value="${t.id}">${escapeHtml(t.label)}</option>`).join("");
    document.getElementById("btn-callsigns").addEventListener("click", () => {
      renderCallSignManager();
      document.getElementById("cs-overlay").classList.remove("hidden");
    });
    document.getElementById("btn-tools").addEventListener("click", () => {
      document.getElementById("setting-desk").value = getDeskName();
      document.getElementById("setting-autoclear").value = String(getAutoClearHours());
      document.getElementById("tools-overlay").classList.remove("hidden");
    });

    // Placement mode cancel
    document.getElementById("place-cancel").addEventListener("click", () => { exitPlaceMode(); cancelRelocate(); });
    document.getElementById("detail-relocate").addEventListener("click", () => {
      if (selectedUnitId) startRelocate(selectedUnitId);
    });

    // Detail sheet actions
    document.getElementById("detail-close").addEventListener("click", closeDetailSheet);
    document.getElementById("detail-edit").addEventListener("click", () => {
      const u = units.find((x) => x.id === selectedUnitId);
      if (u) openAddModal(u);
    });
    document.getElementById("detail-remove").addEventListener("click", async () => {
      if (!selectedUnitId) return;
      const u = units.find((x) => x.id === selectedUnitId);
      const ok = await tryStore("removing " + (u ? u.callSign : "counter"), () => store.remove(selectedUnitId));
      if (!ok) return;
      closeDetailSheet();
      if (u) showToast("Removed " + u.callSign);
    });

    // Add modal inputs
    const addCsInput = document.getElementById("add-cs-input");
    addCsInput.addEventListener("input", () => {
      renderCallSignPicker(addCsInput.value);
      document.getElementById("add-error").classList.add("hidden");
    });

    const addLocInput = document.getElementById("add-loc-input");
    const addLocResults = document.getElementById("add-loc-results");
    addLocInput.addEventListener("input", () => {
      chosenDirectLoc = null;
      document.getElementById("btn-place-loc").classList.add("hidden");
      const matches = searchLocations(addLocInput.value, 6);
      if (!matches.length) {
        addLocResults.classList.add("hidden");
        return;
      }
      addLocResults.innerHTML = matches
        .map(
          (m, idx) => `<button type="button" class="search-item" data-idx="${idx}">
            <span>${escapeHtml(m.title)}</span>
            <span class="search-tag">${escapeHtml(m.kind)}</span>
          </button>`
        )
        .join("");
      addLocResults.classList.remove("hidden");
      addLocResults.querySelectorAll(".search-item").forEach((btn) => {
        btn.addEventListener("click", () => {
          const m = matches[Number(btn.dataset.idx)];
          chosenDirectLoc = m.snap();
          addLocInput.value = m.title;
          addLocResults.classList.add("hidden");
          document.getElementById("btn-place-loc").classList.remove("hidden");
        });
      });
    });

    function validateCallSign() {
      const cs = addCsInput.value.trim();
      const err = document.getElementById("add-error");
      if (!cs) {
        err.textContent = "Enter or pick a call sign.";
        err.classList.remove("hidden");
        return null;
      }
      err.classList.add("hidden");
      return cs;
    }

    document.getElementById("btn-place-tap").addEventListener("click", () => {
      const cs = validateCallSign();
      if (!cs) return;
      enterPlaceMode(cs, selectedTypeId);
    });

    document.getElementById("btn-place-loc").addEventListener("click", async () => {
      const cs = validateCallSign();
      if (!cs || !chosenDirectLoc) return;
      const unit = {
        id: uid("u"),
        callSign: cs,
        type: selectedTypeId,
        ...chosenDirectLoc,
        isDemo: false,
        updatedBy: getDeskName(),
        updatedAt: Date.now(),
      };
      const ok = await tryStore("adding " + cs, () => store.add(unit));
      if (!ok) return;
      document.getElementById("add-overlay").classList.add("hidden");
      map.setView([unit.lat, unit.lon], Math.max(map.getZoom(), 15), { animate: true });
      selectUnit(unit.id);
      showToast("Placed " + cs + " at " + unit.locationLabel);
    });

    document.getElementById("btn-save-edit").addEventListener("click", async () => {
      const cs = validateCallSign();
      if (!cs || !editingUnitId) return;
      const ok = await tryStore("editing " + cs, () => store.update(editingUnitId, {
        callSign: cs,
        type: selectedTypeId,
        updatedBy: getDeskName(),
        updatedAt: Date.now(),
      }));
      if (!ok) return;
      document.getElementById("add-overlay").classList.add("hidden");
      showToast("Updated " + cs);
    });

    // Call signs manager tabs & actions
    document.getElementById("tab-cs-list").addEventListener("click", () => {
      document.getElementById("tab-cs-list").classList.add("active");
      document.getElementById("tab-cs-bulk").classList.remove("active");
      document.getElementById("panel-cs-list").classList.remove("hidden");
      document.getElementById("panel-cs-bulk").classList.add("hidden");
    });
    document.getElementById("tab-cs-bulk").addEventListener("click", () => {
      document.getElementById("tab-cs-bulk").classList.add("active");
      document.getElementById("tab-cs-list").classList.remove("active");
      document.getElementById("panel-cs-bulk").classList.remove("hidden");
      document.getElementById("panel-cs-list").classList.add("hidden");
    });

    document.getElementById("cs-filter").addEventListener("input", renderCallSignManager);
    document.getElementById("cs-add-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const sign = document.getElementById("cs-new-sign").value.trim();
      const group = document.getElementById("cs-new-group").value.trim() || "General";
      if (!sign) return;
      const ok = await tryStore("adding call sign " + sign, () => store.addCallSign({ id: uid("cs"), callSign: sign, group, type: newCsType() }));
      if (!ok) return;
      document.getElementById("cs-new-sign").value = "";
      showToast("Added call sign " + sign);
    });

    document.getElementById("btn-cs-bulk-import").addEventListener("click", async () => {
      const raw = document.getElementById("cs-bulk-text").value;
      const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
      const items = [];
      for (const line of lines) {
        const parts = line.split(/[,\t]/).map((p) => p.trim());
        const callSign = parts[0];
        if (!callSign) continue;
        const group = parts[1] || "General";
        items.push({ id: uid("cs"), callSign, group, type: parseTypeName(parts[2]) || "patrol" });
      }
      if (!items.length) return;
      const ok = await tryStore("importing call signs", () => store.bulkImportCallSigns(items));
      if (!ok) return;
      document.getElementById("cs-bulk-text").value = "";
      document.getElementById("tab-cs-list").click();
      showToast("Imported " + items.length + " call signs");
    });

    // Tools & Settings
    document.getElementById("setting-desk").addEventListener("change", (e) => {
      setDeskName(e.target.value);
      updateModeBadge();
    });
    document.getElementById("setting-autoclear").addEventListener("change", (e) => {
      setAutoClearHours(Number(e.target.value));
      runAutoClear();
    });
    document.getElementById("toggle-slips").addEventListener("change", updateOverlays);
    document.getElementById("toggle-posts").addEventListener("change", updateOverlays);
    document.getElementById("btn-export").addEventListener("click", exportJson);
    document.getElementById("input-import").addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) {
        importJsonFile(e.target.files[0]);
        e.target.value = "";
      }
    });

    // Clear all with confirm step
    document.getElementById("btn-clear-all").addEventListener("click", () => {
      document.getElementById("tools-overlay").classList.add("hidden");
      document.getElementById("confirm-overlay").classList.remove("hidden");
    });
    document.getElementById("confirm-cancel").addEventListener("click", () => {
      document.getElementById("confirm-overlay").classList.add("hidden");
    });
    document.getElementById("confirm-ok").addEventListener("click", async () => {
      const ok = await tryStore("clearing counters", () => store.clear());
      document.getElementById("confirm-overlay").classList.add("hidden");
      if (!ok) return;
      closeDetailSheet();
      showToast("All counters cleared");
    });

    // Sign out (Supabase mode)
    document.getElementById("btn-signout").addEventListener("click", async () => {
      if (store && store.signOut) {
        await store.signOut();
        setSignsToCheckLink(false);
        document.getElementById("login-overlay").classList.remove("hidden");
      }
    });
  }

  function updateModeBadge() {
    const pill = document.getElementById("mode-banner");
    const foot = document.getElementById("footer-privacy");
    if (store && store.mode === "supabase") {
      pill.textContent = "LIVE · " + getDeskName();
      pill.className = "mode-pill mode-live";
      foot.textContent = "Unofficial personal prototype using public data. Shared authenticated desks.";
      document.getElementById("btn-signout").classList.remove("hidden");
    } else {
      pill.textContent = "DEMO – not shared";
      pill.className = "mode-pill mode-demo";
      foot.textContent = "Unofficial personal prototype using public data. Plots are stored only on this device.";
      document.getElementById("btn-signout").classList.add("hidden");
    }
  }

  async function startDataSync() {
    updateModeBadge();
    try {
      units = await store.load();
      callSigns = await store.loadCallSigns();
      showLoadBanner(null);
    } catch (err) {
      console.warn("initial load failed", err);
      units = [];
      callSigns = [];
      showLoadBanner((store.mode === "supabase" ? "Couldn't load the shared table: " : "Couldn't load saved counters: ") + errMsg(err));
    }
    renderMarkers();
    renderCallSignManager();

    store.subscribe((nextUnits) => {
      units = nextUnits;
      renderMarkers();
    });
    store.subscribeCallSigns((nextCS) => {
      callSigns = nextCS;
      renderCallSignManager();
      if (!document.getElementById("add-overlay").classList.contains("hidden")) {
        renderCallSignPicker(document.getElementById("add-cs-input").value);
      }
    });

    await runAutoClear();
    setInterval(runAutoClear, 60 * 1000);
  }

  async function init() {
    // 1. Initialize Leaflet map centred on M25 J6–J8 / M23
    map = L.map("map", {
      center: [51.235, -0.125],
      zoom: 11,
      minZoom: 8,
      maxZoom: 18,
      zoomControl: true,
    });

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);

    slipOverlayLayer = L.layerGroup().addTo(map);
    postOverlayLayer = L.layerGroup().addTo(map);
    searchHighlightLayer = L.layerGroup().addTo(map);

    map.on("moveend zoomend", updateOverlays);
    map.on("moveend zoomend viewreset", () => layoutCounters());
    map.on("click", async (ev) => {
      if (relocatingId) {
        await finishRelocate(snapLocation(ev.latlng.lat, ev.latlng.lng));
      } else if (pendingPlace) {
        await placePendingAt(ev.latlng.lat, ev.latlng.lng);
      } else {
        closeDetailSheet();
      }
    });

    bindEvents();

    // 2. Load SE marker posts and slip roads
    try {
      const [pResp, sResp, jResp] = await Promise.all([
        fetch("data/posts.json"),
        fetch("data/slips.json"),
        fetch("data/junction_points.json").catch(() => null),
      ]);
      const pData = await pResp.json();
      const sData = await sResp.json();
      roads = pData.roads || [];
      tns = pData.tns || [];
      posts = pData.p || [];
      junctions = pData.j || [];
      slips = sData.s || [];
      try {
        const jData = jResp && jResp.ok ? await jResp.json() : null;
        jpoints = (jData && jData.p) || [];
      } catch (e) { jpoints = []; }
      buildSpatialGrids();
      buildJunctionGrid();
      updateOverlays();
    } catch (e) {
      console.error("Failed to load road datasets:", e);
      showToast("Could not load marker posts / slips data");
    }

    // 3. Initialize storage adapter (localStorage+BroadcastChannel or Supabase)
    store = window.createUnitStore(makeSeedUnits(), SEED_CALL_SIGNS);

    if (store.mode === "supabase") {
      try {
        await store.init();
        if (store.onAuthStateChange) {
          store.onAuthStateChange((s) => setSignsToCheckLink(!!s && store.mode === "supabase"));
        }
        const session = await store.getSession();
        setSignsToCheckLink(!!session);
        const loginOverlay = document.getElementById("login-overlay");
        const loginForm = document.getElementById("login-form");
        const loginErr = document.getElementById("login-error");
        document.getElementById("login-desk").value = localStorage.getItem("nh_se_desk_name") || "";

        loginForm.addEventListener("submit", async (e) => {
          e.preventDefault();
          loginErr.classList.add("hidden");
          setPasswordVisible(false); // reset to hidden on every sign-in attempt
          const desk = document.getElementById("login-desk").value.trim();
          const email = document.getElementById("login-email").value.trim();
          const password = document.getElementById("login-password").value;
          try {
            await store.signIn(email, password, desk);
            setDeskName(desk);
            setSignsToCheckLink(true);
            loginOverlay.classList.add("hidden");
            try { await startDataSync(); } catch (e) { showLoadBanner("Couldn't load the shared table: " + errMsg(e)); }
          } catch (err) {
            loginErr.textContent = err.message || "Sign-in failed";
            loginErr.classList.remove("hidden");
          }
        });

        if (session) {
          try { await startDataSync(); } catch (e) { showLoadBanner("Couldn't load the shared table: " + errMsg(e)); }
        } else {
          loginOverlay.classList.remove("hidden");
        }
      } catch (err) {
        console.error("Supabase init failed:", err);
        showToast("Auth init failed — check config.js");
      }
    } else {
      await startDataSync();
    }

    // 4. Register service worker for offline use once loaded
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    }
  }

  window.addEventListener("DOMContentLoaded", init);
})();
