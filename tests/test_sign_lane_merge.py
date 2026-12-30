"""30 Dec 2026: neighbouring sign-only lane closures for one event are listed once (M27 eastbound J8 / J8 to J9)."""
import copy, datetime as dt, json, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import closure_filter as cf
import sign_lanes

NOW = dt.datetime(2026, 12, 30, 18, 6, tzinfo=dt.timezone.utc)


class SignLaneMerge(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "tests", "fixtures_sign_lane_merge.json")) as f:
            self.f = json.load(f)
        cf.reset()

    def test_m27_fixture_merges_to_one_item(self):
        items = copy.deepcopy(self.f["items"])
        self.assertEqual(len(items), 2)
        out = sign_lanes.merge_sign_lanes(items, copy.deepcopy(self.f["signs"]), NOW)
        self.assertEqual(len(out), 1)
        m = out[0]
        self.assertEqual(m["location"], "M27 eastbound J8 to J9")
        self.assertEqual(m["start"], "2026-12-30T17:55:00+00:00")
        self.assertEqual(m["signs_count"], 2)
        # pinned at the downstream-most point (the J8 to J9 sign)
        downstream = next(c for c in items if c["sid"] == "signlane/M27-eastbound-J8-J9")
        self.assertEqual((m["lat"], m["lon"]), (downstream["lat"], downstream["lon"]))

    def test_separate_events_stay_apart(self):
        items = copy.deepcopy(self.f["items"])
        items[0]["start"] = "2026-12-30T17:30:00+00:00"
        self.assertEqual(len(sign_lanes.merge_sign_lanes(items, [], NOW)), 2)
        items = copy.deepcopy(self.f["items"])
        items[0]["direction"] = "westbound"
        items[0]["location"] = "M27 westbound at J8"
        self.assertEqual(len(sign_lanes.merge_sign_lanes(items, [], NOW)), 2)


if __name__ == "__main__":
    unittest.main()
