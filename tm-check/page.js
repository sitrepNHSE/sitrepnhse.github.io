(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var th = 2, data = null, times = null, signedIn = false, timer = null;
  try { var v = +localStorage.getItem("seroc_tm_hours"); if ([1, 2, 4, 8].indexOf(v) >= 0) th = v; } catch (e) {}
  var TZ = "Europe/London";
  function when(t) {
    return new Intl.DateTimeFormat("en-GB", { timeZone: TZ, weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZoneName: "short" }).format(new Date(t));
  }
  function dur(h) {
    var m = Math.max(0, Math.floor(h * 60)), d = Math.floor(m / 1440), hr = Math.floor(m % 1440 / 60);
    return d ? d + " d " + hr + " h" : hr ? hr + " h " + (m % 60) + " min" : m + " min";
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  function render() {
    if (!signedIn || !data) return;
    var now = Date.now(), rows = window.CheckRules.evaluate(data, times, th, now);
    $("upd").textContent = "Data last updated " + when(data.updated_at);
    var notes = [], st = data.status || {};
    if (now - Date.parse(data.updated_at) > 30 * 60000) notes.push("Data is over 30 minutes old.");
    if (st.closures !== "ok") notes.push("NH closures unavailable, so the nearby check is off.");
    else if (st.tomtom !== "ok" && st.tomtom !== "off") notes.push("TomTom unavailable, so the nearby check uses NH closures only and skips queue and delay messages.");
    $("note").textContent = notes.join(" "); $("note").hidden = !notes.length;
    $("count").textContent = rows.length ? rows.length + (rows.length === 1 ? " sign" : " signs") + " to check, longest first" : "Nothing to check at this setting.";
    var list = $("list"); list.textContent = "";
    rows.forEach(function (r) {
      var li = el("li"), top = el("div", "top");
      top.appendChild(el("span", "road", r.road + (r.direction ? " " + r.direction : "")));
      top.appendChild(el("span", "age", dur(r.ageH)));
      li.appendChild(top);
      li.appendChild(el("div", "meta", [r.type, r.sid, r.mp ? "near MP " + r.mp : ""].filter(Boolean).join(" · ")));
      li.appendChild(el("div", "leg", (r.lines || []).join("\n")));
      if (r.location) li.appendChild(el("div", "meta", r.location));
      li.appendChild(el("div", "meta", "Since " + when(r.since)));
      li.appendChild(el("div", "meta", "Set by: " + (r.set_by || "not available")));
      var why = el("div", "why"); r.why.forEach(function (w) { why.appendChild(el("span", "", w)); }); li.appendChild(why);
      if (r.lat != null && r.lon != null) {
        var a = el("a", "map", "Show on map"); a.href = "../map/?at=" + r.lat + "," + r.lon; a.target = "_blank"; a.rel = "noopener";
        li.appendChild(a);
      }
      list.appendChild(li);
    });
  }

  function getJson(u) { return fetch(u + "?t=" + Date.now(), { cache: "no-store" }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }); }
  async function load() {
    if (!signedIn) return;
    try {
      var res = await Promise.all([getJson("../data.json"), getJson("times.json")]);
      if (!signedIn) return;
      data = res[0]; times = res[1]; render();
    } catch (e) { $("count").textContent = "Could not load the data. Try Refresh."; }
  }

  function show(ok) {
    $("wait").hidden = true; $("login").hidden = ok; $("app").hidden = !ok;
    if (ok && !signedIn) { signedIn = true; load(); timer = setInterval(load, 60000); }
    if (!ok) { signedIn = false; data = times = null; $("list").textContent = ""; $("count").textContent = ""; clearInterval(timer); }
  }

  [1, 2, 4, 8].forEach(function (h) {
    var b = el("button", h === th ? "on" : "", h + " h"); b.type = "button"; b.setAttribute("aria-pressed", h === th);
    b.addEventListener("click", function () {
      th = h; try { localStorage.setItem("seroc_tm_hours", h); } catch (e) {}
      Array.prototype.forEach.call($("th").children, function (x) { x.className = x === b ? "on" : ""; x.setAttribute("aria-pressed", x === b); });
      render();
    });
    $("th").appendChild(b); $("th").appendChild(document.createTextNode(" "));
  });
  $("ref").addEventListener("click", load);
  $("out").addEventListener("click", function () { window.CheckAuth.signOut().then(function () { show(false); }); });
  $("login").addEventListener("submit", async function (e) {
    e.preventDefault(); $("err").textContent = ""; $("go").disabled = true;
    try { await window.CheckAuth.signIn($("em").value.trim(), $("pw").value); $("pw").value = ""; show(true); }
    catch (x) { $("err").textContent = (x && x.message) || "Sign in failed."; }
    $("go").disabled = false;
  });
  window.CheckAuth.init(show).catch(function () { $("wait").textContent = "Sign-in is unavailable. Reload to try again."; });
})();
