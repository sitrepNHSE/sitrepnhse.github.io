"""Reports of incidents from signs, using the M27 eastbound signs live on 30 December 2026."""
import copy, datetime as dt, json, os, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import closure_filter as cf
import sign_incidents as si
import sign_lanes

NOW = dt.datetime(2026, 12, 30, 18, 30, tzinfo=dt.timezone.utc)


class SignIncidents(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "tests", "fixtures_sign_incidents.json")) as f:
            self.f = json.load(f)
        cf.reset()

    def tearDown(self):
        cf.reset()

    def closure(self, **kw):
        c = {"src": "NH", "kind": "lane", "full": False, "planned": False, "road": "M27",
             "direction": "eastbound", "location": "M27 eastbound between J3 and J4", "lanes": ["lane 1"],
             "start": "2026-12-30T18:00+00:00", "end": None, "sid": "test-closure",
             "lat": 50.955, "lon": -1.44, "reason": "set from roadside signs/signals - no cause given"}
        c.update(kw)
        return c

    def test_live_m27_signs_merge(self):
        out = si.build(self.f["signs"], copy.deepcopy(self.f["lanes"]), NOW)
        self.assertEqual(len(out), 1)
        x = out[0]
        self.assertEqual(x["location"], "M27 eastbound J2 to J4")
        self.assertEqual(x["sign_text"], "INCIDENT / SLOW DOWN")
        self.assertEqual(x["signs_count"], 2)
        self.assertEqual(x["start"], "2026-12-30T17:51:00+00:00")
        self.assertEqual(x["set_by"], "System")
        self.assertFalse(x["confirmed"])
        self.assertEqual((x["lat"], x["lon"]), (50.95381, -1.45897))

    def test_detection(self):
        yes = ["INCIDENT", "INCIDENT / SLOW DOWN", "INCIDENT / AHEAD", "REPORT OF / OBSTRUCTION",
               "REPORT OF / BLOCKED LANE", "REPORT OF / DEBRIS", "REPORT OF / ANIMAL", "REPORT OF / PEDESTRIAN",
               "REPORT OF / BROKEN DOWN / VEHICLE", "ACCIDENT", "COLLISION", "STRANDED VEHICLE",
               "BROKEN DOWN / VEHICLE", "OBSTRUCTION", "DEBRIS", "ANIMALS ON ROAD", "PEOPLE ON ROAD",
               "VEHICLE FIRE", "SPILLAGE", "QUEUE AFTER / INCIDENT", "FOG / INCIDENT AHEAD"]
        no = ["DRUG DRIVING / COSTS LIVES", "DON'T DRINK / AND DRIVE", "DART CHARGE / PAY ONLINE",
              "To J1 / for M25 / 10 miles / 10 mins", "QUEUE / AHEAD", "CONGESTION / CAUTION", "Caution",
              "INCIDENT / 6 JAN", "ACCIDENT / TONIGHT", "INCIDENT / FROM 20:00", "INCIDENT / 02/01",
              "M3 J2-J3 / TECH REPAIRS / IN PROGRESS", "ROADWORKS / DEBRIS", "FOG", "ICE",
              "REPORT OF / FOG", "REPORT OF / QUEUES", "INCIDENT / CLEARED", "LANE 1 / CLOSED", ""]
        for msg in yes:
            self.assertTrue(si.detect({"lines": msg.split(" / ")}), msg)
        for msg in no:
            self.assertFalse(si.detect({"lines": msg.split(" / ") if msg else []}), msg)
        self.assertFalse(si.detect({"lines": ["INCIDENT"], "journey": True}))

    def test_confirmed_moves_to_closure_and_returns(self):
        for kind in [
            {},
            {"sid": "signs/M27-S9123A", "datex_sign_lane": True},
            {"sid": "signlane/M27-eastbound-J3-J4", "sign_lane": True, "from_signs": True},
            {"sid": "signclosure/M27-J4-J5", "kind": "full", "full": True, "from_signs": True,
             "location": "between J4 and J5"},
            {"location": "M27 eastbound exit", "lat": 50.955, "lon": -1.455},
        ]:
            lanes = [self.closure(**kind)]
            self.assertEqual(si.build(self.f["signs"], lanes, NOW), [], kind)
            self.assertEqual(lanes[0]["reason"], "Incident — sign reads: INCIDENT / SLOW DOWN")
            si.build([], lanes, NOW)
            self.assertNotIn("incident_report", lanes[0])
            self.assertEqual(lanes[0]["reason"], "set from roadside signs/signals - no cause given")
        self.assertEqual(len(si.build(self.f["signs"], [], NOW)), 1)

    def test_unrelated_closures_do_not_confirm(self):
        for kw in [
            {"direction": "westbound", "location": "M27 westbound between J4 and J3"},
            {"road": "M3"},
            {"location": "M27 eastbound between J9 and J10", "lat": 50.868, "lon": -1.2},
            {"end": "2026-12-30T18:10+00:00"},
            {"start": "2026-12-30T20:00+00:00"},
            {"planned": True, "reason": "roadworks: road improvement scheme"},
        ]:
            lanes = [self.closure(**kw)]
            self.assertEqual(len(si.build(self.f["signs"], lanes, NOW)), 1, kw)
            self.assertNotIn("incident_report", lanes[0])

    def test_sign_derived_lane_closure_confirms(self):
        signs = copy.deepcopy(self.f["signs"])
        lane = copy.deepcopy(signs[0])
        lane.update(sid="signs/M27-M9130A", lines=["LANE 1", "CLOSED"], road="M27", direction="eastbound",
                    location="M27 eastbound between J3 and J4", lat=50.954, lon=-1.455,
                    set_at="2026-12-30T17:51+00:00", journey=False)
        signs.append(lane)
        lanes = sign_lanes.build(signs, [], [], NOW)
        self.assertEqual(len(lanes), 1)
        self.assertEqual(si.build(signs, lanes, NOW), [])
        self.assertIn("INCIDENT / SLOW DOWN", lanes[0]["incident_report"]["text"])

    def test_filters_clearing_and_separation(self):
        self.assertEqual(si.build([], [], NOW), [])
        self.assertEqual(si.build(self.f["signs"], [], NOW + dt.timedelta(days=6)), [])
        signs = copy.deepcopy(self.f["signs"])
        incident = [s for s in signs if si.detect(s)]
        incident[0]["road"] = "M4"
        incident[1]["road"] = "M40"
        self.assertEqual(si.build(signs, [], NOW), [])

        signs = copy.deepcopy(self.f["signs"])
        incident = [s for s in signs if si.detect(s)]
        incident[1].update(direction="westbound", location="M27 westbound between J3 and J2")
        self.assertEqual(len(si.build(signs, [], NOW)), 2)
        incident[1].update(direction="eastbound", location="M27 eastbound between J9 and J10",
                           lat=50.86818, lon=-1.1999)
        self.assertEqual(len(si.build(signs, [], NOW)), 2)

    def test_suppression_and_tracked_age(self):
        incident = [s for s in self.f["signs"] if si.detect(s)]
        cf._state.update(active=True, now=NOW, history={}, signs={}, suppressed={cf.ident(s["sid"]) for s in incident},
                         seen=set(), scopes=set(), seed={})
        self.assertEqual(si.build(self.f["signs"], [], NOW), [])
        cf._state["suppressed"] = set()
        self.assertEqual(len(si.build(self.f["signs"], [], NOW)), 1)
        for v in cf._state["history"].values():
            v["since"] = "2026-12-20T10:00:00+00:00"
        self.assertEqual(si.build(self.f["signs"], [], NOW), [])

    def test_ticker_order(self):
        reports = si.build(self.f["signs"], [], NOW)
        tk = {"items": [{"label": "NH LANE", "text": "lane"}, {"source": "MET", "text": "weather"}],
              "counts": {"nh": 1, "met": 1}}
        si.add_to_ticker(tk, reports)
        self.assertEqual([x["text"] for x in tk["items"]],
                         ["lane", "M27 EASTBOUND J2-J4: INCIDENT (SIGNS)", "weather"])
        self.assertEqual(tk["items"][1]["label"], "REPORT OF INCIDENT")
        empty = {"items": [], "counts": {"nh": 0}}
        self.assertEqual(si.add_to_ticker(empty, []), {"items": [], "counts": {"nh": 0}})


if __name__ == "__main__":
    unittest.main()
