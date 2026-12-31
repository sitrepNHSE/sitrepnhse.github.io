"""Regression: 30 Dec 2026 saving closure history failed once a stale-signal history entry was no longer present."""
import contextlib, datetime as dt, io, json, os, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import closure_filter as cf

UTC = dt.timezone.utc


class SaveHistory(unittest.TestCase):
    def setUp(self):
        cf.reset()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(cf.reset)
        self.path = os.path.join(self.tmp.name, "closure_history.json")
        p = mock.patch.object(cf, "HISTORY_FILE", self.path)
        p.start()
        self.addCleanup(p.stop)
        self.now = dt.datetime(2026, 12, 30, 20, 30, tzinfo=UTC)
        cf._state.update(active=True, now=self.now, seen=set(), scopes={"national"}, has_vms=True, has_datex=True)

    def stale(self, days=0):
        t = (self.now - dt.timedelta(days=days)).isoformat(timespec="minutes")
        return {"road": "A282", "hidden_at": t, "last_hidden": t}

    def saved(self, history):
        cf._state["history"] = history
        with contextlib.redirect_stderr(io.StringIO()) as err:
            cf.save()
        self.errors = err.getvalue()
        return cf.load(self.path, None)

    def test_expired_stale_entry_removed_as_first_entry(self):
        out = self.saved({"stale|M25-S4059B|A282": self.stale(15)})
        self.assertEqual(out, {})

    def test_recent_stale_entry_kept_as_first_entry(self):
        h = {"stale|M25-S4059B|A282": self.stale()}
        self.assertEqual(self.saved(h), h)
        cf.save()
        self.assertEqual(cf.load(self.path, None), h)

    def test_stale_retention_uses_its_own_timestamp(self):
        recent, expired = self.stale(14), self.stale(15)
        out = self.saved({
            "a|unrelated": {"gone": None},
            "d|other": {"last_hidden": self.stale()["last_hidden"]},
            "stale|expired|M25": expired,
            "stale|recent|M23": recent,
            "v|other": self.stale(30),
            "stale|after-other|M20": self.stale(20),
        })
        self.assertNotIn("stale|expired|M25", out)
        self.assertNotIn("stale|after-other|M20", out)
        self.assertEqual(out["stale|recent|M23"], recent)
        self.assertEqual(out["v|other"]["gone"], self.now.isoformat(timespec="minutes"))

    def test_missing_stale_timestamp_falls_back_to_hidden_at(self):
        out = self.saved({
            "stale|old|M3": {"hidden_at": self.stale(20)["hidden_at"], "last_hidden": "bad"},
            "stale|new|M3": {"hidden_at": self.stale(1)["hidden_at"]},
            "stale|unknown|M3": {},
        })
        self.assertNotIn("stale|old|M3", out)
        self.assertIn("stale|new|M3", out)
        self.assertIn("stale|unknown|M3", out)

    def test_bad_entries_do_not_stop_other_history_entries(self):
        out = self.saved({
            "d|broken": "not a dictionary",
            "g|bad": {"since": self.now.isoformat()},
            "stale|expired|M25": self.stale(20),
            "v|normal": {"since": self.now.isoformat()},
        })
        self.assertEqual(out["d|broken"], "not a dictionary")
        self.assertEqual(out["g|bad"], {"since": self.now.isoformat()})
        self.assertNotIn("stale|expired|M25", out)
        self.assertEqual(out["v|normal"]["gone"], self.now.isoformat(timespec="minutes"))
        self.assertIn("WARN", self.errors)

    def test_normal_history_grace_period(self):
        ago = lambda minutes: (self.now - dt.timedelta(minutes=minutes)).isoformat(timespec="minutes")
        out = self.saved({
            "v|expired": {"gone": ago(16)},
            "v|grace": {"gone": ago(10)},
            "v|unavailable": {"gone": ago(60)},
            "v|seen": {"since": ago(60)},
            "d|unavailable": {"gone": ago(60)},
        })
        self.assertNotIn("v|expired", out)

        cf._state.update(seen={"v|seen"}, has_vms=False, has_datex=False)
        h = {"v|unavailable": {"gone": ago(60)}, "d|unavailable": {"gone": ago(60)}}
        self.assertEqual(self.saved(h), h)

    def test_logging_failure_does_not_break_stale_filtering(self):
        c = {"src": "NH", "sid": "signs/M25-S4059B", "kind": "lane", "planned": False, "full": True,
             "road": "A282", "start": "2026-12-30T16:22:09+00:00", "reason": "set from roadside signs/signals"}
        cf._state.update(has_vms=True, vms_signs=[], history={"stale|M25-S4059B|A282": "broken"})
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertTrue(cf.hidden(c, self.now))
        self.assertIn("WARN", err.getvalue())

    def test_history_write_failure_is_nonfatal(self):
        cf._state["history"] = {"v|x": {}}
        with mock.patch.object(cf, "open", side_effect=OSError("disk error"), create=True), \
             contextlib.redirect_stderr(io.StringIO()) as err:
            cf.save_safely()
        self.assertIn("WARN", err.getvalue())


if __name__ == "__main__":
    unittest.main()
