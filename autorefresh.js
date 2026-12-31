/* SEROC Live: refresh open pages when published static data changes.
   Only reads this site's JSON files, never the National Highways API. */
(function () {
  "use strict";
  if (window.serocAutoRefresh) return;
  var path = location.pathname.replace(/index\.html$/, "");
  var isMap = path === "/map/", planned = path === "/planned/";
  var field = planned ? "fetched_at" : "updated_at";
  var primary = planned ? "/planned/data.json" : path === "/national/" ? "/national/data.json" : "/data.json";
  var STORE = "seroc-autorefresh:" + path;
  var INTERVAL = 60000, IDLE = 10000;
  var baseline = null, pending = null, checking = false, reloading = false, applying = false;
  var lastInteraction = 0, lastToggle = 0, timer = null;
  var pointers = new Map(), saved = null, restoring = false;
  var restoreStarted = false, userMoved = false, originalRestoration = null;

  function now() { return Date.now(); }
  function active() { return document.visibilityState === "visible"; }
  function clean(s) { return String(s || "").replace(/\s+/g, " ").trim(); }
  function stamp(d) {
    if (!d || typeof d !== "object") return null;
    var t = d[field] || d.updated_at || d.fetched_at || d.source_updated;
    return t == null ? null : String(t);
  }
  function visible(e) {
    if (!e || e.hidden || !e.getClientRects().length) return false;
    var s = getComputedStyle(e);
    return s.display !== "none" && s.visibility !== "hidden";
  }
  function mapState() {
    return isMap && window.serocMapRefresh ? window.serocMapRefresh.state() : null;
  }
  function current() {
    if (isMap) return mapState();
    return baseline ? [{ url: primary, time: baseline }] : null;
  }

  try {
    var raw = sessionStorage.getItem(STORE);
    sessionStorage.removeItem(STORE);
    if (raw && !isMap) {
      var parsed = JSON.parse(raw);
      var nav = performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
      if (parsed && now() - parsed.at < 60000 && (!nav || nav.type === "reload")) saved = parsed;
    }
  } catch (e) { saved = null; }
  restoring = !!saved;
  if (saved && "scrollRestoration" in history) {
    try { originalRestoration = history.scrollRestoration; history.scrollRestoration = "manual"; } catch (e) {}
  }

  function container(e) {
    var h = e.parentElement;
    while (h && (!h.id || /^info\d+$/.test(h.id))) h = h.parentElement;
    return h ? h.id : "";
  }
  function cardText(li) {
    var parts = [], top = li.firstElementChild;
    if (top) {
      // Identifying text only; leave out cameras and dynamic thumbnail content.
      var b = top.tagName === "B" ? top : top.querySelector("b");
      parts.push(clean(b ? b.textContent : top.textContent));
      var m = li.querySelector(":scope > .meta,:scope > a.tt .meta");
      if (m) parts.push(clean(m.textContent));
      var when = li.querySelector(":scope > .pwhen");
      if (when) parts.push(clean(when.textContent));
    } else parts.push(clean(li.textContent));
    return parts.join(" | ").slice(0, 600);
  }
  function cardKey(e) {
    if (e.classList.contains("grp")) {
      var b = e.querySelector(":scope > .gd > div > b");
      return container(e) + "|group|" + clean(b ? b.textContent : "");
    }
    return container(e) + "|item|" + cardText(e);
  }
  function detailKey(e) {
    if (e.classList.contains("pcoll")) return "planned:" + container(e);
    if (e.id) return "id:" + e.id;
    var sum = e.querySelector(":scope > summary");
    var label = clean(sum && sum.textContent).replace(/\(\d+\)/g, "(#)").replace(/\b\d+\b(?= more)/g, "#");
    label = label.replace(/^Show the other \d+ /, "Show the other # ");
    var li = e.closest("li");
    var parent = e.parentElement && e.parentElement.closest("details");
    return (parent ? detailKey(parent) + ">" : "") + [container(e), label, li ? cardText(li) : ""].join("::");
  }
  function sections() {
    var counts = Object.create(null), out = [];
    document.querySelectorAll("details,.pcoll").forEach(function (e) {
      var k = detailKey(e), n = counts[k] || 0;
      counts[k] = n + 1;
      out.push({ el: e, key: k + "#" + n });
    });
    return out;
  }

  function snapshot() {
    var state = { at: now(), y: window.scrollY, x: window.scrollX, sections: [], filters: {}, anchor: null, tickerPaused: false };
    sections().forEach(function (s) {
      state.sections.push({ key: s.key, open: s.el.tagName === "DETAILS" ? s.el.open : s.el.getAttribute("aria-expanded") === "true" });
    });
    ["froad", "ffull", "fq"].forEach(function (id) {
      var e = document.getElementById(id);
      if (e) state.filters[id] = e.type === "checkbox" ? e.checked : e.value;
    });
    if (state.y > 0) {
      // Prefer outer cards; individual sign locations can be nested list items.
      var cards = [].slice.call(document.querySelectorAll(".grp,ul.l > li"));
      var keys = cards.map(cardKey);
      for (var i = 0; i < cards.length; i++) {
        var r = cards[i].getBoundingClientRect();
        if (r.height && r.bottom > 0 && r.top < innerHeight && visible(cards[i]) &&
            keys.indexOf(keys[i]) === i && keys.lastIndexOf(keys[i]) === i) {
          state.anchor = { key: keys[i], top: r.top };
          break;
        }
      }
    }
    var pause = document.querySelector(".tk-btn");
    if (pause && /resume|play/i.test((pause.getAttribute("aria-label") || "") + " " + (pause.title || ""))) state.tickerPaused = true;
    return state;
  }

  function restoreScroll() {
    if (!saved || userMoved) return;
    var y = saved.y || 0;
    if (saved.anchor && y > 0) {
      var cards = document.querySelectorAll(".grp,ul.l > li");
      for (var i = 0; i < cards.length; i++) {
        if (cardKey(cards[i]) === saved.anchor.key && cards[i].getBoundingClientRect().height) {
          y = window.scrollY + cards[i].getBoundingClientRect().top - saved.anchor.top;
          break;
        }
      }
    }
    window.scrollTo({ left: saved.x || 0, top: Math.max(0, y), behavior: "instant" });
  }
  function restore() {
    if (!saved || restoreStarted) return;
    restoreStarted = true;
    var filters = saved.filters || {};
    ["froad", "ffull", "fq"].forEach(function (id) {
      var e = document.getElementById(id);
      if (!e || !Object.prototype.hasOwnProperty.call(filters, id)) return;
      var v = filters[id];
      if (e.type === "checkbox") {
        if (e.checked !== !!v) { e.checked = !!v; e.dispatchEvent(new Event("change", { bubbles: true })); }
      } else if (e.value !== v) {
        if (e.tagName === "SELECT" && !Array.prototype.some.call(e.options, function (o) { return o.value === v; })) return;
        e.value = v;
        e.dispatchEvent(new Event(e.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
      }
    });
    var wanted = Object.create(null);
    (saved.sections || []).forEach(function (s) { wanted[s.key] = s.open; });
    sections().forEach(function (s) {
      if (!(s.key in wanted)) return;
      if (s.el.tagName === "DETAILS") {
        if (s.el.open !== wanted[s.key]) s.el.open = wanted[s.key];
      } else if ((s.el.getAttribute("aria-expanded") === "true") !== wanted[s.key]) {
        s.el.click();
      }
    });
    if (saved.tickerPaused) {
      var pause = document.querySelector(".tk-btn");
      if (pause) pause.click();
    }
    restoreScroll();
    [100, 300, 700, 1200, 2000].forEach(function (ms) { setTimeout(restoreScroll, ms); });
    setTimeout(function () {
      if (originalRestoration != null) {
        try { history.scrollRestoration = originalRestoration; } catch (e) {}
      }
      restoring = false;
      saved = null;
    }, 2100);
  }

  function blocked() {
    if (!active()) return "hidden";
    if (!current() || restoring || document.readyState === "loading") return "loading";
    if (navigator.onLine === false) return "offline";
    var panels = document.querySelectorAll('[role="dialog"],[role="alertdialog"],[aria-modal="true"],dialog[open],#camstep');
    for (var i = 0; i < panels.length; i++) if (visible(panels[i])) return "dialog";
    if (document.querySelector('.infobtn[aria-expanded="true"],.infopanel:not([hidden]),.idv,li.idvopen,.divlnk[aria-expanded="true"]')) return "info";
    if (isMap) {
      var mp = document.querySelectorAll("#layers.open,#incPanel.open,.inc-modal.open,.leaflet-popup,#mps-drop:not([hidden])");
      for (var j = 0; j < mp.length; j++) if (visible(mp[j])) return "dialog";
    }
    var a = document.activeElement;
    if (a && (a.isContentEditable || a.matches("textarea,select") ||
        (a.matches("input") && !/^(button|submit|reset|checkbox|radio|hidden|image)$/i.test(a.type)))) return "input";
    if (document.fullscreenElement) return "fullscreen";
    var selection = window.getSelection && window.getSelection();
    if (selection && !selection.isCollapsed && clean(selection.toString())) return "selection";
    var pressed = false;
    pointers.forEach(function (t, id) {
      if (now() - t < 30000) pressed = true;
      else pointers.delete(id);
    });
    if (pressed) return "pointer";
    if (lastToggle && now() - lastToggle < IDLE) return "toggle";
    if (lastInteraction && now() - lastInteraction < IDLE) return "interaction";
    return "";
  }

  ["pointerdown", "pointermove", "touchstart", "touchmove", "wheel", "keydown", "input"].forEach(function (name) {
    window.addEventListener(name, function (e) {
      if (!e.isTrusted) return;
      if (name === "pointermove" && !pointers.size) return;
      lastInteraction = now();
      if (saved) userMoved = true;
    }, { capture: true, passive: true });
  });
  window.addEventListener("scroll", function () {
    // Include momentum scrolling that follows a user's touch or wheel action.
    if (!restoring && lastInteraction && now() - lastInteraction < IDLE) lastInteraction = now();
  }, { capture: true, passive: true });
  window.addEventListener("pointerdown", function (e) { if (e.isTrusted) pointers.set(e.pointerId, now()); }, true);
  ["pointerup", "pointercancel"].forEach(function (name) {
    window.addEventListener(name, function (e) {
      if (e.isTrusted) { pointers.delete(e.pointerId); lastInteraction = now(); }
    }, true);
  });
  window.addEventListener("touchend", function (e) {
    if (e.isTrusted) { pointers.clear(); lastInteraction = now(); }
  }, { capture: true, passive: true });
  window.addEventListener("blur", function () { pointers.clear(); });
  document.addEventListener("toggle", function (e) {
    if (!restoring && e.target && e.target.tagName === "DETAILS") lastToggle = now();
  }, true);
  document.addEventListener("click", function (e) {
    if (restoring) return;
    var t = e.target && e.target.closest && e.target.closest("summary,.pcoll,[aria-expanded]");
    if (t) lastToggle = now();
  }, true);

  // Warn when the data actually displayed is old, or when data cannot be reached.
  var MINUTE = 60000;
  var maxAge = planned ? 14 * 60 * MINUTE : 15 * MINUTE;
  var failureLimit = 15 * MINUTE;
  var tracked = Object.create(null), requestSeq = 0, staleBanner = null;
  var freshnessStarted = now();
  var nativeFetch = window.fetch ? window.fetch.bind(window) : null;

  function track(url) {
    if (!tracked[url]) tracked[url] = {
      time: null, lastSuccess: null, firstFailure: null, failed: false,
      appliedSeq: 0, lastAttempt: freshnessStarted
    };
    return tracked[url];
  }
  track(primary);

  function monitoredURL(input) {
    try {
      var raw = input && typeof input === "object" && "url" in input ? input.url : String(input);
      var u = new URL(raw, location.href);
      if (u.origin !== location.origin) return null;
      if (u.pathname === primary || (isMap && u.pathname === "/national/data.json")) return u.pathname;
      return null;
    } catch (e) { return null; }
  }
  function timeOf(url, d) {
    if (!d || typeof d !== "object") return null;
    if (planned) {
      var t = d.fetched_at || d.generated_at || d.updated_at || d.source_updated;
      return t == null ? null : String(t);
    }
    var v = d.updated_at || d.fetched_at || d.source_updated;
    return v == null ? null : String(v);
  }
  function parseTime(t) {
    if (t == null || t === "") return NaN;
    var s = String(t);
    // Published timestamps carry an offset; treat an unqualified one as UTC.
    if (/^\d{4}-\d{2}-\d{2}T/.test(s) && !/(Z|[+-]\d{2}:?\d{2})$/i.test(s)) s += "Z";
    return Date.parse(s);
  }
  function ukClock(ms) {
    return new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/London", hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    }).format(new Date(ms));
  }
  function displayedSources() {
    if (isMap) {
      var ms = mapState();
      if (ms) return ms;
      return [];
    }
    return baseline != null ? [{ url: primary, time: baseline }] : [];
  }
  function evaluateFreshness() {
    try {
      var n = now(), displayed = displayedSources(), stale = null, unreachable = null;
      var urls = [primary];
      displayed.forEach(function (s) { if (urls.indexOf(s.url) < 0) urls.push(s.url); });
        urls.forEach(function (url) {
        var tr = track(url);
        var shown = displayed.filter(function (s) { return s.url === url; })[0];
        var t = shown ? shown.time : tr.time;
        var ms = parseTime(t);
        var item = { url: url, ms: ms };
        if (navigator.onLine === false && !tr.failed) {
          tr.failed = true;
          tr.firstFailure = n;
        }
        if (tr.failed && tr.firstFailure != null && n - tr.firstFailure > failureLimit) {
          if (!unreachable) unreachable = item;
        }
        if (shown && isFinite(ms) && n - ms > maxAge) {
          if (!stale || ms < stale.ms) stale = item;
        }
      });
      var message = "";
      if (unreachable) {
        message = "Can't reach live data";
        if (isFinite(unreachable.ms)) message += " — last updated " + ukClock(unreachable.ms);
      } else if (stale) {
        var prefix = isMap && stale.url === "/national/data.json" ? "National map data" : "Data";
        message = prefix + " last updated at " + ukClock(stale.ms) + " — may be out of date";
      }
      showFreshness(message);
    } catch (e) {
      // A warning must never prevent automatic refresh.
    }
  }
  function showFreshness(message) {
    if (!document.body) return;
    var wasVisible = !!staleBanner && !staleBanner.hidden;
    if (!staleBanner) {
      if (!message) return;
      var style = document.createElement("style");
      style.id = "seroc-stale-style";
      style.textContent =
        "#seroc-stale-banner{box-sizing:border-box;display:block;flex:none;position:relative;" +
        "width:100%;max-width:100%;margin:0;padding:11px 14px;" +
        "background:#b91c1c;color:#fff;border-bottom:2px solid #ef4444;" +
        "font:700 15px/1.4 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;" +
        "text-align:center;overflow-wrap:anywhere;white-space:normal}" +
        "#seroc-stale-banner[hidden]{display:none}" +
        "@media(max-width:360px){#seroc-stale-banner{padding:9px 10px;font-size:14px}}";
      document.head.appendChild(style);
      staleBanner = document.createElement("div");
      staleBanner.id = "seroc-stale-banner";
      staleBanner.setAttribute("role", "status");
      staleBanner.setAttribute("aria-live", "polite");
      document.body.insertBefore(staleBanner, document.body.firstChild);
    }
    if (message && staleBanner.textContent !== message) staleBanner.textContent = message;
    staleBanner.hidden = !message;
    if (wasVisible !== !!message && isMap) {
      setTimeout(function () { try { window.dispatchEvent(new Event("resize")); } catch (e) {} }, 0);
    }
  }

  function recordResult(url, seq, d, ok) {
    var tr = track(url);
    if (seq < tr.appliedSeq) return;
    tr.appliedSeq = seq;
    if (ok) {
      tr.time = timeOf(url, d);
      tr.lastSuccess = now();
      tr.failed = false;
      tr.firstFailure = null;
    } else {
      if (!tr.failed) tr.firstFailure = now();
      tr.failed = true;
    }
    evaluateFreshness();
    setTimeout(evaluateFreshness, 0);
  }

  if (nativeFetch) {
    window.fetch = function (input, init) {
      var url = monitoredURL(input);
      if (!url) return nativeFetch(input, init);
      var seq = ++requestSeq;
      track(url).lastAttempt = now();
      return nativeFetch(input, init).then(function (response) {
        try {
          if (!response.ok) recordResult(url, seq, null, false);
          else response.clone().json().then(function (d) {
            recordResult(url, seq, d, isFinite(parseTime(timeOf(url, d))));
          }, function () { recordResult(url, seq, null, false); });
        } catch (e) {}
        return response;
      }, function (error) {
        recordResult(url, seq, null, false);
        throw error;
      });
    };
  }

  // The normal refresh skips checks while offline, before the first successful
  // load, or while a reload is deferred. Keep the freshness monitor informed.
  var probing = false;
  async function probeFreshness() {
    if (probing || reloading || !nativeFetch || document.readyState === "loading") return;
    var urls = [primary];
    displayedSources().forEach(function (s) { if (urls.indexOf(s.url) < 0) urls.push(s.url); });
    var due = urls.filter(function (url) {
      return now() - track(url).lastAttempt >= 90000;
    });
    if (navigator.onLine === false) {
      evaluateFreshness();
      return;
    }
    if (!active() || !due.length) return;
    probing = true;
    try {
      await Promise.all(due.map(function (url) {
        return getJSON(url).catch(function () { return null; });
      }));
    } finally { probing = false; evaluateFreshness(); }
  }

  setInterval(function () {
    evaluateFreshness();
    probeFreshness();
  }, 30000);
  document.addEventListener("DOMContentLoaded", evaluateFreshness);
  document.addEventListener("visibilitychange", evaluateFreshness);
  window.addEventListener("pageshow", evaluateFreshness);
  window.addEventListener("offline", evaluateFreshness);
  window.addEventListener("online", function () {
    Object.keys(tracked).forEach(function (url) { tracked[url].lastAttempt = 0; });
    setTimeout(function () { probeFreshness(); evaluateFreshness(); }, 0);
  });

  async function getJSON(p) {
    var u = new URL(p, location.origin);
    u.searchParams.set("_ar", now() + "-" + Math.random().toString(36).slice(2, 8));
    var controller = window.AbortController ? new AbortController() : null;
    var timeout = controller ? setTimeout(function () { controller.abort(); }, 15000) : null;
    try {
      var r = await fetch(u.pathname + u.search, {
        cache: "no-store", credentials: "same-origin",
        signal: controller ? controller.signal : undefined
      });
      if (!r.ok) throw new Error("HTTP " + r.status);
      var d = await r.json();
      if (stamp(d) == null) throw new Error("Missing data timestamp");
      return d;
    } finally { if (timeout) clearTimeout(timeout); }
  }

  async function check(recheck) {
    if (!active() || checking || reloading || applying || navigator.onLine === false) return;
    // While a panel is open, remember a detected change without repeatedly downloading data.
    if (!recheck && pending) { await apply(); return; }
    checking = true;
    try {
      var before = current();
      if (!before) return;
      var values = await Promise.all(before.map(function (s) { return getJSON(s.url); }));
      var after = current() || before;
      var changed = before.some(function (s, i) {
        var match = after.filter(function (a) { return a.url === s.url; })[0] || s;
        return match.time != null && stamp(values[i]) !== match.time;
      });
      pending = changed ? { at: now() } : null;
    } catch (e) {
      // Keep the current page if the network or published data is unavailable.
      pending = null;
      return;
    } finally { checking = false; }
    await apply();
  }

  async function apply() {
    if (!pending || reloading || applying || checking || blocked()) return;
    if (now() - pending.at > 15000) {
      await check(true);
      return;
    }
    if (isMap) {
      applying = true;
      pending = null;
      try { await window.serocMapRefresh.load(); }
      finally { applying = false; evaluateFreshness(); }
      return;
    }
    try { sessionStorage.setItem(STORE, JSON.stringify(snapshot())); }
    catch (e) { pending = null; return; }
    reloading = true;
    location.reload();
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (active()) check();
      schedule();
    }, INTERVAL);
  }
  document.addEventListener("visibilitychange", function () {
    if (active()) { check(); schedule(); }
    else pointers.clear();
  });
  window.addEventListener("online", function () { check(); });
  window.addEventListener("pageshow", function (e) {
    if (e.persisted) { pointers.clear(); check(); schedule(); }
  });
  setInterval(function () { if (pending) apply(); }, 1000);
  schedule();

  window.serocAutoRefresh = {
    rendered: function (d) {
      baseline = stamp(d);
      evaluateFreshness();
      if (saved) restore();
    },
    evaluateFreshness: evaluateFreshness,
    check: check,
    blocked: blocked
  };
})();
