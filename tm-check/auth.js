/* Sign-in for the team check page. Change AUTH to move to a different user list or a separate login later:
   - allowedEmails: [] means any account in the project; list addresses to limit who can see the page (screen check only).
   - url / key: point at another Supabase project (null = the incident tool's config.js values).
   - storageKey: set a name to keep this page's session separate from the incident tool's. */
(function () {
  "use strict";
  var AUTH = { url: null, key: null, storageKey: null, allowedEmails: [] };
  var store = null;
  function allowed(session) {
    if (!session || !session.user) return false;
    var list = AUTH.allowedEmails.map(function (e) { return e.toLowerCase(); });
    return !list.length || list.indexOf(String(session.user.email || "").toLowerCase()) >= 0;
  }
  window.CheckAuth = {
    // calls onChange(true|false) now and whenever the session changes
    init: async function (onChange) {
      var cfg = window.INCIDENT_MAP_CONFIG || {};
      var url = AUTH.url || cfg.supabaseUrl, key = AUTH.key || cfg.supabaseAnonKey;
      if (!url || !key || !window.SupabaseUnitStore) throw new Error("Sign-in is not configured.");
      store = new window.SupabaseUnitStore(url, key);
      await store.init();
      if (AUTH.storageKey) store.client = window.supabase.createClient(url, key, { auth: { persistSession: true, autoRefreshToken: true, storageKey: AUTH.storageKey } });
      store.onAuthStateChange(function (s) { setTimeout(function () { onChange(allowed(s)); }, 0); });
      onChange(allowed(await store.getSession()));
    },
    signIn: async function (email, password) {
      var session = await store.signIn(email, password);
      if (!allowed(session)) { await this.signOut(); throw new Error("This account cannot view this page."); }
    },
    // this device only, so other desks using the same login stay signed in
    signOut: async function () { await store.client.auth.signOut({ scope: "local" }); }
  };
})();
