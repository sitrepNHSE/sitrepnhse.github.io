// Shared marker post and junction search for /incident-map/ and /map/.
(function () {
  "use strict";
  window.SerocLocationSearch = {
    search: function (data, query, limit = 12) {
      const { roads, tns, posts, junctions, slips, jpoints, snapLocation, junctionPointSnap } = data;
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
          road: j[0], label: j[1], carriageway: "",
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
        road: p[0], label: p[5] + (p[9] && !p[5].includes(p[9]) ? " · " + p[9] : ""), carriageway: p[11] ? "Carriageway " + p[11] + (p[4] ? " (" + p[4] + ")" : "") : (p[4] || ""),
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
          road, label: ref, section: tn,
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
          road: s[1], label: s[3], slipRef: s[4],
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


      return searchLocations(query, limit);
    }
  };
})();
