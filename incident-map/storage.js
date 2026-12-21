// Unified storage module for units AND preset call signs.
// Clean interface:
//   Units: load(), subscribe(cb), add(unit), update(id, patch), remove(id), clear()
//   Call signs: loadCallSigns(), subscribeCallSigns(cb), addCallSign(cs), updateCallSign(id, patch), removeCallSign(id), bulkImportCallSigns(items)
// Backed by localStorage + BroadcastChannel in demo/local mode, or SupabaseUnitStore when configured.

(function () {
  const UNITS_KEY = "nh_se_plotting_units_v2";
  const CS_KEY = "nh_se_plotting_callsigns_v2";
  const CHANNEL_NAME = "nh_se_plotting_sync_v2";

  class LocalUnitStore {
    constructor(seedUnits, seedCallSigns) {
      this.seedUnits = seedUnits || [];
      this.seedCallSigns = seedCallSigns || [];
      this.listeners = new Set();
      this.csListeners = new Set();
      this.mode = "local";
      this.bc = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel(CHANNEL_NAME) : null;

      if (this.bc) {
        this.bc.onmessage = (ev) => {
          if (!ev.data) return;
          if (ev.data.type === "units_changed") this._emit(this._readUnits());
          if (ev.data.type === "callsigns_changed") this._emitCS(this._readCS());
        };
      }
      window.addEventListener("storage", (ev) => {
        if (ev.key === UNITS_KEY) this._emit(this._readUnits());
        if (ev.key === CS_KEY) this._emitCS(this._readCS());
      });
    }

    _readUnits() {
      try {
        const raw = localStorage.getItem(UNITS_KEY);
        if (raw === null) {
          const seeded = this.seedUnits.map((u) => ({ ...u }));
          localStorage.setItem(UNITS_KEY, JSON.stringify(seeded));
          return seeded;
        }
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed : [];
      } catch (_) {
        return [];
      }
    }

    _writeUnits(units) {
      localStorage.setItem(UNITS_KEY, JSON.stringify(units));
      if (this.bc) try { this.bc.postMessage({ type: "units_changed", ts: Date.now() }); } catch (_) {}
      this._emit(units);
    }

    _readCS() {
      try {
        const raw = localStorage.getItem(CS_KEY);
        if (raw === null) {
          const seeded = this.seedCallSigns.map((c) => ({ ...c }));
          localStorage.setItem(CS_KEY, JSON.stringify(seeded));
          return seeded;
        }
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed : [];
      } catch (_) {
        return [];
      }
    }

    _writeCS(list) {
      localStorage.setItem(CS_KEY, JSON.stringify(list));
      if (this.bc) try { this.bc.postMessage({ type: "callsigns_changed", ts: Date.now() }); } catch (_) {}
      this._emitCS(list);
    }

    _emit(units) { for (const fn of this.listeners) fn(units.slice()); }
    _emitCS(list) { for (const fn of this.csListeners) fn(list.slice()); }

    // ---- Units ----
    async load() { return this._readUnits(); }
    subscribe(listener) {
      this.listeners.add(listener);
      return () => this.listeners.delete(listener);
    }
    async add(unit) {
      const units = this._readUnits();
      units.unshift(unit);
      this._writeUnits(units);
      return unit;
    }
    async update(id, patch) {
      const units = this._readUnits();
      const idx = units.findIndex((u) => u.id === id);
      if (idx === -1) return null;
      units[idx] = { ...units[idx], ...patch, id };
      this._writeUnits(units);
      return units[idx];
    }
    async remove(id) {
      this._writeUnits(this._readUnits().filter((u) => u.id !== id));
    }
    async clear() {
      this._writeUnits([]);
    }

    // ---- Call Signs ----
    async loadCallSigns() { return this._readCS(); }
    subscribeCallSigns(listener) {
      this.csListeners.add(listener);
      return () => this.csListeners.delete(listener);
    }
    async addCallSign(cs) {
      const list = this._readCS();
      const key = cs.callSign.trim().toUpperCase();
      const idx = list.findIndex((c) => c.callSign.toUpperCase() === key);
      if (idx !== -1) {
        list[idx] = { ...list[idx], ...cs, callSign: cs.callSign.trim() };
      } else {
        list.push({ ...cs, callSign: cs.callSign.trim() });
      }
      this._writeCS(list);
    }
    async updateCallSign(id, patch) {
      const list = this._readCS();
      const idx = list.findIndex((c) => c.id === id);
      if (idx === -1) return;
      list[idx] = { ...list[idx], ...patch, id };
      this._writeCS(list);
    }
    async removeCallSign(id) {
      this._writeCS(this._readCS().filter((c) => c.id !== id));
    }
    async bulkImportCallSigns(items) {
      const list = this._readCS();
      const byKey = new Map(list.map((c) => [c.callSign.toUpperCase(), c]));
      for (const item of items) {
        const clean = item.callSign.trim();
        if (!clean) continue;
        const key = clean.toUpperCase();
        if (byKey.has(key)) {
          const ex = byKey.get(key);
          ex.group = item.group || ex.group;
          ex.type = item.type || ex.type;
        } else {
          const rec = { id: item.id, callSign: clean, group: item.group || "General", type: item.type || "patrol" };
          byKey.set(key, rec);
          list.push(rec);
        }
      }
      this._writeCS(list);
    }
  }

  function createUnitStore(seedUnits, seedCallSigns) {
    const cfg = window.INCIDENT_MAP_CONFIG || {};
    if (cfg.supabaseUrl && cfg.supabaseAnonKey && window.SupabaseUnitStore) {
      return new window.SupabaseUnitStore(cfg.supabaseUrl, cfg.supabaseAnonKey);
    }
    return new LocalUnitStore(seedUnits, seedCallSigns);
  }

  window.LocalUnitStore = LocalUnitStore;
  window.createUnitStore = createUnitStore;
})();
