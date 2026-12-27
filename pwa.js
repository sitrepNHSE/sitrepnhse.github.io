/* SEROC Live home-screen web app helper (v1).
   1. In the installed app (standalone), internal links that would open a new tab stay inside the app.
   2. Registers the light root service worker (network-first pages, offline fallback).
      Skipped on /incident-map/, which has its own service worker. */
(function () {
  "use strict";
  var standalone = navigator.standalone === true ||
    (window.matchMedia && (matchMedia("(display-mode: standalone)").matches || matchMedia("(display-mode: fullscreen)").matches));
  if (standalone) {
    document.documentElement.classList.add("seroc-standalone");
    document.addEventListener("click", function (e) {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
      if (!a || (a.target && a.target !== "_self")) {
        if (!a) return;
        var u;
        try { u = new URL(a.href, location.href); } catch (err) { return; }
        if (u.origin === location.origin && a.target === "_blank" && !a.hasAttribute("download")) {
          e.preventDefault();
          location.href = u.href;
        }
      }
    }, true);
  }
  var p = location.pathname;
  if ("serviceWorker" in navigator && !(p === "/incident-map" || p.indexOf("/incident-map/") === 0)) {
    addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }
})();
