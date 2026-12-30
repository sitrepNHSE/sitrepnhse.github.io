"""30 Dec 2026 19:10: Dartford west tunnel and the causeless A206 exit signal record were one event."""
import copy, datetime as dt, json, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import closure_filter as cf
import sign_lanes, sign_tunnels, ticker

NOW = dt.datetime(2026, 12, 30, 19, 10, 22, tzinfo=dt.timezone.utc)


class DartfordSlipMerge(unittest.TestCase):
    def setUp(self):
        cf.reset()
        with open(os.path.join(ROOT, "tests", "fixtures_dartford_slip_1910.json")) as f:
            self.f = json.load(f)
        self.signs = copy.deepcopy(self.f["signs"])
        self.slip = copy.deepcopy(next(c for c in self.f["lanes"] if c["sid"] == "signs/M25-M4059B"))
        self.tunnel = copy.deepcopy(next(c for c in self.f["lanes"] if c["sid"] == "signs/M25-M4062B"))

    def tearDown(self):
        cf.reset()

    def process(self, items, signs=None):
        signs = self.signs if signs is None else signs
        items = copy.deepcopy(items)
        sign_lanes.normalize_tunnel_closures(items, signs, NOW)
        sign_tunnels.normalize_existing(items, signs, NOW)
        out = sign_lanes.merge_datex(items, signs, NOW)
        sign_tunnels.annotate(out, signs, NOW)
        return sign_lanes.safe_fold_causeless_signals(out, signs, NOW)

    def test_live_1910_leaves_existing_tunnel_entry_unchanged(self):
        before = copy.deepcopy(self.f["lanes"])
        expected = [c for c in before if c["sid"] != self.slip["sid"]]
        # Direct filtering must preserve the published entry byte for byte.
        self.assertEqual(sign_lanes.fold_causeless_signals(copy.deepcopy(before), self.signs, NOW), expected)
        out = self.process(before)
        # Reprocessing a published item resets its per-run signal count, independently of this duplicate.
        self.assertEqual(out, self.process(expected))

        self.assertEqual(len(before) - len(out), 1)
        self.assertEqual([c["sid"] for c in out], [c["sid"] for c in expected])
        a282 = [c for c in out if c.get("road") == "A282"]
        self.assertEqual(len(a282), 1)
        self.assertEqual(a282[0]["location"], "A282 northbound A296/A225 to A206")
        self.assertEqual(a282[0]["reason"], "Left (west) tunnel closed")
        self.assertEqual(self.process(out), out)

    def test_original_signal_sections(self):
        first, second = copy.deepcopy(self.tunnel), copy.deepcopy(self.tunnel)
        for c in (first, second):
            for k in ("merged_locations", "signal_ids", "signs_count", "tunnel", "tunnel_display"):
                c.pop(k, None)
        first.update(sid="signs/M25-S4059B", location="A282 northbound within the A206 junction")
        second.update(sid="signs/M25-M4062B", location="A282 northbound between A296/A225 and A206")
        for order in ([self.slip, first, second], [first, second, self.slip]):
            baseline = self.process([first, second])
            self.assertEqual(self.process(order), baseline)
            self.assertEqual(len(baseline), 1)

    def test_ticker_and_banner_data(self):
        out = self.process(self.f["lanes"])
        tk = ticker._nh_items([c for c in out if c.get("road") == "A282"], self.signs, [], filter_now=NOW)
        self.assertEqual([x["label"] for x in tk], ["TUNNEL CLOSED"])
        self.assertEqual(tk[0]["severity"], "red")
        self.assertNotIn("exit for", tk[0]["text"].lower())
        self.assertEqual(ticker.live_closures(out, self.signs, filter_now=NOW), [])

    def test_national_uses_same_rule(self):
        out = self.process(self.f["lanes"])
        national = copy.deepcopy(self.f["national"])
        self.assertEqual(len(national), 1)
        self.assertEqual(sign_lanes.national_fold_causeless_signals(national, {"lanes": out}, [], self.signs, NOW), [])
        self.assertEqual(sign_lanes.national_fold_causeless_signals(national, {"lanes": []}, [], self.signs, NOW), national)
        own = dict(national[0], reason="vehicle fire")
        self.assertEqual(sign_lanes.national_fold_causeless_signals([own], {"lanes": out}, [], self.signs, NOW), [own])

    def test_genuine_separate_slips_remain(self):
        changes = [
            {"reason": "accident"},
            {"desc": "Roadworks on exit"},
            {"sign_text": "SLIP ROAD / CLOSED"},
            {"start": "2026-12-30T18:52+00:00"},
            {"start": "2026-12-30T18:30+00:00"},
            {"start": None},
            {"direction": "southbound", "location": "A282 southbound exit for A206"},
            {"road": "M25", "location": "M25 northbound exit for A206"},
            {"location": "A282 northbound exit for A2", "lat": 51.40, "lon": 0.15},
            {"src": "TomTom"},
            {"sid": "123456", "from_signs": False},
            {"planned": True, "reason": "roadworks"},
        ]
        for change in changes:
            with self.subTest(change=change):
                slip = dict(copy.deepcopy(self.slip), **change)
                out = sign_lanes.fold_causeless_signals([copy.deepcopy(self.tunnel), slip], self.signs, NOW)
                self.assertIn(slip, out)
        self.assertEqual(self.process([self.slip]), self.process([self.slip]))
        self.assertEqual(len(self.process([self.slip])), 1)
        other = dict(copy.deepcopy(self.slip), sid="signs/TEST-SLIP2")
        out = sign_lanes.fold_causeless_signals([copy.deepcopy(self.slip), other], [], NOW)
        self.assertEqual(len(out), 2)

    def test_general_road_merged_lane_and_tunnel_items(self):
        base = {"src": "NH", "kind": "lane", "full": False, "planned": False, "road": "M20",
                "direction": "eastbound", "lanes": [], "desc": "", "end": None, "from_signs": True,
                "start": "2026-12-30T18:40+00:00", "datex_sign_lane": True, "generic_lane": True,
                "reason": "set from roadside signs/signals - no cause given", "lat": 51.25, "lon": 0.5}
        a = dict(base, sid="signs/M20-1", location="M20 eastbound between J4 and J5")
        b = dict(base, sid="signs/M20-2", location="M20 eastbound between J5 and J7")
        slip = dict(base, sid="signs/M20-3", kind="slip", location="M20 eastbound exit for J6",
                    start="2026-12-30T18:50+00:00")
        slip.pop("datex_sign_lane")
        baseline = self.process([a, b], [])
        self.assertEqual(len(baseline), 1)
        self.assertEqual(self.process([slip, a, b], []), baseline)

        tunnel = dict(base, road="A3", direction="southbound", sid="signlane/A3-tunnel",
                      location="A3 southbound Hindhead — tunnel closed", datex_sign_lane=False, sign_lane=True,
                      tunnel="Tunnel closed", reason="Tunnel closed",
                      merged_locations=["A3 southbound between J1 and J2"], lat=51.113, lon=-0.733)
        for kind, loc in (("slip", "A3 southbound exit for J2"), ("slip", "A3 southbound exit for Hindhead"),
                          ("lane", "A3 southbound near Hindhead")):
            with self.subTest(kind=kind, loc=loc):
                c = dict(base, road="A3", direction="southbound", sid="signs/A3-9", kind=kind,
                         location=loc, lat=51.114, lon=-0.732)
                c.pop("datex_sign_lane")
                self.assertEqual(sign_lanes.fold_causeless_signals([c, copy.deepcopy(tunnel)], [], NOW), [tunnel])

        ended = dict(copy.deepcopy(self.tunnel), end="2026-12-30T19:00+00:00")
        out = sign_lanes.fold_causeless_signals([ended, copy.deepcopy(self.slip)], [], NOW)
        self.assertEqual(len(out), 2)


if __name__ == "__main__":
    unittest.main()
