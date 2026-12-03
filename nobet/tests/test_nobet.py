"""Tests for nobet.py (design section 5, duty tests; the dead-run step is AJA-4278)."""
import contextlib
import fcntl
import io
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from yardim import COMPANY, NOBET, DutyCase, load


class DutyTests(DutyCase):
    def setUp(self):
        super().setUp()
        self.mod = load("nobet")
        self.called = []

    def run_main(self, argv=(), steps=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.mod.main(list(argv), steps=steps)
        return code, out.getvalue()

    def step(self, name):
        def fn(state):
            self.called.append(name)
        fn.__name__ = name
        return fn

    def write_marker(self, name, until):
        with open(os.path.join(self.havuz, "durum", name), "w") as handle:
            handle.write(str(int(until)))

    def test_recent_duty_does_nothing(self):
        with open(os.path.join(self.durum, "nobet-durum.json"), "w") as handle:
            json.dump({"son": time.time() - 120}, handle)
        code, out = self.run_main(steps=[self.step("a")])
        self.assertEqual(code, 0)
        self.assertEqual(self.called, [])
        self.assertIn("gerek yok", out)

    def test_old_duty_runs(self):
        with open(os.path.join(self.durum, "nobet-durum.json"), "w") as handle:
            json.dump({"son": time.time() - 700}, handle)
        self.run_main(steps=[self.step("a")])
        self.assertEqual(self.called, ["a"])

    def test_held_lock_blocks_second_run(self):
        with open(os.path.join(self.durum, ".kilit"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, out = self.run_main(["--zorla"], steps=[self.step("a")])
        self.assertEqual(code, 0)
        self.assertEqual(self.called, [])
        self.assertIn("Başka bir nöbet", out)

    def test_failing_step_does_not_stop_the_others(self):
        def broken(state):
            raise RuntimeError("bozuk")
        broken.__name__ = "broken"
        code, out = self.run_main(["--zorla"], steps=[broken, self.step("after")])
        self.assertEqual(code, 0)
        self.assertEqual(self.called, ["after"])
        self.assertIn("DİKKAT: broken adımı hata verdi: bozuk", out)
        self.assertIn("bozuk", self.log_text())

    def test_all_accounts_full_prints_warning(self):
        os.environ["NOBET_HESAPLAR"] = "02 03"
        self.write_marker("02.dolu", time.time() + 3600)
        self.write_marker("03.dolu", time.time() + 3600)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.mod.pool_step({})
        self.assertIn("DİKKAT: Bütün Claude hesapları dolu", out.getvalue())

    def test_one_free_account_gives_no_warning(self):
        os.environ["NOBET_HESAPLAR"] = "02 03"
        self.write_marker("02.dolu", time.time() + 3600)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.mod.pool_step({})
        self.assertNotIn("DİKKAT", out.getvalue())
        self.assertIn("Hesap 03 açık", out.getvalue())

    def test_state_and_log_stay_in_durum_dir(self):
        self.run_main(["--zorla"], steps=[self.step("a")])
        self.assertTrue(os.path.exists(os.path.join(self.durum, "nobet-durum.json")))
        self.assertTrue(os.path.exists(os.path.join(self.durum, "nobet.log")))
        for name in ("nobet-durum.json", "nobet.log", ".kilit"):
            self.assertFalse(os.path.exists(os.path.join(NOBET, name)), name)

    def test_release_step_skips_when_opener_is_running(self):
        command = ["pgrep", "-f", "kota_beklemesi_ac.py"]
        with patch.object(self.mod.subprocess, "run",
                          return_value=subprocess.CompletedProcess(command, 0)) as run, \
                patch.object(self.mod, "load") as load_opener:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.mod.release_step({})
        run.assert_called_once_with(command, capture_output=True)
        load_opener.assert_not_called()
        self.assertIn("DİKKAT: Ajan açma adımı atlandı.", out.getvalue())

    def test_pool_can_report_after_more_than_five_seconds(self):
        class DelayedPool:
            def wait(process, timeout=None):
                if timeout is None:
                    return -9
                if timeout < 12:
                    raise subprocess.TimeoutExpired("pool_step", timeout)
                self.mod.pool_step({})
                return 0

            pid = 42
            returncode = None

        out = io.StringIO()
        with patch.dict(os.environ, {"NOBET_HESAPLAR": "02"}), \
                patch.object(self.mod.subprocess, "Popen", return_value=DelayedPool()), \
                patch.object(self.mod.os, "killpg"), contextlib.redirect_stdout(out):
            result = self.mod.run_step("pool_step", time.monotonic() + 60)

        self.assertTrue(result)
        self.assertIn("Hesap 02 açık.", out.getvalue())

    def test_release_step_reports_high_load_without_waiting(self):
        out = io.StringIO()
        pgrep = subprocess.CompletedProcess([], 1)
        with patch.object(self.mod.subprocess, "run", return_value=pgrep), \
                patch.object(self.mod.pc, "load_average", return_value=62), \
                patch.object(self.mod.pc, "load_limit", return_value=36), \
                patch.object(self.mod.pc.time, "sleep") as sleep, \
                patch.object(self.mod, "load") as load_opener, contextlib.redirect_stdout(out):
            self.mod.release_step({})

        self.assertIn("DİKKAT: Ajan açma adımı atlandı. Yük yüksek.", out.getvalue())
        sleep.assert_not_called()
        load_opener.assert_not_called()

    def test_high_load_stops_mutations_and_reports_pool(self):
        self.check_step_timeouts(high_load=True)

    def test_unresponsive_api_leaves_time_for_pool(self):
        self.check_step_timeouts(high_load=False)

    def check_step_timeouts(self, high_load):
        now = 0
        started = []
        killed = []

        class StepProcess:
            def __init__(process, command, **kwargs):
                process.name = command[-1]
                process.pid = len(started) + 1
                process.returncode = None
                started.append(process.name)
                self.assertTrue(kwargs["start_new_session"])

            def wait(process, timeout=None):
                nonlocal now
                if timeout is None:  # Reap the stopped child.
                    return -9

                def stall(seconds):
                    nonlocal now
                    now += min(seconds, deadline - now)
                    if now >= deadline:
                        raise subprocess.TimeoutExpired(process.name, timeout)

                def get(*args, **kwargs):
                    stall(1000)

                deadline = now + timeout
                step = getattr(self.mod, process.name)
                with patch.object(self.mod.pc, "get", side_effect=get), \
                        patch.object(self.mod.pc.time, "sleep", side_effect=stall):
                    step({})
                return 0

        pgrep = subprocess.CompletedProcess([], 1)
        with patch.dict(os.environ, {"NOBET_TOPLAM_SURE": "20", "NOBET_HESAPLAR": "02",
                                     "NOBET_YUK_SINIR": "36"}), \
                patch.object(self.mod.time, "monotonic", side_effect=lambda: now), \
                patch.object(self.mod.pc, "load_average", return_value=99 if high_load else 1), \
                patch.object(self.mod.pc, "post") as post, \
                patch.object(self.mod.pc.time, "sleep"), \
                patch.object(self.mod.subprocess, "run", return_value=pgrep), \
                patch.object(self.mod.subprocess, "Popen", StepProcess), \
                patch("os.killpg", side_effect=lambda pid, sig: killed.append(pid)):
            code, out = self.run_main(["--zorla"])

        self.assertEqual(code, 0)
        self.assertLessEqual(now, 20)
        self.assertEqual(started, [
            "cap_step", "cards_step", "release_step", "dead_run_step", "pool_step",
        ])
        self.assertIn(2, killed)
        if high_load:
            self.assertNotIn(3, killed)
        else:
            self.assertIn(3, killed)
        self.assertNotIn(5, killed)
        post.assert_not_called()
        self.assertIn("DİKKAT: Kart adımı atlandı.", out)
        self.assertIn("Hesap 02 açık.", out)
        self.assertIn("Nöbet bitti.", out)
        if high_load:
            self.assertIn("DİKKAT: Ajan açma adımı atlandı. Yük yüksek.", out)

    def test_sigterm_stops_and_reaps_current_process(self):
        class StepProcess:
            pid = 42
            returncode = None

            def wait(self, timeout=None):
                if timeout is None:
                    self.returncode = -9
                    return self.returncode
                os.kill(os.getpid(), signal.SIGTERM)

        child = StepProcess()
        previous = signal.getsignal(signal.SIGTERM)
        with patch.object(self.mod.subprocess, "Popen", return_value=child) as spawn, \
                patch("os.killpg") as kill_group:
            code, out = self.run_main(["--zorla"])

        self.assertEqual(code, 143)
        kill_group.assert_called_once_with(42, signal.SIGKILL)
        spawn.assert_called_once()
        self.assertEqual(child.returncode, -9)
        self.assertEqual(signal.getsignal(signal.SIGTERM), previous)
        self.assertIn("Nöbet durduruldu.", out)
        self.assertIn("Nöbet bitti.", out)

    def test_finishes_without_background_process(self):
        env = dict(os.environ)
        env.pop("PAPERCLIP_DB_URL", None)
        env.pop("PAPERCLIP_PG_MODULE", None)
        env["NOBET_YUK_SINIR"] = "1000000"
        path = f"/api/companies/{COMPANY}/issues?limit=100&sortField=id&sortDir=asc"
        self.api.get_responses[path] = (200, [])
        agents_path = f"/api/companies/{COMPANY}/agents"
        self.api.get_responses[agents_path] = (200, [])
        live_path = f"/api/companies/{COMPANY}/live-runs"
        self.api.get_responses[live_path] = (200, [])
        env["NOBET_HESAPLAR"] = "02"
        # Isolate the release step in the child. Keep the real leak check below.
        pgrep = os.path.join(self.root, "pgrep")
        with open(pgrep, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n"
                         'if [ "$#" -eq 2 ] && [ "$1" = -f ] && '
                         '[ "$2" = kota_beklemesi_ac.py ]; then exit 1; fi\n'
                         'exit 2\n')
        os.chmod(pgrep, 0o700)
        env["PATH"] = os.pathsep.join([self.root, os.environ.get("PATH", os.defpath)])
        proc = subprocess.run([sys.executable, "-I", os.path.join(NOBET, "nobet.py"), "--zorla"],
                              env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Nöbet bitti.", proc.stdout)
        left = subprocess.run(["pgrep", "-f", self.root], capture_output=True, text=True)
        self.assertEqual(left.stdout.strip(), "")
        self.assertEqual(self.api.requests, [
            {"method": "GET", "path": path},
            {"method": "GET", "path": agents_path},
            {"method": "GET", "path": live_path},
        ])
        self.assertNotIn("DİKKAT: Ölü çalışma", proc.stdout)
        self.assertIn("bekleyen baglanti karti yok", proc.stdout)
        self.assertNotIn("DİKKAT: cards_step", proc.stdout)
        self.assertNotIn("DİKKAT: release_step", proc.stdout)
        self.assertNotIn("bir nedenle açılmış bağlantı kartı var", proc.stdout)


class CapStepTests(DutyCase):
    """The cap step only reads 01.olcum and 01.dolu; it never measures or writes."""

    def setUp(self):
        super().setUp()
        self.mod = load("nobet")
        self.state_dir = os.path.join(self.havuz, "durum")

    def cap(self):
        before = sorted(os.listdir(self.state_dir))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.mod.cap_step({})
        self.assertEqual(sorted(os.listdir(self.state_dir)), before)
        return out.getvalue()

    def write(self, name, text):
        with open(os.path.join(self.state_dir, name), "w") as handle:
            handle.write(text)

    def test_closed_account_is_reported(self):
        self.write("01.dolu", str(int(time.time() + 3600)))
        self.assertIn("kapalı", self.cap())

    def test_measurement_below_cap_is_reported(self):
        self.write("01.olcum", json.dumps({"oran": 0.42, "yenilenme": int(time.time() + 9000)}))
        out = self.cap()
        self.assertIn("yüzde 42", out)
        self.assertNotIn("DİKKAT", out)

    def test_measurement_at_cap_but_open_warns(self):
        self.write("01.olcum", json.dumps({"oran": 0.58, "yenilenme": int(time.time() + 9000)}))
        self.assertIn("DİKKAT", self.cap())

    def test_rejected_but_open_warns(self):
        self.write("01.olcum", json.dumps({"oran": 0.1, "durum": "rejected"}))
        self.assertIn("DİKKAT", self.cap())

    def test_missing_measurement_is_reported(self):
        self.assertIn("ölçüm yok", self.cap())

    def test_broken_measurement_is_reported(self):
        self.write("01.olcum", "bozuk")
        self.assertIn("okunamadı", self.cap())

    def test_cap_step_does_not_load_sinir01(self):
        with open(os.path.join(NOBET, "nobet.py"), encoding="utf-8") as handle:
            self.assertNotIn("sinir01", handle.read())


if __name__ == "__main__":
    unittest.main()
