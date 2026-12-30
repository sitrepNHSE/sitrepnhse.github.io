"""Closed-stretch geometry for the legacy 2021 diversion routes, which contain only the diversion itself.

Routes along directed OpenStreetMap main carriageways bundled in diversions_closed_osm.json.gz
((c) OpenStreetMap contributors, ODbL). No network access is needed.
"""
import collections, gzip, heapq, json, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "diversions_closed_osm.json.gz")
GAZ = os.path.join(ROOT, "markerposts", "data", "gazetteer.json")
KX = 111320 * math.cos(math.radians(51.3))
KY = 110540


def P(c):
    return (c[0] * KX, c[1] * KY)


def dist(a, b):
    return math.dist(P(a), P(b))


def length(cs):
    return sum(dist(a, b) for a, b in zip(cs, cs[1:]))


def ring_direction(a, b):
    """Clockwise around London (M25) or anticlockwise."""
    cx, cy = P([-0.1276, 51.5072])
    x, y = P(a)
    u, v = P(b)
    cross = (x - cx) * (v - y) - (y - cy) * (u - x)
    return "Clockwise" if cross < 0 else "Anti-clockwise"


class Graph:
    def __init__(self, ways):
        from shapely.geometry import LineString
        from shapely.strtree import STRtree
        self.xy = {}
        self.adj = collections.defaultdict(list)
        self.edges = []
        for direction, penalty, coords in ways:
            keys = [tuple(c) for c in coords]
            for k in keys:
                self.xy[k] = list(k)
            for a, b in zip(keys, keys[1:]):
                if a == b:
                    continue
                pairs = [(b, a)] if direction == -1 else [(a, b)]
                if direction == 0:
                    pairs.append((b, a))
                for u, v in pairs:
                    d = dist(u, v) * penalty
                    self.adj[u].append((v, d))
                    self.edges.append((u, v, penalty))
        self.lines = [LineString([P(u), P(v)]) for u, v, _ in self.edges]
        self.tree = STRtree(self.lines)

    def snap(self, c, radius, m25_dir=None, main_only=True):
        from shapely.geometry import Point
        pt = Point(P(c))
        out = []
        for i in self.tree.query(pt.buffer(radius)):
            i = int(i)
            u, v, penalty = self.edges[i]
            if main_only and penalty != 1:
                continue
            if m25_dir and ring_direction(u, v) != m25_dir:
                continue
            d = self.lines[i].distance(pt)
            if d <= radius:
                out.append((d, i))
        out.sort()
        if not out:
            return []
        # Include the parallel carriageways, but don't extend far along unrelated stretches.
        return [(d, i) for d, i in out if d <= out[0][0] + 150]

    def route(self, a, b, ar=800, br=800, m25_dir=None):
        from shapely.geometry import Point
        A = self.snap(a, ar, m25_dir)
        B = self.snap(b, br, m25_dir)
        if not A:
            A = self.snap(a, ar, m25_dir, main_only=False)
        if not B:
            B = self.snap(b, br, m25_dir, main_only=False)
        if not A or not B:
            return None
        extra = collections.defaultdict(list)
        virtual = {}
        splits = collections.defaultdict(list)
        for tag, c, candidates in (("S", a, A), ("E", b, B)):
            for d, i in candidates:
                k = (tag, i)
                line = self.lines[i]
                t = line.project(Point(P(c)))
                q = line.interpolate(t)
                virtual[k] = [q.x / KX, q.y / KY]
                splits[i].append((t, k))
                if tag == "S":
                    extra["S"].append((k, d * 3))
                else:
                    extra[k].append(("E", d * 3))
        for i, pts in splits.items():
            u, v, penalty = self.edges[i]
            chain = [(0, u)] + sorted(pts, key=lambda x: x[0]) + [(self.lines[i].length, v)]
            for (t1, n1), (t2, n2) in zip(chain, chain[1:]):
                extra[n1].append((n2, (t2 - t1) * penalty))

        costs = {"S": 0.0}
        prev = {}
        counter = 0
        queue = [(0.0, 0, "S")]
        while queue:
            cost, _, u = heapq.heappop(queue)
            if cost != costs[u]:
                continue
            if u == "E":
                path = [u]
                while path[-1] != "S":
                    path.append(prev[path[-1]])
                path.reverse()
                result = []
                for k in path[1:-1]:
                    c = virtual[k] if k in virtual else self.xy[k]
                    if not result or c != result[-1]:
                        result.append(c)
                return result, cost
            for neighbours in (self.adj.get(u, ()), extra.get(u, ())):
                for v, w in neighbours:
                    nc = cost + w
                    if nc < costs.get(v, float("inf")):
                        costs[v] = nc
                        prev[v] = u
                        counter += 1
                        heapq.heappush(queue, (nc, counter, v))
        return None


