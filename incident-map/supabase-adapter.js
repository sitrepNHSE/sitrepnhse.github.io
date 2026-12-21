// Supabase storage & auth adapter stub for shared multi-desk mode.
// Implements the same UnitStore interface as LocalUnitStore:
//   Units: load(), subscribe(cb), add(unit), update(id, patch), remove(id), clear()
//   Call signs: loadCallSigns(), subscribeCallSigns(cb), addCallSign(cs), updateCallSign(id, patch), removeCallSign(id), bulkImportCallSigns(items)
//   Auth: init(), getSession(), signIn(email, password, deskName), signOut(), onAuthStateChange(cb)

(function () {
  const SUPABASE_CDN = "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.120.1/dist/umd/supabase.min.js";

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      if (window.supabase && window.supabase.createClient) return resolve();
      const s = document.createElement("script");
      s.src = src;
      s.async = true;
      s.onload = () => resolve();
      s.onerror = () => reject(new Error("Failed to load Supabase JS client"));
      document.head.appendChild(s);
    });
  }

  function toUnitRow(u) {
    return {
      id: u.id,
      call_sign: u.callSign,
      unit_type: u.type || "patrol",
      lat: u.lat,
      lon: u.lon,
      road: u.road || "",
      junction: u.junction || "",
      post_ref: u.postRef || "",
      location_label: u.locationLabel || "",
      snap_kind: u.snapKind || "post",
      is_demo: Boolean(u.isDemo),
      updated_by: u.updatedBy || "Desk",
      updated_at: new Date(u.updatedAt || Date.now()).toISOString(),
    };
  }

  function fromUnitRow(r) {
    return {
      id: r.id,
      callSign: r.call_sign,
      type: r.unit_type || "patrol",
      lat: Number(r.lat),
      lon: Number(r.lon),
      road: r.road || "",
      junction: r.junction || "",
      postRef: r.post_ref || "",
      locationLabel: r.location_label || "",
      snapKind: r.snap_kind || "post",
      isDemo: Boolean(r.is_demo),
      updatedBy: r.updated_by || "Desk",
      updatedAt: r.updated_at ? Date.parse(r.updated_at) : Date.now(),
    };
  }

  function toCallSignRow(c) {
    return {
      id: c.id,
      call_sign: c.callSign,
      group_name: c.group || "General",
      unit_type: c.type || "patrol",
    };
  }

  function fromCallSignRow(r) {
    return {
      id: r.id,
      callSign: r.call_sign,
      group: r.group_name || "General",
      type: r.unit_type || "patrol",
    };
  }

  class SupabaseUnitStore {
    constructor(url, anonKey) {
      this.url = url;
      this.anonKey = anonKey;
      this.client = null;
      this.unitsChannel = null;
      this.csChannel = null;
      this.listeners = new Set();
      this.csListeners = new Set();
      this.cache = [];
      this.csCache = [];
      this.mode = "supabase";
    }

    async init() {
      await loadScript(SUPABASE_CDN);
      this.client = window.supabase.createClient(this.url, this.anonKey, {
        auth: { persistSession: true, autoRefreshToken: true },
      });
    }

    async getSession() {
      const { data, error } = await this.client.auth.getSession();
      if (error) throw error;
      return data.session;
    }

    async signIn(email, password, deskName) {
      const { data, error } = await this.client.auth.signInWithPassword({ email, password });
      if (error) throw error;
      if (deskName) {
        try { localStorage.setItem("nh_se_desk_name", deskName.trim()); } catch (_) {}
      }
      return data.session;
    }

    async signOut() {
      if (this.unitsChannel) { await this.client.removeChannel(this.unitsChannel); this.unitsChannel = null; }
      if (this.csChannel) { await this.client.removeChannel(this.csChannel); this.csChannel = null; }
      const { error } = await this.client.auth.signOut();
      if (error) throw error;
    }

    onAuthStateChange(cb) {
      const { data } = this.client.auth.onAuthStateChange((_event, session) => cb(session));
      return () => data.subscription.unsubscribe();
    }

    // ---- Units ----
    async load() {
      const { data, error } = await this.client
        .from("units")
        .select("*")
        .order("updated_at", { ascending: false });
      if (error) throw error;
      this.cache = (data || []).map(fromUnitRow);
      return this.cache.slice();
    }

    subscribe(listener) {
      this.listeners.add(listener);
      if (!this.unitsChannel && this.client) {
        this.unitsChannel = this.client
          .channel("public:units")
          .on("postgres_changes", { event: "*", schema: "public", table: "units" }, async () => {
            try { this._emit(await this.load()); } catch (e) { console.warn(e); }
          })
          .subscribe();
      }
      return () => {
        this.listeners.delete(listener);
        if (this.listeners.size === 0 && this.unitsChannel) {
          this.client.removeChannel(this.unitsChannel);
          this.unitsChannel = null;
        }
      };
    }

    _emit(units) { for (const fn of this.listeners) fn(units.slice()); }

    async add(unit) {
      const { error } = await this.client.from("units").insert(toUnitRow(unit));
      if (error) throw error;
      this._emit(await this.load());
      return unit;
    }

    async update(id, patch) {
      const cur = this.cache.find((u) => u.id === id);
      if (!cur) return null;
      const merged = { ...cur, ...patch, id };
      const { error } = await this.client.from("units").update(toUnitRow(merged)).eq("id", id);
      if (error) throw error;
      this._emit(await this.load());
      return merged;
    }

    async remove(id) {
      const { error } = await this.client.from("units").delete().eq("id", id);
      if (error) throw error;
      this._emit(await this.load());
    }

    async clear() {
      const { error } = await this.client.from("units").delete().neq("id", "");
      if (error) throw error;
      this.cache = [];
      this._emit([]);
    }

    // ---- Call Signs ----
    async loadCallSigns() {
      const { data, error } = await this.client
        .from("call_signs")
        .select("*")
        .order("group_name", { ascending: true })
        .order("call_sign", { ascending: true });
      if (error) throw error;
      this.csCache = (data || []).map(fromCallSignRow);
      return this.csCache.slice();
    }

    subscribeCallSigns(listener) {
      this.csListeners.add(listener);
      if (!this.csChannel && this.client) {
        this.csChannel = this.client
          .channel("public:call_signs")
          .on("postgres_changes", { event: "*", schema: "public", table: "call_signs" }, async () => {
            try { this._emitCS(await this.loadCallSigns()); } catch (e) { console.warn(e); }
          })
          .subscribe();
      }
      return () => {
        this.csListeners.delete(listener);
        if (this.csListeners.size === 0 && this.csChannel) {
          this.client.removeChannel(this.csChannel);
          this.csChannel = null;
        }
      };
    }

    _emitCS(list) { for (const fn of this.csListeners) fn(list.slice()); }

    async addCallSign(cs) {
      const { error } = await this.client.from("call_signs").upsert(toCallSignRow(cs), { onConflict: "call_sign" });
      if (error) throw error;
      this._emitCS(await this.loadCallSigns());
    }

    async updateCallSign(id, patch) {
      const cur = this.csCache.find((c) => c.id === id);
      if (!cur) return;
      const merged = { ...cur, ...patch, id };
      const { error } = await this.client.from("call_signs").update(toCallSignRow(merged)).eq("id", id);
      if (error) throw error;
      this._emitCS(await this.loadCallSigns());
    }

    async removeCallSign(id) {
      const { error } = await this.client.from("call_signs").delete().eq("id", id);
      if (error) throw error;
      this._emitCS(await this.loadCallSigns());
    }

    async bulkImportCallSigns(items) {
      if (!items.length) return;
      const rows = items.map(toCallSignRow);
      const { error } = await this.client.from("call_signs").upsert(rows, { onConflict: "call_sign" });
      if (error) throw error;
      this._emitCS(await this.loadCallSigns());
    }
  }

  window.SupabaseUnitStore = SupabaseUnitStore;
})();
