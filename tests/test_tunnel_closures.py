"""30 Dec 2026: Dartford west bore closed on VMS only; tunnel closures go in lanes, ticker and banner."""
import copy, datetime as dt, json, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import closure_filter as cf
import sign_lanes, sign_tunnels as st, sign_incidents, ticker

NOW = dt.datetime(2026, 12, 30, 18, 50, tzinfo=dt.timezone.utc)


class TunnelClosures(unittest.TestCase):
    def setUp(self):
        cf.reset()
        with open(os.path.join(ROOT, "tests", "fixtures_tunnel_closures.json")) as f:
            self.f = json.load(f)
        self.signs = self.f["signs"]

    def tearDown(self):
        cf.reset()

    def tunnels(self):
        return [s for s in self.signs if "TUNNEL" in " ".join(s.get("lines") or [])]

    def build(self, existing=None, now=NOW, signs=None, full=None):
        return st.build(self.signs if signs is None else signs, self.f["lanes"] if existing is None else existing,
                        full or [], now)

    def datex(self, **kw):
        c = {"src": "NH", "kind": "lane", "full": False, "planned": False, "road": "A282",
             "direction": "northbound", "location": "A282 northbound between A296/A225 and A206",
             "lanes": [], "desc": "", "start": "2026-12-30T18:42+00:00", "end": None,
             "sid": "123456", "lat": 51.449, "lon": 0.237, "reason": "incident"}
        c.update(kw)
        return c

    def test_live_a282_signs_make_one_lane_item(self):
        self.assertEqual(len(self.tunnels()), 3)
        out = self.build()
        self.assertEqual(len(out), 1, out)
        c = out[0]
        self.assertEqual(c["location"], "A282 northbound Dartford — left (west) tunnel closed")
        self.assertEqual((c["kind"], c["full"], c["from_signs"]), ("lane", False, True))
        self.assertEqual(c["signs_count"], 3)
        self.assertEqual(c["start"], "2026-12-30T18:41:00+00:00")
        self.assertEqual(ticker.live_closures(out, self.signs, filter_now=NOW), [])

    def test_wording_variants(self):
        base = self.tunnels()[0]
        cases = [
            (["LEFT TUNNEL", "CLOSED"], "Left (west) tunnel closed"),
            (["RIGHT TUNNEL", "CLOSED"], "Right (east) tunnel closed"),
            (["WEST TUNNEL", "CLOSED"], "Left (west) tunnel closed"),
            (["EAST TUNNEL", "CLOSED"], "Right (east) tunnel closed"),
            (["TUNNEL", "CLOSED"], "Tunnel closed"),
            (["BORE", "CLOSED"], "Tunnel closed"),
        ]
        for lines, expected in cases:
            with self.subTest(lines=lines):
                out = self.build(signs=[dict(base, lines=lines)])
                self.assertEqual(len(out), 1)
                self.assertEqual(out[0]["tunnel"], expected)
                self.assertEqual(out[0]["kind"], "lane")

    def test_hindhead(self):
        for lines in (["HINDHEAD TUNNEL", "CLOSED"], ["A3 TUNNEL", "CLOSED"], ["TUNNEL", "CLOSED"]):
            with self.subTest(lines=lines):
                signs = [
                    {"road": "A3", "direction": "southbound", "location": "A3 southbound between J1 and J2",
                     "lines": lines, "lat": 51.12, "lon": -0.72, "sid": "signs/A3-M1B", "set_at": "2026-12-30T18:40+00:00"},
                    {"road": "A3", "direction": "southbound", "location": "A3 southbound at Hindhead",
                     "lines": lines, "lat": 51.113, "lon": -0.733, "sid": "signs/A3-M2B", "set_at": "2026-12-30T18:42+00:00"},
                ]
                out = self.build(existing=[], signs=signs)
                self.assertEqual(len(out), 1, out)
                self.assertEqual(out[0]["location"], "A3 southbound Hindhead — tunnel closed")

    def test_inactive_future_and_ended_signs(self):
        base = self.tunnels()[0]
        for lines in ([], ["QUEUE", "CAUTION"], ["LEFT TUNNEL", "OPEN"], ["TUNNEL CLOSED", "TONIGHT"],
                      ["TUNNEL CLOSED", "FROM 22:00"], ["TUNNEL", "REOPENED"], ["NO TUNNEL", "CLOSED"],
                      ["LANE 1 CLOSED", "IN TUNNEL"]):
            with self.subTest(lines=lines):
                self.assertEqual(self.build(signs=[dict(base, lines=lines)]), [])
        self.assertEqual(self.build(signs=[dict(base, journey=True)]), [])

    def test_separate_bores_and_directions(self):
        a, b, c = copy.deepcopy(self.tunnels())
        b["lines"] = ["RIGHT TUNNEL", "CLOSED"]
        c["direction"] = "southbound"
        c["location"] = "A282 southbound within the A296/A225 junction"
        out = self.build(signs=[a, b, c])
        self.assertEqual(len(out), 3, out)

    def test_datex_takes_priority(self):
        for kind in ("lane", "full"):
            with self.subTest(kind=kind):
                c = self.datex(kind=kind, full=kind == "full", tunnel_datex="West tunnel closure")
                items = [c]
                sign_lanes.normalize_tunnel_closures(items, self.signs, NOW)
                st.normalize_existing(items, self.signs, NOW)
                self.assertEqual(self.build(existing=items), [])
                st.annotate(items, self.signs, NOW)
                self.assertEqual(c["kind"], "lane")
                self.assertFalse(c["full"])
                tk = ticker._nh_items(items, self.signs, [], filter_now=NOW)
                self.assertEqual([x["label"] for x in tk], ["TUNNEL CLOSED"])
                self.assertEqual(tk[0]["text"], "A282 northbound Dartford — left (west) tunnel closed")

    def test_unlabelled_datex_lane_takes_priority(self):
        c = self.datex()
        self.assertEqual(self.build(existing=[c]), [])
        st.annotate([c], self.signs, NOW)
        self.assertEqual(c["tunnel"], "Left (west) tunnel closed")

    def test_saved_datex_tunnel_event(self):
        with open(os.path.join(ROOT, "tests", "fixtures_suppression_merge.json")) as f:
            old = json.load(f)["a282"]
        now = dt.datetime(2026, 12, 30, 17, 13, tzinfo=dt.timezone.utc)
        lanes = copy.deepcopy(old["lanes"])
        sign_lanes.normalize_tunnel_closures(lanes, old["signs"], now)
        st.normalize_existing(lanes, old["signs"], now)
        lanes = sign_lanes.merge_datex(lanes, old["signs"], now)
        self.assertEqual(st.build(old["signs"], old["lanes"] + lanes, [], now), [])
        st.annotate(lanes, old["signs"], now)
        self.assertEqual(len(lanes), 1)
        self.assertEqual(lanes[0]["tunnel"], "Left (west) tunnel closed")

    def test_unrelated_datex_does_not_hide_tunnel(self):
        others = [
            self.datex(direction="southbound", location="A282 southbound between A206 and A296/A225"),
            self.datex(tunnel_datex="Right tunnel closed"),
            self.datex(end="2026-12-30T18:45+00:00"),
            self.datex(planned=True, reason="roadworks"),
        ]
        for c in others:
            with self.subTest(c=c):
                self.assertEqual(len(self.build(existing=[c])), 1)

    def test_full_road_closure_stays_full(self):
        c = self.datex(kind="full", full=True, tunnel_datex="A282 closed. Tunnel closed")
        st.normalize_existing([c], self.signs, NOW)
        st.annotate([c], self.signs, NOW)
        self.assertTrue(c["full"])
        self.assertEqual(c["kind"], "full")
        self.assertEqual(self.build(existing=[c]), [])
        road = dict(self.tunnels()[0], road="M3", direction="northbound", location="M3 northbound between J3 and J4",
                    lines=["M3 CLOSED", "J3-J4"], lat=51.3, lon=-0.5)
        live = ticker.live_closures([], [road], filter_now=NOW)
        self.assertEqual(len(live), 1)
        self.assertEqual(live[0]["road"], "M3")

    def test_suppression_and_five_day_rule(self):
        cf._state.update(active=True, now=NOW, history={}, seen=set(), scopes=set(),
                         suppressed={cf.ident(s["sid"]) for s in self.tunnels()[:2]})
        out = self.build()
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["signs_count"], 1)
        cf._state["suppressed"] = {cf.ident(s["sid"]) for s in self.tunnels()}
        self.assertEqual(self.build(), [])
        cf.reset()
        self.assertEqual(self.build(now=NOW + dt.timedelta(days=6)), [])

    def test_stale_datex_still_hidden(self):
        c = self.datex(sid="signs/M25-S4059B", from_signs=True, datex_sign_lane=True,
                       start="2026-12-30T17:00+00:00", upd="2026-12-30T17:03+00:00",
                       reason="Left (west) tunnel closed", tunnel="Left (west) tunnel closed")
        cf._state.update(active=True, now=NOW, has_vms=True, vms_signs=[], history={}, scopes=set(), seen=set())
        self.assertTrue(cf.hidden(c, NOW))
        self.assertEqual(ticker._nh_items([c], [], [], filter_now=NOW), [])
        cf._state["vms_signs"] = copy.deepcopy(self.tunnels())
        self.assertFalse(cf.hidden(c, NOW))

    def test_banner_and_ticker_order(self):
        tunnel = self.build()[0]
        full = self.datex(kind="full", full=True, road="M20", direction="eastbound",
                          location="M20 eastbound between J5 and J6", sid="999")
        lane = self.datex(road="M3", location="M3 eastbound between J3 and J4", sid="998")
        planned = self.datex(kind="lane", planned=True, road="A3", direction="southbound",
                             location="A3 southbound Hindhead", lat=51.113, lon=-0.733,
                             desc="Northbound tunnel closure", sid="997")
        ended = self.datex(tunnel="Right (east) tunnel closed", end="2026-12-30T18:49+00:00", sid="996")
        items = [lane, tunnel, planned, full, ended]
        st.annotate(items, [], NOW)
        tk = ticker._nh_items(items, [], [], filter_now=NOW)
        labels = [x["label"] for x in tk]
        self.assertEqual(labels, ["NH CLOSURE", "TUNNEL CLOSED", "TUNNEL CLOSED", "NH LANE"], tk)
        self.assertEqual([x["severity"] for x in tk[:3]], ["red", "red", "red"])
        with open(os.path.join(ROOT, "index.html")) as f:
            html = f.read()
        self.assertIn("x.tunnel&&!x.full?'Tunnel closed'", html)
        self.assertIn("if(r.tunnel||r.label==='TUNNEL CLOSED')return 1", html)

    def test_incident_reports_attach_to_tunnel(self):
        report = dict(self.tunnels()[0], sid="signs/TEST-INCIDENT", lines=["INCIDENT", "SLOW DOWN"])
        self.signs.append(report)
        out = self.build()
        reports = sign_incidents.build(self.signs, out, NOW)
        self.assertEqual([r["road"] for r in reports], ["M27"])
        self.assertIn("incident_report", out[0])
        combined = dict(self.tunnels()[0], lines=["LEFT TUNNEL", "CLOSED", "ACCIDENT"])
        self.assertEqual(sign_incidents.detect(combined), "")


if __name__ == "__main__":
    unittest.main()