class ClosedStretches:
    def __init__(self):
        with gzip.open(DATA, "rt", encoding="utf-8") as f:
            self.roads = json.load(f)["roads"]
        with open(os.path.join(ROOT, "implied_junctions.json"), encoding="utf-8") as f:
            implied = json.load(f)["j"]
        self.junctions = {}
        for k, v in implied.items():
            road, j = k.split("|", 1)
            self.junctions[(road, j.upper())] = [v[1], v[0]]
        with open(GAZ, encoding="utf-8") as f:
            gaz = json.load(f)["g"]
        for name, kind, road, lat, lon, *_ in gaz:
            m = re.fullmatch(r"(.+?)\s+(J\d+[A-Z]?)", name.upper())
            if kind == "junction" and m and m.group(1) == road:
                # implied_junctions stores M25 J1b well south of the actual J1b interchange.
                if (road, m.group(2)) not in self.junctions or road == "A282":
                    self.junctions[(road, m.group(2))] = [lon, lat]
        # M25 diversion descriptions call the A282 junctions south of Dartford M25 J1a and J1b.
        for j in ("J1A", "J1B"):
            if ("A282", j) in self.junctions:
                self.junctions[("M25", j)] = self.junctions[("A282", j)]
        self.graphs = {}

    def graph(self, road):
        if road not in self.graphs:
            ways = list(self.roads.get(road, []))
            if road == "M25":
                ways += self.roads.get("A282", [])
            self.graphs[road] = Graph(ways) if ways else None
        return self.graphs[road]

    def get(self, e):
        road = e["road"]
        g = self.graph(road)
        ends = e.get("ends")
        if not g or not ends:
            return []
        a = self.junctions.get((road, (e.get("from") or "").upper()))
        b = self.junctions.get((road, (e.get("to") or "").upper()))
        ar = br = 1000

        if road == "M25":
            if not a or not b:
                a, b = ends
            direction = {"Clockwise": "Clockwise", "Anti-clockwise": "Anti-clockwise",
                         "Anticlockwise": "Anti-clockwise"}.get(e.get("dir"))
            opposite = {"Clockwise": "Anti-clockwise", "Anti-clockwise": "Clockwise"}
            attempts = []
            if direction:
                attempts.append((a, b, direction))
                # One legacy record (J8 to J6) is labelled clockwise, but both its junction order
                # and its diversion geometry run anticlockwise. Follow the actual diversion.
                attempts.append((a, b, opposite[direction]))
            else:
                attempts += [(a, b, "Clockwise"), (a, b, "Anti-clockwise")]
            for start, end, dr in attempts:
                result = g.route(start, end, ar, br, m25_dir=dr)
                if result and self.plausible(result[0], start, end):
                    return [result[0]]
            return []

        if a and b:
            # Some legacy descriptions list junctions in road order rather than travel order.
            if dist(ends[0], b) + dist(ends[1], a) < dist(ends[0], a) + dist(ends[1], b):
                a, b = b, a
        else:
            a, b = ends
            ar = br = 500
            # Cross-road junction labels, e.g. "M20 Jct 3 to M26 Jct 2a".
            m = re.fullmatch(
                r"([MA]\d+)\s+J(?:C|CT|UNCTION)?\s*(\d+[A-Z]?)\s+TO\s+([MA]\d+)\s+J(?:C|CT|UNCTION)?\s*(\d+[A-Z]?)",
                (e.get("desc") or "").upper())
            if m:
                x = self.junctions.get((m.group(1), "J" + m.group(2)))
                y = self.junctions.get((m.group(3), "J" + m.group(4)))
                if x and y:
                    a, b = x, y
                    ar = br = 1000

        result = g.route(a, b, ar, br)
        if result and self.plausible(result[0], a, b):
            return [result[0]]
        # If the numbered junction points are not connected, the diversion ends are still on the road.
        if (a, b) != (ends[0], ends[1]):
            result = g.route(ends[0], ends[1], 500, 500)
            if result and self.plausible(result[0], ends[0], ends[1]):
                return [result[0]]
        return []

    @staticmethod
    def plausible(path, a, b):
        n = length(path)
        d = dist(a, b)
        return len(path) >= 2 and n > 20 and n <= max(d * 1.8, d + 1500)


def fill_legacy_closed(entries, simplify):
    missing = [e for e in entries if e.get("src") == "he2021" and not e.get("closed")]
    if not missing:
        return 0
    builder = ClosedStretches()
    count = 0
    for e in missing:
        path = [[c for c in line] for line in builder.get(e)]
        cleaned = [simplify(line) for line in path]
        cleaned = [line for line in cleaned if len(line) >= 2]
        if cleaned:
            e["closed"] = cleaned
            count += 1
        else:
            print("No closed-stretch geometry for %s %s (%s)" %
                  (e["road"], e["desc"], e.get("rid")), file=sys.stderr)
    return count
