"""Regression tests for rechecking cameras hidden because they showed the unavailable placeholder."""
import contextlib, datetime as dt, io, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fetch
import national

UTC = dt.timezone.utc
FIX = ROOT / "tests" / "fixtures_cameras"
P1 = (FIX / "placeholder1.jpg").read_bytes()
P2 = (FIX / "placeholder2.jpg").read_bytes()
NIGHT = (FIX / "night.jpg").read_bytes()
NIGHT_352 = (FIX / "night_352.jpg").read_bytes()


class CameraBlankTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.now = dt.datetime(2027, 1, 1, 20, 20, tzinfo=UTC)
        self.ids = ["13428", "05549", "03827", "77777"]
        self.images = {"13428": NIGHT, "05549": P1, "03827": P2, "77777": NIGHT_352}
        self.requests = []
        self.candidates = set()
        self.status = ["77777"]
        cams = {"cameras": [[cid, "M23", "J9", "southbound", 51.2, 0.0] for cid in self.ids]}
        (self.dir / "cameras.json").write_text(json.dumps(cams))
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        for obj, name, value in [
            (fetch, "OUT", str(self.dir / "data.json")),
            (national, "CAMS", str(self.dir / "cameras.json")),
            (national, "OUT_DIR", str(self.dir)),
        ]:
            self.stack.enter_context(mock.patch.object(obj, name, value))
        self.stack.enter_context(mock.patch.object(fetch.urllib.request, "urlopen", side_effect=self.urlopen))
        self.stack.enter_context(mock.patch.object(fetch, "camera_shortlist", side_effect=lambda *a, **k: set(self.candidates)))
        self.stack.enter_context(mock.patch.object(fetch, "step_cameras", return_value=set()))
        self.stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        self.recovery = fetch.restore_dropped_camera_checks
        self.recovery_patch = mock.patch.object(fetch, "restore_dropped_camera_checks", side_effect=lambda prev, scope: dict(prev, recovery="2027-01-01"))
        self.recovery_patch.start()
        self.addCleanup(self.recovery_patch.stop)
        fetch._SE_CAMERA_RESULTS.clear()
        self.addCleanup(fetch._SE_CAMERA_RESULTS.clear)

    def urlopen(self, req, timeout=None):
        url = req.full_url
        if url == fetch.CAM_STATUS_URL:
            if self.status is None:
                raise OSError("status unavailable")
            return io.BytesIO(json.dumps({"dead": self.status}).encode())
        cid = url.rsplit("/", 1)[-1].split(".")[0]
        self.requests.append(cid)
        image = self.images.get(cid, NIGHT)
        if isinstance(image, Exception):
            raise image
        return io.BytesIO(image)

    def stamp(self, minutes=0):
        return (self.now - dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")

    def run_scope(self, scope, old):
        self.requests.clear()
        fetch._SE_CAMERA_RESULTS.clear()
        if scope == "se":
            dead = fetch.cameras_dead_part(old)
            blank, checked = fetch.cameras_blank_part({}, old, dead or [], self.now)
            check = fetch.camera_check_data(blank, checked, dead, "se")
        else:
            dead, ids = national.cameras_dead_national(old.get("cameras_dead"), {}, old.get("cameras_blank_check"))
            blank, check = national.cameras_blank_national(old.get("cameras_blank_check"), {}, dead, ids, self.now)
        return {"cameras_blank_check": check, "cameras_dead": sorted(set(dead or []) | set(blank))}

    def initial(self):
        return {
            "cameras_blank_check": {
                "blank": ["13428", "05549", "03827"],
                "checked": {cid: self.stamp(60 * 24 * 3) for cid in self.ids},
            },
            "cameras_dead": sorted(self.ids),
        }

    def test_recovered_camera_outside_shortlist_returns_next_update(self):
        for scope in ("se", "national"):
            with self.subTest(scope=scope):
                result = self.run_scope(scope, self.initial())
                self.assertEqual(set(self.requests), {"13428", "05549", "03827"})
                self.assertEqual(result["cameras_blank_check"]["blank"], ["03827", "05549"])
                self.assertEqual(result["cameras_dead"], ["03827", "05549", "77777"])

    def test_status_feed_failure_does_not_preserve_recovered_camera(self):
        self.status = None
        for scope in ("se", "national"):
            with self.subTest(scope=scope):
                old = self.initial()
                old["cameras_blank_check"]["status_dead"] = ["77777", "05549"]
                result = self.run_scope(scope, old)
                self.assertNotIn("13428", result["cameras_dead"])
                self.assertEqual(result["cameras_blank_check"]["status_dead"], ["05549", "77777"])
                self.assertIn("77777", result["cameras_dead"])
                self.now += dt.timedelta(minutes=5)
                self.images["05549"] = NIGHT
                again = self.run_scope(scope, result)
                self.assertNotIn("05549", again["cameras_blank_check"]["blank"])
                self.assertIn("05549", again["cameras_dead"])  # still dead according to the status feed
                self.images["05549"] = P1
                legacy = self.run_scope(scope, self.initial())
                self.assertNotIn("13428", legacy["cameras_dead"])

    def test_new_placeholders_are_detected_and_cleared(self):
        self.candidates = {"13428", "05549"}
        self.images["13428"] = P2
        for scope in ("se", "national"):
            with self.subTest(scope=scope):
                self.images["13428"] = P2
                first = self.run_scope(scope, {})
                self.assertEqual(first["cameras_blank_check"]["blank"], ["05549", "13428"])
                self.images["13428"] = NIGHT
                self.now += dt.timedelta(minutes=5)
                second = self.run_scope(scope, first)
                self.assertEqual(second["cameras_blank_check"]["blank"], ["05549"])

    def test_detection_matches_only_known_placeholders(self):
        self.assertTrue(fetch._camera_image_is_placeholder(P1))
        self.assertTrue(fetch._camera_image_is_placeholder(P2))
        comment = bytes((255, 254, 0, 5)) + b"abc"
        self.assertTrue(fetch._camera_image_is_placeholder(P1[:2] + comment + P1[2:]))
        self.assertFalse(fetch._camera_image_is_placeholder(NIGHT))
        self.assertFalse(fetch._camera_image_is_placeholder(NIGHT_352))
        self.assertIsNone(fetch._camera_image_is_placeholder(b"<html>error</html>"))
        self.assertIsNone(fetch._camera_image_is_placeholder(P1[:100]))

    def test_unreadable_flags_remain_queued_until_verified(self):
        self.images["13428"] = OSError("timeout")
        self.images["05549"] = OSError("timeout")
        for scope in ("se", "national"):
            with self.subTest(scope=scope):
                self.images["13428"] = OSError("timeout")
                self.images["05549"] = OSError("timeout")
                old = {"cameras_blank_check": {"blank": ["13428", "05549"],
                       "checked": {"13428": self.stamp(), "05549": self.stamp()}}}
                start = self.now
                try:
                    self.now = start + dt.timedelta(minutes=10)
                    first = self.run_scope(scope, old)
                    self.assertEqual(first["cameras_blank_check"]["blank"], ["05549", "13428"])
                    self.images["13428"] = NIGHT
                    self.images["05549"] = P1
                    self.now = start + dt.timedelta(minutes=15)
                    second = self.run_scope(scope, first)
                    self.assertEqual(second["cameras_blank_check"]["blank"], ["05549"])
                finally:
                    self.now = start
        self.images["13428"] = NIGHT
        self.images["05549"] = P1

    def test_timeout_preserves_placeholder_flags_and_pending_recovery(self):
        prev = {"blank": ["05549"], "pending": ["03827", "13428"],
                "checked": {"05549": self.stamp(60)}}
        ids = set(self.ids)
        blank, checked = fetch.refresh_blank_cameras(prev, {"77777"}, ids, self.now, 10, -1, "national")
        self.assertEqual(blank, ["05549"])
        data = fetch.camera_check_data(blank, checked, [], "national")
        self.assertEqual(data["pending"], ["03827", "13428"])
        self.assertEqual(self.requests, [])
        blank, _ = fetch.refresh_blank_cameras(data, {"77777"}, ids, self.now, 10, 30, "national")
        self.assertEqual(blank, ["03827", "05549"])
        self.assertEqual(fetch._BLANK_PENDING["national"], [])

    def test_one_time_recovery_requeues_only_unverified_cameras(self):
        path = self.dir / "camera_recheck_recovery.json"
        scripts = self.dir / "scripts"
        scripts.mkdir()
        (scripts / path.name).write_text(json.dumps({"national": ["13428", "05549", "03827"]}))
        prev = {"blank": [], "checked": {
            "13428": "2027-01-01T20:28:10+00:00",
            "05549": "2026-12-30T10:27:30+00:00"}}
        with mock.patch.object(fetch, "__file__", str(scripts / "fetch.py")):
            restored = self.recovery(prev, "national")
            self.assertEqual(restored["pending"], ["03827", "05549"])
            restored["pending"] = []
            self.assertEqual(self.recovery(restored, "national")["pending"], [])

    def test_national_reuses_recent_south_east_results(self):
        ids = set(self.ids)
        fetch.refresh_blank_cameras({"blank": ["05549"]}, {"13428"}, ids, self.now, 10, 30, "se")
        self.requests.clear()
        blank, _ = fetch.refresh_blank_cameras({"blank": ["05549", "13428"]}, {"03827"}, ids, self.now, 10, 30, "national")
        self.assertEqual(self.requests, ["03827"])
        self.assertEqual(blank, ["03827", "05549"])

    def test_budget_prioritises_hidden_cameras_and_rotates_others(self):
        for scope, limit in (("se", fetch.BLANK_MAX_PER_RUN), ("national", 120)):
            with self.subTest(scope=scope):
                ids = {"13428", "05549", "03827"} | {"%05d" % i for i in range(300)}
                hidden = {"13428", "05549", "03827"}
                prev = {"blank": sorted(hidden), "checked": {cid: self.stamp(120) for cid in ids}}
                prev["checked"]["00299"] = self.stamp(300)
                self.requests.clear()
                fetch._SE_CAMERA_RESULTS.clear()
                blank, checked = fetch.refresh_blank_cameras(prev, ids - hidden, ids, self.now, limit, 30, scope)
                self.assertEqual(len(self.requests), limit)
                self.assertTrue(hidden.issubset(set(self.requests)))
                self.assertIn("00299", self.requests)
                self.assertEqual(blank, ["03827", "05549"])
                first = set(self.requests)
                self.requests.clear()
                fetch.refresh_blank_cameras({"blank": blank, "checked": checked}, ids - hidden, ids,
                                            self.now + dt.timedelta(minutes=5), limit, 30, scope)
                self.assertLessEqual(len(self.requests), limit)
                self.assertTrue((ids - first).intersection(self.requests))

    def test_more_hidden_cameras_than_budget(self):
        ids = {"%05d" % i for i in range(150)}
        self.images = {cid: P1 for cid in ids}
        prev = {"blank": sorted(ids), "checked": {cid: self.stamp(5) for cid in ids}}
        blank, checked = fetch.refresh_blank_cameras(prev, {"00000"}, ids, self.now, 120, 30, "national")
        self.assertEqual(len(self.requests), 120)
        self.assertEqual(len(set(self.requests)), 120)
        unchecked = ids - set(self.requests)
        first = set(self.requests)
        self.requests.clear()
        blank, _ = fetch.refresh_blank_cameras({"blank": blank, "checked": checked}, {"00000"}, ids,
                                               self.now + dt.timedelta(minutes=5), 120, 30, "national")
        self.assertEqual(len(self.requests), 120)
        self.assertTrue(unchecked.issubset(set(self.requests)))
        self.assertEqual(set(blank), ids)


if __name__ == "__main__":
    unittest.main()
