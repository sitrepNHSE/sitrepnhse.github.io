/* Which current sign settings to list on the team check page. Pure functions (also runnable in Node for tests). */
(function (root) {
  "use strict";
  var TZ = "Europe/London", NEAR_KM = 5, REF_KM = 30, MIN_NEAR_AGE_H = 0.5;
  var INCIDENT = /\b(ACCIDENTS?|COLLISION|INCIDENT|QUEUES?|QUEUING|OBSTRUCTION|DEBRIS|BROKEN[ -]?DOWN|BREAKDOWN|CONGESTION|DELAYS?|ANIMALS?|PEDESTRIANS?|PEOPLE|CLOSED|CLOSURES?|SPILL(AGE)?|FIRE|SMOKE|POLICE|SLOW|FOG|ICE|ICY|SNOW|FLOOD(S|ING)?|CAUTION)\b/;
  var CHECK_NEARBY = /\b(ACCIDENTS?|COLLISION|INCIDENT|OBSTRUCTION|DEBRIS|BROKEN[ -]?DOWN|BREAKDOWN|ANIMALS?|PEDESTRIANS?|PEOPLE|CLOSED|CLOSURES?|SPILL(AGE)?|FIRE)\b/;
  var CHECK_NEARBY_TT = /\b(QUEUES?|QUEUING|CONGESTION|DELAYS?)\b/;
  var CLOSURE = /\b(CLOSED|CLOSURES?)\b/;
  var ROUTINE = /\bMINS?\b|\bTHINK\b|DART CHARGE|PAY ONLINE|DON'?T |TAKE A BREAK|TIREDNESS|\bTIRED\b|CHECK (YOUR|FUEL|TYRES)|\bBELT UP\b|MOBILE PHONE|DRINK|\bDRUGS?\b|KEEP (YOUR )?DISTANCE|LITTER|HORSEBOX|PLAN AHEAD|CHECK BEFORE|SHARE THE ROAD/;
  var WORKS = /ROAD ?WORKS|\bWORKS\b|TECH REPAIRS|MAINTENANCE|WORKFORCE|NIGHT[ \/]+CLOSURES?|\d(ST|ND|RD|TH)? +(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEPT?|OCT|NOV|DEC)\b|\b(MON|TUES?|WEDS?|THUR?S?|FRI)(DAY)?\b|WEEKEND/;

  function text(lines) { return (lines || []).join(" ").toUpperCase().replace(/\s+/g, " ").trim(); }
  function km(a, b, c, d) {
    if (a == null || b == null || c == null || d == null) return Infinity;
    var r = Math.PI / 180, x = (d - b) * r * Math.cos((a + c) * r / 2), y = (c - a) * r;
    return Math.sqrt(x * x + y * y) * 6371;
  }
  function sameDir(a, b) {
    var n = function (s) { return String(s || "").toLowerCase().replace(/[^a-z]/g, ""); };
    return !n(a) || !n(b) || n(a) === n(b);
  }
  function lonParts(t) {
    var p = {};
    new Intl.DateTimeFormat("en-GB", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23" })
      .formatToParts(new Date(t)).forEach(function (x) { p[x.type] = x.value; });
    return p;
  }
  // set since before 06:00 today (London), only meaningful once it is 06:00 or later
  function sinceBeforeSix(since, now) {
    var s = lonParts(since), n = lonParts(now);
    if (+n.hour < 6) return false;
    var sd = s.year + s.month + s.day, nd = n.year + n.month + n.day;
    return sd < nd || (sd === nd && +s.hour < 6);
  }
  function key(kind, x) {
    if (kind === "v") return "v|" + x.sid + "|" + (x.lines || []).join("/");
    if (kind === "s") return "s|" + x.road + "|" + x.location + "|" + x.mph;
    return "c|" + x.sid + "|" + x.road + "|" + x.direction;
  }
  function isSignal(c) { return c.src === "NH" && !c.planned && String(c.sid || "").indexOf("signs/") === 0; }

  function plannedMatch(data, sign, t) {
    var refs = (t.match(/\b(M\d+|A\d+(\(M\))?)(?![\dA-Z])/g) || []).filter(function (r) { return r !== sign.road; });
    return (data.lanes || []).some(function (c) {
      if (!c.planned || (c.kind !== "full" && c.kind !== "slip")) return false;
      var d = km(sign.lat, sign.lon, c.lat, c.lon);
      // a legend naming another road ("A249 CLOSED") is only explained by a closure on that road
      return refs.length ? refs.indexOf(c.road) >= 0 && d <= REF_KM : c.road === sign.road && d <= NEAR_KM;
    });
  }
  function somethingNearby(data, sign, t) {
    var refs = t.match(/\b(M\d+|A\d+(\(M\))?)(?![\dA-Z])/g) || [];
    var near = function (road, lat, lon) {
      var d = km(sign.lat, sign.lon, lat, lon);
      return (road === sign.road && d <= NEAR_KM) || (road !== sign.road && refs.indexOf(road) >= 0 && d <= REF_KM);
    };
    if ((data.lanes || []).some(function (c) {
      if (c.src !== "NH" || c.sid === sign.sid) return false;
      if (CLOSURE.test(t) && c.kind === "shoulder") return false;
      return near(c.road, c.lat, c.lon) && (c.road !== sign.road || sameDir(c.direction, sign.direction));
    })) return true;
    return (data.incidents || []).some(function (i) { return (i.roads || []).some(function (r) { return near(r, i.lat, i.lon); }); });
  }

  function evaluate(data, times, thresholdH, now) {
    var items = (times && times.items) || {}, st = data.status || {}, tt = st.tomtom === "ok", nhOk = st.closures === "ok";
    var out = [], used = {};
    function since(k, fallback) {
      var e = items[k], a = e ? Date.parse(e[0]) : NaN, b = fallback ? Date.parse(fallback) : NaN;
      var v = Math.min(isNaN(a) ? Infinity : a, isNaN(b) ? Infinity : b);
      return v === Infinity ? now : v;
    }
    function add(row, incidentType, checkNear) {
      var ageH = (now - row.since) / 36e5, why = [];
      if (incidentType && ageH >= thresholdH) why.push("Set for over " + thresholdH + " h");
      if (checkNear && ageH >= MIN_NEAR_AGE_H) why.push("No matching closure" + (tt ? " or incident" : "") + " within " + NEAR_KM + " km");
      if (ageH >= 12 || (ageH >= thresholdH && sinceBeforeSix(row.since, now))) why.push(ageH >= 12 ? "Unchanged for over 12 h" : "Unchanged since before 06:00");
      if (why.length) { row.why = why; row.ageH = ageH; out.push(row); }
    }
    var signals = (data.lanes || []).filter(isSignal);
    (data.signs || []).forEach(function (s) {
      if (s.journey) return;
      var t = text(s.lines), incident = INCIDENT.test(t);
      if (ROUTINE.test(t) || WORKS.test(t)) return;
      if (CLOSURE.test(t) && plannedMatch(data, s, t)) return;
      var own = signals.filter(function (c) { return c.sid === s.sid; });
      own.forEach(function (c) { used[key("c", c)] = 1; });
      var k = key("v", s), e = items[k];
      var near = nhOk && s.lat != null && (CHECK_NEARBY.test(t) || (tt && CHECK_NEARBY_TT.test(t))) && !somethingNearby(data, s, t);
      add({ road: s.road, direction: s.direction, sid: String(s.sid || "").replace(/^signs\//, ""), location: s.location, mp: e && e[2],
            lines: s.lines, type: "Message sign", set_by: s.set_by, since: since(k, s.set_at), lat: s.lat, lon: s.lon }, incident, near);
    });
    signals.forEach(function (c) {
      var k = key("c", c);
      if (used[k]) return;
      used[k] = 1;
      var e = items[k];
      add({ road: c.road, direction: c.direction, sid: String(c.sid).replace(/^signs\//, ""), location: c.location, mp: e && e[2],
            lines: [c.full ? "Road closed (signals)" : (c.lanes && c.lanes.length ? "Closed: " + c.lanes.join(", ") : "Lane or slip closed (signals)")],
            type: "Signal", set_by: c.set_by || ((data.signs || []).find(function (s) { return s.sid === c.sid; }) || {}).set_by, since: since(k, c.start), lat: c.lat, lon: c.lon }, true, false);
    });
    (data.speed || []).forEach(function (s) {
      if (s.kind !== "signals" || !s.mandatory) return;
      var works = (data.speed || []).some(function (p) { return p.kind !== "signals" && p.road === s.road && p.location === s.location; }) ||
                  (data.lanes || []).some(function (p) { return p.planned && p.road === s.road && p.location === s.location; });
      if (works) return;
      var k = key("s", s), e = items[k];
      add({ road: s.road, direction: s.direction, sid: "", location: s.location, mp: e && e[2], lines: [s.mph + " mph mandatory"],
            type: "Speed signals", set_by: s.set_by, since: since(k, s.since), lat: null, lon: null }, true, false);
    });
    out.sort(function (a, b) { return a.since - b.since; });
    return out;
  }

  var api = { evaluate: evaluate, key: key };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.CheckRules = api;
})(this);
