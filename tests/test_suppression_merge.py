import copy, datetime as dt, json, os, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import closure_filter as cf
import suppression, suppress_sign, sign_lanes, ticker

NOW = dt.datetime(2026, 12, 30, 17, 43, tzinfo=dt.timezone.utc)
A2 = "signs/A2-M8420A"
S1 = "signs/M25-S4838B"
S2 = "signs/M25-S4842B"


class Tests(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "tests", "fixtures_suppression_merge.json")) as f:
            self.f = json.load(f)
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = {}
        files = {
            "SUPPRESSED_FILE": ("suppressed.json", self.f["suppressed"]),
            "HISTORY_FILE": ("history.json", {}),
            "NATIONAL_FILE": ("national.json", {}),
            "SE_FILE": ("data.json", {}),
            "TIMES_FILE": ("times.json", {}),
        }
        for name, (fn, value) in files.items():
            self.saved[name] = getattr(cf, name)
            path = os.path.join(self.tmp.name, fn)
            suppression.write(path, value)
            setattr(cf, name, path)
        self.saved_state = suppression.STATE_FILE
        suppression.STATE_FILE = os.path.join(self.tmp.name, "state.json")
        cf.reset()

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(cf, k, v)
        suppression.STATE_FILE = self.saved_state
        self.tmp.cleanup()
        cf.reset()

    def run_filter(self):
        cf.reset()
        cf.prepare(NOW, copy.deepcopy(self.f["vms"]))
        cf.update_suppression(copy.deepcopy(self.f["closures"]))

    def signal(self, sid=S1):
        for s in self.f["closures"][0]["D2Payload"]["situation"]:
            if s["idG"] == sid:
                return next(iter(s["situationRecord"][0].values()))

    def a2(self):
        for c in self.f["vms"][0]["D2Payload"]["vmsControllerStatus"]:
            if c["vmsControllerReference"]["idG"] == A2:
                return c["vmsStatus"][0]["vmsStatus"]

    def lane(self, sid):
        return {"src": "NH", "sid": sid, "kind": "lane", "planned": False, "from_signs": True,
                "datex_sign_lane": True, "road": "M25", "start": NOW.isoformat()}

    def test_unchanged_and_distinct_devices(self):
        self.run_filter()
        for sid in (A2, S1, S2):
            self.assertTrue(cf.excluded_sign(sid))
        for sid in ("signs/M25-M4838B", "signs/M25-M4842B", "signs/A2-S8420A"):
            self.assertFalse(cf.excluded_sign(sid))
        self.signal()["situationRecordVersionTime"] = "2026-12-30T17:40:00Z"
        self.run_filter()
        self.assertTrue(cf.hidden(self.lane(S1), NOW))
        self.assertEqual(suppression.state()["lifted"], [])

    def assert_lifted_persistently(self, sid):
        self.run_filter()
        self.assertFalse(cf.excluded_sign(sid))
        log = suppression.state()["lifted"]
        self.assertEqual([x["sid"] for x in log], [sid])
        self.assertTrue(log[0]["lifted_at"])
        self.assertTrue(log[0]["reason"])
        # Even if the same display returns later, the old suppression does not return.
        with open(os.path.join(ROOT, "tests", "fixtures_suppression_merge.json")) as f:
            original = json.load(f)
        self.f["vms"], self.f["closures"] = original["vms"], original["closures"]
        self.run_filter()
        self.assertFalse(cf.excluded_sign(sid))

    def test_legend_change(self):
        mm = self.a2()["vmsMessage"][0]["vmsMessage"]
        mm["displayAreaSettings"][0]["displayAreaSettings"]["vmsTextDisplay"]["textLine"] = [
            {"lineIndex": 0, "textLine": {"textLine": "ACCIDENT"}}]
        self.assert_lifted_persistently(A2)

    def test_blank_sign(self):
        self.a2()["vmsMessage"] = []
        self.assert_lifted_persistently(A2)

    def test_sign_gone(self):
        cs = self.f["vms"][0]["D2Payload"]["vmsControllerStatus"]
        cs[:] = [c for c in cs if c["vmsControllerReference"]["idG"] != A2]
        self.assert_lifted_persistently(A2)

    def test_new_record(self):
        r = self.signal()
        r["situationRecordCreationTime"] = "2026-12-30T17:40:00Z"
        self.assert_lifted_persistently(S1)

    def test_new_start(self):
        self.signal()["validity"]["validityTimeSpecification"]["overallStartTime"] = "2026-12-30T17:41:00Z"
        self.assert_lifted_persistently(S1)

    def test_record_gone(self):
        sits = self.f["closures"][0]["D2Payload"]["situation"]
        sits[:] = [s for s in sits if s["idG"] != S1]
        self.assert_lifted_persistently(S1)

    def test_record_suspended(self):
        self.signal(S2)["validity"]["validityStatus"] = "suspended"
        self.assert_lifted_persistently(S2)

    def test_unavailable_feed_keeps_suppression(self):
        cf.reset()
        cf.prepare(NOW, None)
        cf.update_suppression(None)
        cf.update_suppression([{"error": "unavailable"}])
        for sid in (A2, S1, S2):
            self.assertTrue(cf.excluded_sign(sid))

    def test_helper_adds_again_after_lift(self):
        self.signal()["validity"]["validityStatus"] = "suspended"
        self.run_filter()
        self.signal()["validity"]["validityStatus"] = "active"
        self.signal()["situationRecordCreationTime"] = "2026-12-30T17:40:00Z"
        self.signal()["validity"]["validityTimeSpecification"]["overallStartTime"] = "2026-12-30T17:40:00Z"
        snap = suppression.snapshot(self.f["vms"], self.f["closures"], NOW)
        sid, e = suppress_sign.add("M25-S4838B", "Test note", snap, NOW)
        self.assertEqual(sid, S1)
        self.assertEqual(e["note"], "Test note")
        self.run_filter()
        self.assertTrue(cf.hidden(self.lane(S1), NOW))

    def check_merge(self, lanes):
        signs = self.f["a282"]["signs"]
        now = dt.datetime(2026, 12, 30, 17, 13, tzinfo=dt.timezone.utc)
        sign_lanes.normalize_tunnel_closures(lanes, signs, now)
        out = sign_lanes.merge_datex(lanes, signs, now)
        self.assertEqual(len(out), 1, out)
        c = out[0]
        self.assertEqual(c["location"], "A282 northbound A296/A225 to A206")
        self.assertEqual(c["reason"], "Left (west) tunnel closed")
        self.assertEqual(c["kind"], "lane")
        self.assertFalse(c["full"])
        self.assertEqual(len(c["signal_ids"]), 4)
        self.assertEqual(c["start"], "2026-12-30T16:21:00+00:00")
        tk = ticker._nh_items(out, signs, [], filter_now=now)
        self.assertEqual(len([x for x in tk if "A282" in x["text"]]), 1, tk)
        self.assertEqual(ticker.live_closures(out, signs, filter_now=now), [])
        return out

    def test_merge_saved_a282(self):
        self.check_merge(copy.deepcopy(self.f["a282"]["lanes"]))

    def test_merge_a282_lane_records(self):
        lanes = copy.deepcopy(self.f["a282"]["lanes"])
        for c in lanes:
            c.update(kind="lane", full=False, datex_sign_lane=True, generic_lane=True)
            c.pop("sign_text", None)
        self.check_merge(lanes)

    def test_merge_keeps_separate_events_and_clears(self):
        now = dt.datetime(2026, 12, 30, 17, 13, tzinfo=dt.timezone.utc)
        base = copy.deepcopy(self.f["a282"]["lanes"][0])
        base.update(kind="lane", full=False, datex_sign_lane=True, generic_lane=True)
        base.pop("sign_text", None)

        def item(n, loc, d="northbound", start="2026-12-30T16:22+00:00"):
            c = copy.deepcopy(base)
            c.update(sid="signs/TEST-%d" % n, location=loc, direction=d, start=start)
            return c

        a = item(1, "M20 eastbound between J5 and J6", "eastbound")
        b = item(2, "M20 eastbound between J6 and J7", "eastbound")
        for c in (a, b):
            c["road"] = "M20"
        out = sign_lanes.merge_datex([a, b], [], now)
        self.assertEqual([c["location"] for c in out], ["M20 eastbound J5 to J7"])

        opposite = item(3, "A282 southbound between A206 and A296/A225", "southbound")
        first = item(4, "A282 northbound between A296/A225 and A206")
        later = item(5, "A282 northbound within the A206 junction", start="2026-12-30T17:00+00:00")
        gap = item(6, "A282 northbound within J31")
        planned = item(7, "A282 northbound within the A206 junction")
        planned.update(planned=True, datex_sign_lane=False)
        out = sign_lanes.merge_datex([first, opposite, later, gap, planned], [], now)
        self.assertEqual(len(out), 5, out)
        self.assertEqual(sign_lanes.merge_datex([], [], now), [])


if __name__ == "__main__":
    unittest.main()
