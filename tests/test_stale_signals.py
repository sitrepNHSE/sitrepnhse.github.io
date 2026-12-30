"""30 Dec 2026: automatic hiding of stale, uncorroborated unplanned signal-derived closure records."""
import datetime as dt, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import closure_filter as cf

UTC = dt.timezone.utc


def sign(sid, road, direction, location, lines, lat, lon):
    return {"sid": sid, "road": road, "roads": [road], "direction": direction, "location": location,
            "lines": lines, "lat": lat, "lon": lon}


A282 = {"src": "NH", "sid": "signs/M25-S4059B", "kind": "lane", "datex_sign_lane": True, "from_signs": True,
        "planned": False, "road": "A282", "direction": "northbound", "location": "A282 northbound within the A206 junction",
        "start": "2026-12-30T16:22:09+00:00", "upd": "2026-12-30T17:03+00:00",
        "reason": "set from roadside signs/signals - no cause given", "lat": 51.4616, "lon": 0.255}


class StaleSignals(unittest.TestCase):
    def setUp(self):
        cf.reset()
        self.now = dt.datetime(2026, 12, 30, 17, 45, tzinfo=UTC)
        cf._state.update(active=True, has_vms=True, history={}, now=self.now, vms_signs=[])

    def test_stale_uncorroborated_hidden(self):
        cf._state["vms_signs"] = [sign("signs/M25-M4059B", "A282", "northbound", "A282 northbound exit for A206",
                                      ["Caution"], 51.45113, 0.23902)]
        self.assertTrue(cf.hidden(dict(A282), self.now))
        self.assertIn("stale|M25-S4059B|A282", cf._state["history"])

    def test_corroborated_kept(self):
        cf._state["vms_signs"] = [sign("signs/M25-M4059B", "A282", "northbound", "A282 northbound exit for A206",
                                      ["LEFT TUNNEL", "CLOSED"], 51.45113, 0.23902)]
        self.assertFalse(cf.hidden(dict(A282), self.now))

    def test_opposite_direction_does_not_corroborate(self):
        cf._state["vms_signs"] = [sign("signs/M25-M4061A", "A282", "southbound", "A282 southbound between A206 and A296/A225",
                                      ["LANE", "CLOSED"], 51.44977, 0.23762)]
        self.assertTrue(cf.hidden(dict(A282), self.now))

    def test_fresh_kept(self):
        self.assertFalse(cf.hidden(dict(A282), dt.datetime(2026, 12, 30, 16, 40, tzinfo=UTC)))
        self.assertFalse(cf.hidden(dict(A282, upd="2026-12-30T17:30+00:00"), self.now))

    def test_fail_open_without_vms(self):
        cf._state["has_vms"] = False
        self.assertFalse(cf.hidden(dict(A282), self.now))

    def test_planned_and_sign_only_untouched(self):
        self.assertFalse(cf.hidden(dict(A282, planned=True), self.now))
        self.assertFalse(cf.hidden(dict(A282, sid="signlane/A282-northbound-A206", sign_lane=True, datex_sign_lane=False),
                                   self.now))

    def test_future_closure_legend_does_not_corroborate(self):
        self.assertEqual(cf.corroborating_legend(sign("x", "A282", "northbound", "", ["NIGHT CLOSURES", "6 & 7 JAN"], 0, 0)), "")
        self.assertEqual(cf.corroborating_legend(sign("x", "A282", "northbound", "", ["QUEUE", "CAUTION"], 0, 0)), "")
        self.assertTrue(cf.corroborating_legend(sign("x", "M25", "anticlockwise", "", ["REPORT OF", "BLOCKED LANE"], 0, 0)))


if __name__ == "__main__":
    unittest.main()
