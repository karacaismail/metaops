"""Tests for the Claude account pool (claude-havuz).

Run: python3 -m unittest discover -s tests
HAVUZ_BIN selects the implementation under test (default: ../claude).
"""
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime, timedelta

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

HERE = os.path.dirname(os.path.abspath(__file__))
HAVUZ = os.environ.get("HAVUZ_BIN", os.path.join(HERE, "..", "claude"))
FAKE = os.path.join(HERE, "sahte_claude.py")
TZ = "Europe/Istanbul"
PAPERCLIP_PARSE = os.environ.get("PAPERCLIP_CLAUDE_PARSE_JS", "")
HEPSI_DOLU_KODU = 75  # AJA-6248: every Claude account is full
HEPSI_DOLU_SOZCUK = "CLAUDE_HAVUZ_HEPSI_DOLU"


class PoolFixture(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="havuz-test-")
        self.dir = os.path.join(self.root, "havuz")
        self.accounts = os.path.join(self.root, "accounts")
        self.tmp = os.path.join(self.root, "tmp")
        os.makedirs(os.path.join(self.dir, "durum"))
        os.makedirs(self.tmp)
        for n in ("02", "03", "04", "05", "06"):
            os.makedirs(os.path.join(self.accounts, n, "projects", "p"))
        self.record = os.path.join(self.root, "record.jsonl")
        self.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": self.root,
            "TMPDIR": self.tmp,
            "TZ": TZ,
            "CLAUDE_HAVUZ_TZ": TZ,
            "CLAUDE_HAVUZ_DIR": self.dir,
            "CLAUDE_GERCEK_BIN": FAKE,
            "CLAUDE_HESAP_KOK": self.accounts,
            "CLAUDE_HAVUZ_HESAPLAR": "02 03 04",
            "MEMORY_HOME": os.path.join(self.root, "bellek-yok"),
            "FAKE_RECORD": self.record,
        }

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    # helpers
    def run_pool(self, *args, scenario="ok", extra=None, timeout=30):
        env = dict(self.env, FAKE_SCENARIO=scenario)
        env.update(extra or {})
        return subprocess.run([HAVUZ, *args], env=env, capture_output=True, text=True, timeout=timeout)

    def records(self):
        if not os.path.exists(self.record):
            return []
        with open(self.record) as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def used_accounts(self):
        return [os.path.basename(r["config_dir"] or "01") for r in self.records()]

    def mark(self, name, seconds=3600):
        with open(os.path.join(self.dir, "durum", name + ".dolu"), "w") as fh:
            fh.write(str(int(time.time()) + seconds))

    def marker(self, name):
        p = os.path.join(self.dir, "durum", name)
        if not os.path.exists(p):
            return None
        with open(p) as fh:
            return int(fh.read().strip())

    def next_clock(self, hour, days=0):
        now = datetime.now(ZoneInfo(TZ))
        t = now.replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=days)
        if days == 0 and t <= now:
            t += timedelta(days=1)
        return t


class Pool(PoolFixture):
    def test_01_all_blocked_emits_claude_style_limit_result(self):
        for n in ("02", "03", "04"):
            self.mark(n)
        p = self.run_pool("--print", "--output-format", "stream-json", "--model", "claude-fable-5-2", "--", "x")
        self.assertNotEqual(p.returncode, 0)
        last = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(last.get("type"), "result")
        self.assertTrue(last.get("is_error"))
        self.assertRegex(last.get("result", ""), r"You've hit your limit · resets \d{1,2}(:\d{2})?(am|pm) \(Europe/Istanbul\)")

    @unittest.skipUnless(PAPERCLIP_PARSE, "Paperclip parse.js path not given")
    def test_02_paperclip_reads_all_blocked_result_as_quota_with_retry_time(self):
        for n in ("02", "03", "04"):
            self.mark(n)
        p = self.run_pool("--print", "--output-format", "stream-json", "--model", "claude-fable-5-2", "--", "x")
        msg = json.loads(p.stdout.strip().splitlines()[-1])["result"]
        js = (
            "import {extractClaudeRetryNotBefore,isClaudeProviderQuotaError} from %s;"
            "const i={parsed:null,stdout:'',stderr:'',errorMessage:process.argv[1]};"
            "const r=extractClaudeRetryNotBefore(i);"
            "console.log(JSON.stringify({q:isClaudeProviderQuotaError(i),r:r?r.toISOString():null}));"
        ) % json.dumps(PAPERCLIP_PARSE)
        out = subprocess.run(["node", "--input-type=module", "-e", js, msg], capture_output=True, text=True)
        res = json.loads(out.stdout)
        self.assertTrue(res["q"])
        self.assertIsNotNone(res["r"])

    def test_03_weekly_limit_marks_until_real_reset(self):
        target = self.next_clock(4, days=2)
        msg = "You've hit your weekly limit · resets %s %d at 4am (Europe/Istanbul)" % (target.strftime("%b"), target.day)
        self.run_pool("--print", "--model", "claude-fable-5-2", scenario="limit:" + msg,
                      extra={"CLAUDE_HAVUZ_HESAPLAR": "02"})
        got = self.marker("02.dolu")
        self.assertIsNotNone(got)
        self.assertLess(abs(got - target.timestamp()), 600)

    def test_04_five_hour_limit_marks_until_clock(self):
        target = self.next_clock(3)
        msg = "You've hit your 5-hour limit · resets 3am (Europe/Istanbul)"
        self.run_pool("--print", "--model", "claude-fable-5-2", scenario="limit:" + msg,
                      extra={"CLAUDE_HAVUZ_HESAPLAR": "02"})
        got = self.marker("02.dolu")
        self.assertIsNotNone(got)
        self.assertLess(abs(got - target.timestamp()), 600)

    def test_05_limit_after_long_run_is_still_marked(self):
        msg = "You've hit your 5-hour limit · resets 3am (Europe/Istanbul)"
        self.run_pool("--print", "--model", "claude-fable-5-2", scenario="limit:" + msg,
                      extra={"CLAUDE_HAVUZ_HESAPLAR": "02", "FAKE_SLEEP": "1.5",
                             "CLAUDE_HAVUZ_SINIR_PENCERE": "1"})
        self.assertIsNotNone(self.marker("02.dolu"))

    def test_06_agent_text_mentioning_limit_does_not_mark(self):
        self.run_pool("--print", "--model", "claude-fable-5-2", scenario="text_mentions_limit",
                      extra={"CLAUDE_HAVUZ_HESAPLAR": "02"})
        self.assertIsNone(self.marker("02.dolu"))
        self.assertFalse([f for f in os.listdir(os.path.join(self.dir, "durum")) if f.startswith("02-")])

    def test_07_auth_failure_skips_account_next_time(self):
        self.run_pool("--print", "--model", "claude-fable-5-2", scenario="auth",
                      extra={"CLAUDE_HAVUZ_HESAPLAR": "02 03"})
        self.run_pool("--print", "--model", "claude-fable-5-2", extra={"CLAUDE_HAVUZ_HESAPLAR": "02 03"})
        self.assertEqual(self.used_accounts(), ["02", "03"])

    def test_08_load_is_spread_across_free_accounts(self):
        for _ in range(6):
            self.run_pool("--print", "--model", "claude-fable-5-2")
        used = self.used_accounts()
        self.assertEqual(sorted(set(used)), ["02", "03", "04"])
        self.assertTrue(all(used.count(a) == 2 for a in ("02", "03", "04")), used)

    def test_09_resume_stays_on_session_account(self):
        open(os.path.join(self.accounts, "04", "projects", "p", "sess-77.jsonl"), "w").close()
        self.run_pool("--print", "--model", "claude-fable-5-2")  # some load elsewhere
        self.run_pool("--print", "--resume", "sess-77", "--model", "claude-fable-5-2")
        self.assertEqual(self.used_accounts()[-1], "04")

    def test_10_account_01_not_used_by_default(self):
        self.mark("02"); self.mark("03"); self.mark("04")
        self.run_pool("--print", "--model", "claude-fable-5-2",
                      extra={"CLAUDE_HAVUZ_SIRA": "01 02 03 04"})
        self.assertNotIn("01", self.used_accounts())

    def test_11_memory_key_not_in_env_and_config_cleaned(self):
        mem = os.path.join(self.root, "bellek")
        os.makedirs(mem)
        with open(os.path.join(mem, "claude-mcp.json"), "w") as fh:
            json.dump({"mcpServers": {"bellek": {"type": "http", "url": "http://127.0.0.1:1/mcp",
                                                 "headers": {"Authorization": "Bearer ${MEMORY_API_KEY}"}}}}, fh)
        with open(os.path.join(mem, "memory.secret.env"), "w") as fh:
            fh.write("MCP_API_KEY=gizli123\n")
        self.run_pool("--print", "--model", "claude-fable-5-2", extra={"MEMORY_HOME": mem})
        rec = self.records()[-1]
        self.assertFalse(rec["memory_key_in_env"])
        self.assertIn("--mcp-config", rec["args"])
        cfg = rec["args"][rec["args"].index("--mcp-config") + 1]
        self.assertFalse(os.path.exists(cfg), "temporary memory config must be removed")

    def test_12_model_fallback_includes_sonnet(self):
        for n in ("02", "03", "04"):
            self.mark(n + "-claude-sonnet-5-5")
        self.run_pool("--print", "--model", "claude-sonnet-5-5")
        args = self.records()[-1]["args"]
        self.assertNotEqual(args[args.index("--model") + 1], "claude-sonnet-5-5")

    def test_13_killed_run_leaves_no_temp_files(self):
        env = dict(self.env, FAKE_SCENARIO="hang")
        p = subprocess.Popen([HAVUZ, "--print", "--model", "claude-fable-5-2"], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        time.sleep(1.5)
        os.killpg(p.pid, signal.SIGTERM)
        p.wait(timeout=10)
        self.assertEqual(os.listdir(self.tmp), [])

    def terminate_after_output(self, scenario, event_count=1, gemini=False, sig=signal.SIGTERM,
                               target="pool", delay=0):
        env = dict(self.env, FAKE_SCENARIO=scenario, CLAUDE_HAVUZ_GEMINI=str(int(gemini)))
        with subprocess.Popen([HAVUZ, "--print"], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, bufsize=0, start_new_session=True) as pool:
            try:
                events = []
                for _ in range(event_count):
                    ready, _, _ = select.select([pool.stdout], [], [], 10)
                    self.assertTrue(ready, "Fake CLI did not emit the expected event")
                    events.append(json.loads(pool.stdout.readline()))
                if delay:
                    time.sleep(delay)
                if target == "group_child_first":
                    # Let the child receive SIGTERM before the wrapper handles it.
                    pool.send_signal(signal.SIGSTOP)
                    try:
                        os.killpg(pool.pid, sig)
                        time.sleep(0.05)
                    finally:
                        pool.send_signal(signal.SIGCONT)
                elif target == "group":
                    os.killpg(pool.pid, sig)
                elif target == "child":
                    os.kill(self.records()[-1]["pid"], sig)
                else:
                    pool.send_signal(sig)
                return events[-1], pool.wait(timeout=10)
            finally:
                if pool.poll() is None:
                    os.killpg(pool.pid, signal.SIGKILL)

    def test_sigterm_after_successful_result_exits_zero(self):
        event, code = self.terminate_after_output("result_then_hang")
        self.assertEqual(event["type"], "result")
        self.assertEqual(code, 0)

    def test_group_sigterm_after_successful_result_exits_zero(self):
        for delay in (0, 0.05):
            for attempt in range(30):
                with self.subTest(delay=delay, attempt=attempt):
                    event, code = self.terminate_after_output(
                        "result_then_hang", target="group", delay=delay
                    )
                    self.assertEqual(event["type"], "result")
                    self.assertEqual(code, 0)

    def test_group_sigterm_when_child_exits_first(self):
        _, code = self.terminate_after_output("result_then_hang", target="group_child_first")
        self.assertEqual(code, 0)

    def test_child_sigterm_uses_result_to_choose_exit_code(self):
        cases = (
            ("result_then_hang", 0),
            ("hang", 143),
            ("error_then_hang", 143),
            ("result_then_init", 143),
        )
        for scenario, expected in cases:
            with self.subTest(scenario=scenario):
                count = 2 if scenario == "result_then_init" else 1
                _, code = self.terminate_after_output(scenario, event_count=count, target="child")
                self.assertEqual(code, expected)

    def test_child_sigterm_publishes_buffered_gemini_result(self):
        pool = self.run_pool("--print", scenario="result_then_sigterm",
                             extra={"CLAUDE_HAVUZ_GEMINI": "1"})
        self.assertEqual(pool.returncode, 0, pool.stderr)
        result = json.loads(pool.stdout.splitlines()[-1])
        self.assertEqual(result["type"], "result")
        self.assertEqual(result["subtype"], "success")
        self.assertFalse(result["is_error"])

    def test_sigterm_before_result_preserves_failure(self):
        event, code = self.terminate_after_output("hang")
        self.assertEqual(event["type"], "system")
        self.assertEqual(code, 143)

    def test_sigterm_after_error_result_preserves_failure(self):
        event, code = self.terminate_after_output("error_then_hang")
        self.assertTrue(event["is_error"])
        self.assertEqual(code, 143)

    def test_sigterm_after_next_turn_starts_preserves_failure(self):
        event, code = self.terminate_after_output("result_then_init", event_count=2)
        self.assertEqual(event["subtype"], "init")
        self.assertEqual(code, 143)

    def test_sigterm_with_gemini_enabled_before_buffered_result_is_written(self):
        event, code = self.terminate_after_output("result_then_waiting", gemini=True)
        self.assertEqual(event, "waiting")
        self.assertEqual(code, 143)

    def test_sigterm_with_gemini_enabled_after_buffered_result_is_written(self):
        # Send SIGTERM at the return boundary so the process cannot exit first.
        script = """
import os
import runpy
import signal
import sys

def stop_before_exit(frame, event, value):
    if event == "return" and frame.f_code.co_name == "main" and frame.f_globals.get("__file__") == pool_path:
        os.kill(os.getpid(), signal.SIGTERM)

pool_path = sys.argv[1]
sys.argv = sys.argv[1:]
sys.setprofile(stop_before_exit)
runpy.run_path(pool_path, run_name="__main__")
"""
        pool = subprocess.run(
            [sys.executable, "-I", "-c", script, os.path.abspath(HAVUZ), "--print"],
            env=dict(self.env, CLAUDE_HAVUZ_GEMINI="1"),
            capture_output=True, text=True, timeout=10,
        )
        event = json.loads(pool.stdout.splitlines()[-1])
        self.assertEqual(event["type"], "result")
        self.assertFalse(event["is_error"])
        self.assertEqual(pool.returncode, 0, pool.stderr)

    def test_sigterm_as_result_becomes_visible(self):
        script = """
import os
import runpy
import signal
import sys

write = os.write

def write_then_signal(fd, data):
    written = write(fd, data)
    if fd == sys.stdout.fileno() and data == b"\\n":
        print("sent SIGTERM", file=sys.stderr, flush=True)
        os.kill(os.getpid(), signal.SIGTERM)
    return written

os.write = write_then_signal
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        for gemini in ("0", "1"):
            with self.subTest(gemini=gemini):
                pool = subprocess.run(
                    [sys.executable, "-I", "-c", script, os.path.abspath(HAVUZ), "--print"],
                    env=dict(self.env, CLAUDE_HAVUZ_GEMINI=gemini),
                    capture_output=True, text=True, timeout=10,
                )
                self.assertIn("sent SIGTERM", pool.stderr)
                self.assertEqual(json.loads(pool.stdout.splitlines()[-1])["type"], "result")
                self.assertEqual(pool.returncode, 0, pool.stderr)

    def test_sigint_after_successful_result_preserves_failure(self):
        event, code = self.terminate_after_output("result_then_hang", sig=signal.SIGINT)
        self.assertEqual(event["type"], "result")
        self.assertEqual(code, 130)

    def test_sigterm_interrupts_blocked_result_output(self):
        env = dict(self.env, FAKE_SCENARIO="large_result_then_hang")
        with subprocess.Popen([HAVUZ, "--print"], env=env, stdout=subprocess.PIPE,
                              start_new_session=True) as pool:
            try:
                ready, _, _ = select.select([pool.stdout], [], [], 10)
                self.assertTrue(ready, "Pool did not start writing the large result")
                pool.terminate()
                self.assertEqual(pool.wait(timeout=10), 143)
            finally:
                if pool.poll() is None:
                    os.killpg(pool.pid, signal.SIGKILL)

    def test_14_version_passthrough_when_all_blocked(self):
        for n in ("02", "03", "04"):
            self.mark(n)
        p = self.run_pool("--version")
        self.assertEqual(p.returncode, 0)
        self.assertIn("Claude Code", p.stdout)

    def test_15_log_is_rotated(self):
        log = os.path.join(self.dir, "havuz.log")
        with open(log, "w") as fh:
            fh.write("x" * (1024 * 1024 + 10))
        self.run_pool("--print", "--model", "claude-fable-5-2")
        self.assertLess(os.path.getsize(log), 1024 * 1024)
        self.assertTrue(os.path.exists(log + ".1"))

    # role-based settings (user decision 29 Nov 2026: agent skills separate from the owner's)
    def write_roles(self, pilot="hepsi"):
        import shutil as _sh
        roles = os.path.join(self.root, "roller.json")
        _sh.copy(os.path.join(HERE, "..", "roller.json"), roles)
        mapping = os.path.join(self.root, "ajan-roller.json")
        with open(mapping, "w") as fh:
            json.dump({"ajan-koord": {"ad": "Team A PO", "grup": "koordinasyon"}}, fh)
        with open(os.path.join(self.dir, "durum", "rol-pilot"), "w") as fh:
            fh.write(pilot)
        return {"CLAUDE_HAVUZ_ROLLER": roles, "CLAUDE_HAVUZ_AJAN_ROLLER": mapping}

    def settings_of_last_run(self):
        args = self.records()[-1]["args"]
        if "--settings" not in args:
            return None
        with open(args[args.index("--settings") + 1]) as fh:
            return json.load(fh)

    def test_16_role_settings_are_passed(self):
        extra = self.write_roles()
        extra["PAPERCLIP_AGENT_ID"] = "ajan-koord"
        self.run_pool("--print", "--model", "claude-fable-5-2", extra=extra)
        st = self.settings_of_last_run()
        self.assertIsNotNone(st)
        self.assertFalse(st["enabledPlugins"]["design@synced"])
        self.assertFalse(st["enabledPlugins"]["finance@synced"])
        self.assertEqual(st["skillOverrides"]["pane"], "off")
        self.assertEqual(st["skillOverrides"]["simplify"], "off")

    def test_17_pilot_limits_role_settings_to_listed_accounts(self):
        extra = self.write_roles(pilot="04")
        extra.update({"PAPERCLIP_AGENT_ID": "ajan-koord", "CLAUDE_HAVUZ_HESAPLAR": "02"})
        self.run_pool("--print", "--model", "claude-fable-5-2", extra=extra)
        self.assertIsNone(self.settings_of_last_run())

    def test_18_unknown_agent_gets_default_group(self):
        extra = self.write_roles()
        extra["PAPERCLIP_AGENT_ID"] = "bilinmeyen"
        self.run_pool("--print", "--model", "claude-fable-5-2", extra=extra)
        st = self.settings_of_last_run()
        self.assertIsNotNone(st)
        self.assertFalse(st["enabledPlugins"]["design@synced"])  # default group: gelistirici
        self.assertNotIn("simplify", st["skillOverrides"])

    # L-2, L-3 and L-4 in record mode (AJA-3235, customer approval 29 Nov 2026)
    def write_limits(self, **degis):
        with open(os.path.join(HERE, "..", "sinirlar.json")) as fh:
            cfg = json.load(fh)
        for kural, alanlar in degis.items():
            cfg["kurallar"][kural.replace("_", "-")].update(alanlar)
        cfg["kontrol_sn"] = 0.1
        yol = os.path.join(self.root, "sinirlar.json")
        with open(yol, "w") as fh:
            json.dump(cfg, fh)
        mapping = os.path.join(self.root, "ajan-roller-sinir.json")
        with open(mapping, "w") as fh:
            json.dump({
                "ajan-dev": {"ad": "Team B Full Stack Developer 2", "grup": "gelistirici"},
                "ajan-qa": {"ad": "Team B QA", "grup": "qa"},
                "ajan-committer": {"ad": "Team B Committer", "grup": "koordinasyon"},
                "ajan-secops": {"ad": "Team SAFe SecOps", "grup": "guvenlik"},
                "ajan-rte": {"ad": "Team SAFe RTE", "grup": "koordinasyon"},
            }, fh)
        return {"CLAUDE_HAVUZ_SINIRLAR": yol, "CLAUDE_HAVUZ_AJAN_ROLLER": mapping}

    def log_text(self):
        try:
            with open(os.path.join(self.dir, "havuz.log")) as fh:
                return fh.read()
        except OSError:
            return ""

    def limit_records(self):
        p = os.path.join(self.dir, "durum", "sinir-kayit.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_19_limits_file_is_single_versioned_and_record_mode(self):
        with open(os.path.join(HERE, "..", "sinirlar.json")) as fh:
            cfg = json.load(fh)
        self.assertIsInstance(cfg.get("surum"), int)
        k = cfg["kurallar"]
        self.assertEqual({k[r]["kip"] for r in ("L-2", "L-3", "L-4")}, {"kayit"})
        self.assertEqual(k["L-2"]["yuk_esigi"], 36)
        self.assertEqual(sorted(k["L-2"]["kapsam"]), ["gelistirici", "qa"])
        self.assertEqual(k["L-2"]["bekleme_payi_dk"], 15)
        self.assertNotIn("sinir_sn", k["L-3"])
        self.assertEqual(k["L-4"]["tavan_dk"], {"koordinasyon": 76, "gemini_koordinasyon": 76, "qa": 90,
                         "gelistirici": 190, "committer": 192})

    def test_20_L2_high_load_records_would_wait_for_developer_and_qa(self):
        extra = self.write_limits()
        for ajan in ("ajan-dev", "ajan-qa"):
            p = self.run_pool("--print", "--model", "claude-fable-5-2",
                              extra=dict(extra, PAPERCLIP_AGENT_ID=ajan, CLAUDE_HAVUZ_YUK_TEST="50"))
            self.assertEqual(p.returncode, 0)
        self.assertEqual(self.log_text().count("L-2 bekletirdim"), 2)
        recs = self.limit_records()
        self.assertEqual([r["rol"] for r in recs], ["gelistirici", "qa"])
        self.assertTrue(all(r["L-2"] == "bekletirdim" and r["yuk_1dk"] == 50 for r in recs))

    def test_21_L2_committer_secops_rte_are_out_of_scope(self):
        extra = self.write_limits()
        for ajan in ("ajan-committer", "ajan-secops", "ajan-rte"):
            self.run_pool("--print", "--model", "claude-fable-5-2",
                          extra=dict(extra, PAPERCLIP_AGENT_ID=ajan, CLAUDE_HAVUZ_YUK_TEST="50"))
        self.assertNotIn("bekletirdim", self.log_text())
        self.assertEqual([r["L-2"] for r in self.limit_records()], ["kapsam_disi"] * 3)

    def test_22_L2_normal_load_records_nothing_to_wait(self):
        extra = self.write_limits()
        self.run_pool("--print", "--model", "claude-fable-5-2",
                      extra=dict(extra, PAPERCLIP_AGENT_ID="ajan-dev", CLAUDE_HAVUZ_YUK_TEST="20"))
        self.assertNotIn("bekletirdim", self.log_text())
        self.assertEqual(self.limit_records()[-1]["L-2"], "gecer")

    def test_23_L3_longest_silence_is_measured(self):
        extra = self.write_limits()
        self.run_pool("--print", "--model", "claude-fable-5-2",
                      extra=dict(extra, PAPERCLIP_AGENT_ID="ajan-dev", FAKE_SLEEP="1.2"))
        rec = self.limit_records()[-1]
        self.assertGreaterEqual(rec["en_uzun_sessizlik_sn"], 1.0)
        self.assertLess(rec["en_uzun_sessizlik_sn"], 10)
        self.assertIn("L-3 en_uzun_sessizlik_sn=", self.log_text())

    def test_24_record_mode_never_waits_or_stops(self):
        extra = self.write_limits(L_4={"tavan_dk": {"gelistirici": 0.01}})
        basla = time.time()
        p = self.run_pool("--print", "--model", "claude-fable-5-2",
                          extra=dict(extra, PAPERCLIP_AGENT_ID="ajan-dev", CLAUDE_HAVUZ_YUK_TEST="99",
                                     FAKE_SLEEP="1.5"))
        sure = time.time() - basla
        self.assertEqual(p.returncode, 0)
        self.assertEqual(json.loads(p.stdout.strip().splitlines()[-1])["result"], "tamam")
        self.assertLess(sure, 10, "record mode must not wait")
        log = self.log_text()
        self.assertIn("L-2 bekletirdim", log)
        self.assertIn("L-4 durdururdum", log)
        rec = self.limit_records()[-1]
        self.assertEqual(rec["L-4"], "durdururdum")
        self.assertGreaterEqual(rec["sure_sn"], 1.5)
        self.assertEqual(rec["kod"], 0)

    def test_25_L4_under_ceiling_records_pass(self):
        extra = self.write_limits()
        self.run_pool("--print", "--model", "claude-fable-5-2", extra=dict(extra, PAPERCLIP_AGENT_ID="ajan-qa"))
        self.assertNotIn("durdururdum", self.log_text())
        self.assertEqual(self.limit_records()[-1]["L-4"], "gecer")

    def test_26_broken_limits_file_does_not_break_the_run(self):
        bad = os.path.join(self.root, "bozuk.json")
        with open(bad, "w") as fh:
            fh.write("{bozuk")
        p = self.run_pool("--print", "--model", "claude-fable-5-2", extra={"CLAUDE_HAVUZ_SINIRLAR": bad})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.limit_records(), [])
        self.assertIn("SINIRLAR OKUNAMADI", self.log_text())

    def test_27_non_object_limits_file_does_not_break_the_run(self):
        for icerik in ("[]", "null", '"x"'):
            bad = os.path.join(self.root, "nesne-degil.json")
            with open(bad, "w") as fh:
                fh.write(icerik)
            p = self.run_pool("--print", "--model", "claude-fable-5-2", extra={"CLAUDE_HAVUZ_SINIRLAR": bad})
            self.assertEqual(p.returncode, 0, icerik)
            self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(self.limit_records(), [])

    def test_28_bad_rule_value_keeps_other_records(self):
        extra = self.write_limits(L_2={"yuk_esigi": "otuz"}, L_4={"tavan_dk": {"gelistirici": "x"}})
        with open(extra["CLAUDE_HAVUZ_SINIRLAR"]) as fh:
            cfg = json.load(fh)
        cfg["kontrol_sn"] = "x"
        with open(extra["CLAUDE_HAVUZ_SINIRLAR"], "w") as fh:
            json.dump(cfg, fh)
        p = self.run_pool("--print", "--model", "claude-fable-5-2",
                          extra=dict(extra, PAPERCLIP_AGENT_ID="ajan-dev", CLAUDE_HAVUZ_YUK_TEST="50"))
        self.assertEqual(p.returncode, 0)
        self.assertNotIn("Traceback", p.stderr)
        rec = self.limit_records()[-1]
        self.assertEqual(rec["L-2"], "ayar_hatali")
        self.assertEqual(rec["L-4"], "ayar_hatali")
        self.assertIn("en_uzun_sessizlik_sn", rec)


class GeminiFallback(PoolFixture):
    def setUp(self):
        super().setUp()
        self.agy_record = Path(self.root, "agy.jsonl")
        self.transitions = Path(self.dir, "gecis.log")
        self.gemini_env = {
            "CLAUDE_HAVUZ_GEMINI": "1",
            "GEMINI_GERCEK_BIN": os.path.join(HERE, "sahte_agy.py"),
            "FAKE_AGY_RECORD": str(self.agy_record),
            "PAPERCLIP_AGENT_ID": "fixture-agent",
            "PAPERCLIP_TASK_ID": "fixture-task",
            "PAPERCLIP_RUN_ID": "fixture-run",
        }
        for n in ("02", "03", "04"):
            self.mark(n)

    def run_gemini(self, *args, extra=None, scenario="ok"):
        env = dict(self.gemini_env, **(extra or {}))
        return self.run_pool("--print", "--output-format", "stream-json",
                             *args, "--", "fixture prompt", extra=env, scenario=scenario)

    def parse(self, output):
        js = """
        import {parseClaudeStreamJson,isClaudeProviderQuotaError,extractClaudeRetryNotBefore,
          isClaudeUnknownSessionError} from %s;
        const stdout = process.argv[1];
        const parsed = parseClaudeStreamJson(stdout);
        const input = {parsed: parsed.resultJson, stdout, stderr:'', errorMessage: parsed.resultJson?.result};
        console.log(JSON.stringify({parsed, quota: isClaudeProviderQuotaError(input),
          retry: extractClaudeRetryNotBefore(input)?.toISOString(),
          unknownSession: isClaudeUnknownSessionError(parsed.resultJson)}));
        """ % json.dumps(PAPERCLIP_PARSE)
        out = subprocess.check_output(["node", "--input-type=module", "-e", js, output], text=True)
        return json.loads(out)

    def two_accounts(self, name):
        home = Path(self.root, "second-home")
        home.mkdir(exist_ok=True)
        Path(self.dir, "agent-map.json").write_text(json.dumps({"fixture-agent": {"ad": name}}))
        return {
            "GEMINI_HAVUZ_HESAPLAR": "g02 g01",
            "GEMINI_HAVUZ_G02_HOME": str(home),
            "CLAUDE_HAVUZ_AJAN_ROLLER": str(Path(self.dir, "agent-map.json")),
            "CLAUDE_HAVUZ_SINIRLAR": str(Path(HERE, "..", "sinirlar.json")),
        }

    def test_two_accounts_retry_in_same_run(self):
        env = self.two_accounts("Team B Oracle")
        run = self.run_gemini(extra=dict(env, FAKE_AGY_QUOTA_HOME=env["GEMINI_HAVUZ_G02_HOME"]))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertGreater(self.marker("gemini-g02.dolu"), time.time())
        attempts = [json.loads(line) for line in self.agy_record.read_text().splitlines()]
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0]["home"], env["GEMINI_HAVUZ_G02_HOME"])
        self.assertNotEqual(attempts[1]["home"], attempts[0]["home"])
        self.assertEqual(sum(json.loads(line).get("subtype") == "init"
                             for line in run.stdout.splitlines()), 1)

    def test_interrupted_gemini_session_resumes_on_original_account(self):
        settings = self.two_accounts("Team B Oracle")
        env = self.env | self.gemini_env | settings | {"FAKE_AGY_SCENARIO": "response-then-hang"}
        args = [HAVUZ, "--print", "--output-format", "stream-json", "--", "fixture prompt"]
        with subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              bufsize=0, start_new_session=True) as pool:
            try:
                for kind in ("system", "assistant"):
                    ready, _, _ = select.select([pool.stdout], [], [], 10)
                    self.assertTrue(ready, "Gemini fixture did not emit " + kind)
                    event = json.loads(pool.stdout.readline())
                    self.assertEqual(event["type"], kind)
                session = event["session_id"]
                pool.terminate()
                self.assertEqual(pool.wait(timeout=10), 128 + signal.SIGTERM)
            finally:
                if pool.poll() is None:
                    os.killpg(pool.pid, signal.SIGKILL)

        record = Path(self.dir, "durum", "gemini-oturumlar", session)
        self.assertTrue(record.is_file(), "Interrupted Gemini session lost its account")
        self.assertEqual(record.read_text(), "g02")
        settings["GEMINI_HAVUZ_HESAPLAR"] = "g01 g02"
        resumed = self.run_gemini("--resume", session, extra=settings)
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        attempt = json.loads(self.agy_record.read_text().splitlines()[-1])
        self.assertEqual(attempt["home"], settings["GEMINI_HAVUZ_G02_HOME"])
        self.assertEqual(attempt["args"][attempt["args"].index("--conversation") + 1], session)

    def test_two_account_role_routing(self):
        for name, open_count, expected in (
            ("Team B Oracle", 3, True), ("Team B PO", 2, True),
            ("Team B Scrum Master", 2, True), ("Team SAFe PM", 2, True),
            ("Team B PO", 3, False), ("Team B Committer", 0, False),
            ("Team SAFe SecOps", 0, False), ("Team B QA", 0, False),
            ("Team B Backend Developer", 0, False), ("Team B Frontend", 0, False),
        ):
            with self.subTest(name=name, open_count=open_count):
                for index, account in enumerate(("02", "03", "04")):
                    self.mark(account, -60 if index < open_count else 3600)
                self.agy_record.unlink(missing_ok=True)
                self.run_gemini(extra=self.two_accounts(name))
                self.assertEqual(self.agy_record.exists(), expected)

    def test_full_gemini_pool_uses_open_claude(self):
        self.mark("02", -60)
        self.mark("gemini-g01")
        self.mark("gemini-g02")
        run = self.run_gemini(extra=self.two_accounts("Team B Oracle"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.used_accounts(), ["02"])
        self.assertFalse(self.agy_record.exists())

    def test_two_accounts_fall_back_to_claude_with_original_stdin(self):
        self.mark("02", -60)
        env = dict(self.env, **self.gemini_env)
        env.update(self.two_accounts("Team B Oracle"), FAKE_AGY_SCENARIO="quota", FAKE_READ_STDIN="1")
        prompt = "Yalıtılmış test girdisi"
        run = subprocess.run([HAVUZ, "--print", "--output-format", "stream-json"],
                             env=env, input=prompt, capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.records()[0]["stdin"], prompt)
        rows = json.loads(Path(self.dir, "durum", "doluluk.json").read_text())["hesaplar"]
        self.assertEqual({(row["hesap"], row["durum"]) for row in rows if row["saglayici"] == "gemini"},
                         {("g01", "dolu"), ("g02", "dolu")})
        self.assertEqual([entry["hesap"] for entry in map(json.loads, self.transitions.read_text().splitlines())],
                         ["g02", "g01", "02"])

    def test_cached_gemini_measurement_skips_account_until_reset(self):
        state = Path(self.dir, "durum", "gemini-g02.olcum")
        state.write_text(json.dumps({"haftalik_kalan": 0.02, "yenilenme": int(time.time()) + 1200}))
        env = self.two_accounts("Team B Oracle")
        run = self.run_gemini(extra=env)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotEqual(json.loads(self.agy_record.read_text())["home"],
                            env["GEMINI_HAVUZ_G02_HOME"])

    def test_acp_wrapper_skips_full_account(self):
        self.mark("gemini-g02")
        env = dict(os.environ, **(self.gemini_env | self.two_accounts("Team B Oracle")))
        env["CLAUDE_HAVUZ_DIR"] = self.dir
        wrapper = Path(HERE, "..", "..", "gemini-havuz", "agy")
        run = subprocess.run([sys.executable, str(wrapper), "acp"], env=env,
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotEqual(json.loads(self.agy_record.read_text())["home"],
                            env["GEMINI_HAVUZ_G02_HOME"])

    def test_claude_limits_do_not_stop_legacy_gemini_fallback(self):
        with open(os.path.join(HERE, "..", "sinirlar.json")) as fh:
            config = json.load(fh)
        config.pop("gemini_yonlendirme")
        config["kontrol_sn"] = 0.1
        config["kurallar"]["L-4"]["tavan_dk"]["gelistirici"] = 0.005
        config["hesaplar"]["01"]["acik_son"] = "2000-01-01T00:00:00+00:00"
        limits = Path(self.dir, "sinirlar.json")
        limits.write_text(json.dumps(config))
        settings = {
            "CLAUDE_HAVUZ_YUK_TEST": "99",
            "CLAUDE_HAVUZ_01": "1",
            "CLAUDE_HAVUZ_HESAPLAR": "01 02 03 04",
            "CLAUDE_HAVUZ_SIRA": "01 02 03 04",
        }

        for scenario, code in (("success", 0), ("quota", 1)):
            with self.subTest(scenario=scenario):
                run = self.run_gemini(extra=dict(settings, FAKE_AGY_SCENARIO=scenario,
                                                 FAKE_AGY_SLEEP="1"))
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                result = json.loads(run.stdout.splitlines()[-1])
                self.assertEqual(result["type"], "result")
                self.assertEqual(result["is_error"], bool(code))
                if scenario == "quota":
                    self.assertRegex(result["result"], r"You've hit your limit")
                else:
                    self.assertEqual(result["result"], "fixture answer")

        self.assertEqual(self.used_accounts(), [])
        self.assertEqual(len(self.agy_record.read_text().splitlines()), 2)
        self.assertFalse(Path(self.dir, "durum", "sinir-kayit.jsonl").exists())

    def test_fallback_runs_fake_agy(self):
        self.assertEqual(self.run_gemini().returncode, 0)
        self.assertTrue(self.agy_record.exists())
        self.assertEqual(self.records(), [])
        self.assertEqual(json.loads(self.agy_record.read_text())["cwd"], os.getcwd())

    def test_fallback_selects_carbon(self):
        self.run_gemini()
        args = json.loads(self.agy_record.read_text())["args"]
        self.assertEqual(args[args.index("--model") + 1], "gemini-4-carbon-high")

    def gemini_doluluk(self):
        with open(Path(self.dir, "durum", "doluluk.json")) as fh:
            return next(row for row in json.load(fh)["hesaplar"] if row["saglayici"] == "gemini")

    def test_gemini_quota_records_its_own_reset(self):
        for account in ("02", "03", "04"):
            self.mark(account, 120)
        run = self.run_gemini(extra={"FAKE_AGY_SCENARIO": "quota"})
        self.assertEqual(run.returncode, 1)
        row = self.gemini_doluluk()
        self.assertEqual(row["durum"], "dolu")
        self.assertAlmostEqual(row["acilis"], time.time() + 600, delta=10)
        self.assertEqual(row["oran_metni"], "ölçüm yok")

    def test_gemini_quota_without_reset_stays_unknown_until_success(self):
        run = self.run_gemini(extra={"FAKE_AGY_SCENARIO": "quota_unknown"})
        self.assertEqual(run.returncode, 1)
        row = self.gemini_doluluk()
        self.assertEqual(row["durum"], "bilinmiyor")
        self.assertIsNone(row["acilis"])
        self.assertEqual(self.run_gemini().returncode, 0)
        self.assertEqual(self.gemini_doluluk()["durum"], "açık")

    def test_gemini_quota_marker_write_failure_preserves_success(self):
        run = self.run_gemini(extra={"FAKE_AGY_SCENARIO": "quota_unknown"})
        self.assertEqual(run.returncode, 1)
        Path(self.dir, "durum", "gemini.dolu.tmp").mkdir()
        run = self.run_gemini()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(json.loads(run.stdout.splitlines()[-1])["is_error"])

    @unittest.skipUnless(PAPERCLIP_PARSE, "Paperclip parse.js path not given")
    def test_success_is_parsed_as_claude(self):
        instructions = Path(self.root, "instructions.md")
        instructions.write_text("fixture instructions")
        run = self.run_gemini("--append-system-prompt-file", str(instructions))
        parsed = self.parse(run.stdout)["parsed"]
        self.assertEqual(run.returncode, 0)
        self.assertFalse(parsed["resultJson"]["is_error"])
        self.assertEqual(parsed["summary"], "fixture answer")
        self.assertEqual(parsed["usage"]["outputTokens"], 3)
        self.assertEqual(parsed["usage"]["inputTokens"], 7)
        self.assertEqual(parsed["usage"]["cachedInputTokens"], 2)
        record = json.loads(self.agy_record.read_text())
        self.assertNotIn("--prompt", record["args"])
        self.assertEqual(record["stdin"], "fixture instructions\n\nfixture prompt")
        self.assertTrue(any(e.get("type") == "assistant" and
                            e["message"]["content"][0]["type"] == "tool_use"
                            for e in map(json.loads, run.stdout.splitlines())))

    def test_mcp_config_is_not_copied_to_provider_settings(self):
        config = Path(self.root, "mcp.json")
        config.write_text(json.dumps({"mcpServers": {"fixture": {"command": "fixture"}}}))
        run = self.run_gemini("--mcp-config", str(config))
        self.assertEqual(run.returncode, 0)
        self.assertIn("cannot load per-run Claude MCP config", run.stderr)
        record = json.loads(self.agy_record.read_text())
        self.assertNotIn(str(config), record["args"])
        self.assertNotIn("--settings", record["args"])

    def test_paperclip_options_start_fallback(self):
        config = Path(self.root, "mcp.json")
        config.write_text(json.dumps({"mcpServers": {"fixture": {"command": "fixture"}}}))
        run = self.run_gemini(
            "--dangerously-skip-permissions", "--max-turns", "300", "--strict-mcp-config",
            "--add-dir", self.root, "--add-dir=" + self.dir, "--resume", "claude-session",
            "--mcp-config", str(config),
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        record = json.loads(self.agy_record.read_text())
        self.assertEqual(record["args"][record["args"].index("--mode") + 1], "auto")
        self.assertNotIn("--dangerously-skip-permissions", record["args"])
        self.assertIn("sandboxed auto mode", run.stderr)
        self.assertEqual(record["tool_permission"], "request-review")
        self.assertIn("--sandbox", record["args"])
        self.assertEqual([record["args"][i + 1] for i, arg in enumerate(record["args"])
                          if arg == "--add-dir"], [self.root, self.dir])
        self.assertEqual(record["mcp_names"], [])
        self.assertEqual(record["settings_mode"], 0o600)
        self.assertFalse(Path(record["settings_path"]).exists())
        self.assertNotIn("claude-session", record["args"])
        self.assertIn("new Gemini session", run.stderr)
        self.assertIn("--max-turns", run.stderr)
        self.assertIn("--strict-mcp-config", run.stderr)

    def test_startup_failure_reports_claude_quota(self):
        for extra in ({"GEMINI_GERCEK_BIN": str(Path(self.root, "missing-agy"))},
                      {"FAKE_AGY_SCENARIO": "startup-error"}):
            with self.subTest(extra=extra):
                run = self.run_gemini(extra=extra)
                self.assertEqual(run.returncode, 1)
                self.assertRegex(json.loads(run.stdout.splitlines()[-1])["result"],
                                 r"hit your limit · resets .+ \(Europe/Istanbul\)")
                if PAPERCLIP_PARSE:
                    parsed = self.parse(run.stdout)
                    self.assertTrue(parsed["quota"])
                    self.assertIsNotNone(parsed["retry"])

    def test_enabled_fallback_keeps_gemini_code_and_writes_state_file(self):
        # "Bütün hesaplar dolu çıkışı", item 5: Gemini still runs; its code is the exit code.
        ok = self.run_gemini()
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertTrue(self.agy_record.exists())
        self.assertGreater(self.marker("hepsi-dolu") or 0, time.time())
        self.assertIn("CLAUDE_HAVUZ_HEPSI_DOLU en_erken=%d" % self.marker("hepsi-dolu"), ok.stderr)
        bozuk = self.run_gemini("--allowedTools", "Read")
        self.assertEqual(bozuk.returncode, 1, "a failed Gemini start keeps its own code, not 75")

    def test_disabled_fallback_keeps_claude_quota(self):
        run = self.run_gemini(extra={"CLAUDE_HAVUZ_GEMINI": "0"})
        self.assertEqual(run.returncode, HEPSI_DOLU_KODU)
        self.assertFalse(self.agy_record.exists())
        self.assertIn("hit your limit", json.loads(run.stdout.splitlines()[-1])["result"])

    def test_unsupported_tool_permissions_stop_before_running_agy(self):
        for args in (
            ("--allowedTools", "Read"),
            ("--disallowedTools=Bash",),
            ("--permission-mode", "plan"),
            ("--tools=",),
            ("--model", "--tools="),
        ):
            with self.subTest(args=args):
                run = self.run_gemini(*args)
                self.assertEqual(run.returncode, 1)
                self.assertFalse(self.agy_record.exists())

    def test_fresh_gemini_run_receives_instructions_and_handoff(self):
        instructions = Path(self.root, "instructions.md")
        instructions.write_text("fixture agent instructions")
        run = self.run_gemini("--append-system-prompt-file", str(instructions),
                              "--append-system-prompt=fixture previous work")
        self.assertEqual(run.returncode, 0)
        record = json.loads(self.agy_record.read_text())
        self.assertEqual(record["stdin"],
                         "fixture agent instructions\n\nfixture previous work\n\nfixture prompt")

    def test_gemini_resume_uses_gemini_conversation_when_claude_is_full(self):
        run = self.run_gemini()
        session = json.loads(run.stdout.splitlines()[-1])["session_id"]
        resumed = self.run_gemini("--resume=" + session)
        self.assertEqual(resumed.returncode, 0)
        args = json.loads(self.agy_record.read_text().splitlines()[-1])["args"]
        self.assertEqual(args[args.index("--conversation") + 1], session)

    def test_zero_exit_with_provider_error_fails(self):
        run = self.run_gemini(extra={"FAKE_AGY_SCENARIO": "error"})
        self.assertEqual(run.returncode, 1)
        self.assertIn("fixture failure", json.loads(run.stdout.splitlines()[-1])["result"])

    @unittest.skipUnless(PAPERCLIP_PARSE, "Paperclip parse.js path not given")
    def test_gemini_quota_uses_earliest_reset(self):
        run = self.run_gemini(extra={"FAKE_AGY_SCENARIO": "quota"})
        self.assertTrue(self.agy_record.exists())
        self.assertEqual(run.returncode, 1)
        parsed = self.parse(run.stdout)
        self.assertTrue(parsed["quota"])
        retry = datetime.fromisoformat(parsed["retry"].replace("Z", "+00:00"))
        self.assertLess(abs(retry.timestamp() - time.time() - 600), 90)

    @unittest.skipUnless(PAPERCLIP_PARSE, "Paperclip parse.js path not given")
    def test_mid_run_claude_limit_is_normalized(self):
        self.mark("02", -1)
        run = self.run_gemini(scenario="limit:You've hit your 5-hour limit · resets 3am (Europe/Istanbul)")
        results = [event for event in map(json.loads, run.stdout.splitlines()) if event["type"] == "result"]
        self.assertEqual(len(results), 1)
        self.assertRegex(results[0]["result"], r"hit your limit")
        parsed = self.parse(run.stdout)
        self.assertTrue(parsed["quota"])
        self.assertIsNotNone(parsed["retry"])

    def test_next_run_returns_to_available_claude(self):
        self.assertEqual(self.run_gemini().returncode, 0)
        self.mark("02", -1)
        self.assertEqual(self.run_gemini().returncode, 0)
        self.assertEqual(self.used_accounts(), ["02"])
        self.assertEqual(len(self.agy_record.read_text().splitlines()), 1)

    def test_gemini_resume_does_not_start_fresh_in_claude(self):
        run = self.run_gemini()
        session = json.loads(run.stdout.splitlines()[-1])["session_id"]
        self.mark("02", -1)
        resumed = self.run_gemini("--resume=" + session)
        self.assertEqual(resumed.returncode, 1)
        self.assertEqual(self.records(), [])
        self.assertEqual(len(self.agy_record.read_text().splitlines()), 1)

    @unittest.skipUnless(PAPERCLIP_PARSE, "Paperclip parse.js path not given")
    def test_paperclip_recognizes_gemini_resume_error(self):
        run = self.run_gemini()
        self.assertEqual(run.returncode, 0)
        session = json.loads(run.stdout.splitlines()[-1])["session_id"]
        self.mark("03", -1)

        for enabled in ("1", "0"):
            with self.subTest(gemini_enabled=enabled):
                resumed = self.run_gemini("--resume", session, extra={"CLAUDE_HAVUZ_GEMINI": enabled})
                self.assertEqual(resumed.returncode, 1)
                parsed = self.parse(resumed.stdout)
                self.assertTrue(parsed["unknownSession"], resumed.stdout)
                self.assertFalse(parsed["quota"])

        self.assertEqual(self.records(), [])
        self.assertEqual(len(self.agy_record.read_text().splitlines()), 1)
        fresh = self.run_gemini(extra={"CLAUDE_HAVUZ_GEMINI": "0"})
        self.assertEqual(fresh.returncode, 0)
        self.assertEqual(self.used_accounts(), ["03"])

    def test_only_changes_are_logged(self):
        self.run_gemini()
        self.run_gemini()
        self.mark("03", -1)
        self.run_gemini()
        entries = [json.loads(line) for line in self.transitions.read_text().splitlines()]
        self.assertEqual([e["yon"] for e in entries], ["claude>gemini", "gemini>claude"])
        self.assertEqual(entries[0]["ajan_id"], "fixture-agent")
        self.assertEqual(entries[0]["is_id"], "fixture-task")
        self.assertEqual(entries[0]["calisma_id"], "fixture-run")
        self.assertTrue(entries[0]["neden"])
        self.assertIsNotNone(datetime.fromisoformat(entries[0]["zaman"]).utcoffset())

    def test_transition_does_not_log_credentials(self):
        fake_token = "fixture-" + "not-a-real-token"
        self.run_gemini(extra={"PAPERCLIP_API_KEY": fake_token})
        self.assertNotIn(fake_token, self.transitions.read_text())

    def test_concurrent_runs_log_one_transition(self):
        with ThreadPoolExecutor(max_workers=2) as executor:
            runs = list(executor.map(lambda _: self.run_gemini(), range(2)))
        self.assertEqual([r.returncode for r in runs], [0, 0])
        self.assertEqual(len(self.transitions.read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()


class HesapSiniri(PoolFixture):
    """L-5: weekly limit of the owner's account 01 (AJA-4298, design AJA-4267 sections 1, 2 and 5)."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".claude", "projects", "p"))
        self.reset = int(time.time()) + 2 * 86400

    def config(self, hesap=None, ham=None):
        with open(os.path.join(HERE, "..", "sinirlar.json")) as fh:
            cfg = json.load(fh)
        varsayilan = {"sahip": True, "haftalik_sinir": 0.58,
                      "acik_son": (datetime.now(ZoneInfo(TZ)) + timedelta(days=1)).isoformat(timespec="seconds"),
                      "olcumsuz_kapat": 3}
        varsayilan.update(hesap or {})
        cfg["hesaplar"] = {"01": varsayilan}
        yol = os.path.join(self.root, "sinirlar-l5.json")
        with open(yol, "w") as fh:
            fh.write(ham if ham is not None else json.dumps(cfg))
        return {"CLAUDE_HAVUZ_SINIRLAR": yol, "CLAUDE_HAVUZ_01": "1",
                "CLAUDE_HAVUZ_HESAPLAR": "01 02", "CLAUDE_HAVUZ_SIRA": "01 02"}

    def run01(self, extra, oran=None, durum="allowed", scenario="ok"):
        ek = dict(extra)
        if oran is not None:
            ek.update(FAKE_RATE=str(oran), FAKE_RATE_RESET=str(self.reset), FAKE_RATE_STATUS=durum)
        return self.run_pool("--print", "--output-format", "stream-json", "--verbose",
                             "--model", "claude-fable-5-2", "--", "x", scenario=scenario, extra=ek)

    def olcum(self, n="01"):
        p = os.path.join(self.dir, "durum", n + ".olcum")
        if not os.path.exists(p):
            return None
        with open(p) as fh:
            return json.load(fh)

    def test_l5_repo_limits_file_is_version_2_with_owner_account(self):
        with open(os.path.join(HERE, "..", "sinirlar.json")) as fh:
            cfg = json.load(fh)
        self.assertEqual(cfg["surum"], 2)
        h = cfg["hesaplar"]["01"]
        self.assertIs(h["sahip"], True)
        self.assertEqual(h["haftalik_sinir"], 0.58)
        self.assertEqual(h["olcumsuz_kapat"], 3)
        self.assertIsNotNone(datetime.fromisoformat(h["acik_son"]).tzinfo)

    def test_l5_01_below_limit_stays_open(self):
        extra = self.config()
        p = self.run01(extra, oran=0.57)
        self.assertEqual(p.returncode, 0)
        self.assertIsNone(self.marker("01.dolu"))
        self.assertEqual(self.olcum()["oran"], 0.57)
        self.assertEqual(self.olcum()["yenilenme"], self.reset)
        self.run01(dict(extra, CLAUDE_HAVUZ_HESAPLAR="01"), oran=0.57)
        self.assertEqual(self.used_accounts(), ["01", "01"])

    def test_l5_02_at_limit_marks_until_reset_plus_five_minutes(self):
        extra = self.config()
        p = self.run01(extra, oran=0.58)
        self.assertEqual(p.returncode, 0, "the running job is not stopped")
        self.assertEqual(json.loads(p.stdout.strip().splitlines()[-1])["result"], "tamam")
        self.assertEqual(self.marker("01.dolu"), self.reset + 300)
        self.run01(extra)
        self.assertEqual(self.used_accounts(), ["01", "02"])

    def test_l5_03_rejected_closes_even_at_low_ratio(self):
        extra = self.config()
        self.run01(extra, oran=0.10, durum="rejected")
        self.assertEqual(self.marker("01.dolu"), self.reset + 300)

    def test_l5_04_without_env_01_is_not_selected(self):
        extra = self.config()
        extra.pop("CLAUDE_HAVUZ_01")
        self.run01(extra)
        self.assertEqual(self.used_accounts(), ["02"])

    def test_l5_05_broken_config_skips_01_but_not_others(self):
        for ham in ("{bozuk", "[]", json.dumps({"surum": 2, "kurallar": {}, "hesaplar": {"01": {"haftalik_sinir": 0.58}}})):
            extra = self.config(ham=ham)
            p = self.run01(extra)
            self.assertEqual(p.returncode, 0, ham)
            self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(self.used_accounts(), ["02", "02", "02"])

    def test_l5_05b_missing_01_entry_skips_01(self):
        extra = self.config()
        with open(extra["CLAUDE_HAVUZ_SINIRLAR"]) as fh:
            cfg = json.load(fh)
        del cfg["hesaplar"]["01"]
        with open(extra["CLAUDE_HAVUZ_SINIRLAR"], "w") as fh:
            json.dump(cfg, fh)
        self.run01(extra)
        self.assertEqual(self.used_accounts(), ["02"])

    def test_l5_06_past_open_until_skips_01_without_marker(self):
        gecmis = (datetime.now(ZoneInfo(TZ)) - timedelta(minutes=1)).isoformat(timespec="seconds")
        extra = self.config({"acik_son": gecmis})
        self.run01(extra)
        self.assertIsNone(self.marker("01.dolu"))
        self.assertEqual(self.used_accounts(), ["02"])
        extra["CLAUDE_HAVUZ_HESAPLAR"] = "01"
        p = self.run01(extra)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.used_accounts(), ["02"])

    def test_l5_06b_measurement_at_limit_skips_01_before_selection(self):
        extra = self.config()
        with open(os.path.join(self.dir, "durum", "01.olcum"), "w") as fh:
            json.dump({"oran": 0.6, "yenilenme": self.reset, "durum": "allowed"}, fh)
        self.run01(extra)
        self.assertEqual(self.used_accounts(), ["02"])

    def test_l5_07_pool_never_removes_or_shortens_markers(self):
        extra = self.config()
        durum = os.path.join(self.dir, "durum")
        uzak = int(time.time()) + 10 * 86400
        with open(os.path.join(durum, "03.dolu"), "w") as fh:
            fh.write(str(int(time.time()) - 60))  # expired marker stays as it is
        with open(os.path.join(durum, "04-claude-fable-5-2.dolu"), "w") as fh:
            fh.write(str(uzak))
        # Another run marks 01 far ahead while this run is still going.
        ek = dict(extra, FAKE_DOLU_WRITE="%s=%d" % (os.path.join(durum, "01.dolu"), uzak))
        self.run01(ek, oran=0.9)
        self.assertEqual(self.marker("01.dolu"), uzak)
        # A limit result with an earlier reset must not shorten 02's marker either.
        with open(os.path.join(durum, "02.dolu"), "w") as fh:
            fh.write(str(int(time.time()) - 1))
        msg = "You've hit your 5-hour limit · resets 3am (Europe/Istanbul)"
        ek = dict(extra, CLAUDE_HAVUZ_HESAPLAR="02",
                  FAKE_DOLU_WRITE="%s=%d" % (os.path.join(durum, "02.dolu"), uzak))
        self.run01(ek, scenario="limit:" + msg)
        self.assertEqual(self.marker("02.dolu"), uzak)
        for _ in range(4):
            self.run01(extra)
        self.assertEqual(sorted(f for f in os.listdir(durum) if f.endswith(".dolu")),
                         ["01.dolu", "02.dolu", "03.dolu", "04-claude-fable-5-2.dolu"])
        self.assertLess(self.marker("03.dolu"), time.time())
        self.assertEqual(self.marker("04-claude-fable-5-2.dolu"), uzak)

    def test_l5_08_three_runs_without_measurement_close_01(self):
        acik_son = datetime.now(ZoneInfo(TZ)).replace(microsecond=0) + timedelta(hours=20)
        extra = self.config({"acik_son": acik_son.isoformat()})
        extra["CLAUDE_HAVUZ_HESAPLAR"] = "01"
        for i in range(3):
            self.assertIsNone(self.marker("01.dolu"), i)
            self.run01(extra)
        self.assertEqual(self.marker("01.dolu"), int(acik_son.timestamp()))
        p = self.run01(extra)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.used_accounts(), ["01", "01", "01"])

    def test_l5_08b_measurement_resets_the_missing_count(self):
        extra = self.config()
        extra["CLAUDE_HAVUZ_HESAPLAR"] = "01"
        self.run01(extra)
        self.run01(extra)
        self.run01(extra, oran=0.2)
        self.run01(extra)
        self.run01(extra)
        self.assertIsNone(self.marker("01.dolu"))

    def test_l5_other_accounts_without_limit_behave_as_today(self):
        extra = self.config()
        extra.update(CLAUDE_HAVUZ_HESAPLAR="02", CLAUDE_HAVUZ_SIRA="02")
        for _ in range(4):
            p = self.run01(extra, oran=0.99)
            self.assertEqual(p.returncode, 0)
        self.assertIsNone(self.marker("02.dolu"))
        self.assertEqual(self.olcum("02")["oran"], 0.99)
        self.assertEqual(self.used_accounts(), ["02"] * 4)


class EnErkenAcilis(PoolFixture):
    """Earliest reopening time in every mode (AJA-4435, design AJA-4267 section 3, pool tests 9-11)."""

    LIMIT_5H = "You've hit your 5-hour limit · resets 3am (Europe/Istanbul)"
    SAAT_RE = r"resets (\d{1,2})(?::(\d{2}))?(am|pm) \(Europe/Istanbul\)"

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".claude", "projects", "p"))

    def run_off(self, scenario="ok", extra=None):
        ek = {"CLAUDE_HAVUZ_GEMINI": "0"}
        ek.update(extra or {})
        return self.run_pool("--print", "--output-format", "stream-json", "--verbose",
                             "--model", "claude-fable-5-2", "--", "x", scenario=scenario, extra=ek)

    def results(self, stdout):
        out = []
        for line in stdout.splitlines():
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict) and o.get("type") == "result":
                out.append(o)
        return out

    def weekly_limit_far(self):
        target = self.next_clock(4, days=3)
        return "You've hit your weekly limit · resets %s %d at 4am (Europe/Istanbul)" % (
            target.strftime("%b"), target.day)

    def assert_clock(self, metin, epoch):
        """The reset clock in the text names the minute of epoch (one minute of slack)."""
        import re
        m = re.search(self.SAAT_RE, metin)
        self.assertIsNotNone(m, metin)
        saat = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        dakika = int(m.group(2) or 0)
        beklenen = datetime.fromtimestamp(epoch, ZoneInfo(TZ))
        adaylar = [beklenen + timedelta(minutes=d) for d in (-1, 0, 1)]
        self.assertIn((saat, dakika), [(a.hour, a.minute) for a in adaylar], metin)

    def config_01(self, acik_son):
        with open(os.path.join(HERE, "..", "sinirlar.json")) as fh:
            cfg = json.load(fh)
        cfg["hesaplar"] = {"01": {"sahip": True, "haftalik_sinir": 0.58,
                                  "acik_son": acik_son.isoformat(timespec="seconds"), "olcumsuz_kapat": 3}}
        yol = os.path.join(self.root, "sinirlar-l5.json")
        with open(yol, "w") as fh:
            json.dump(cfg, fh)
        return {"CLAUDE_HAVUZ_SINIRLAR": yol, "CLAUDE_HAVUZ_01": "1"}

    def test_09_gemini_off_one_full_other_free_switches_in_the_same_run(self):
        # AJA-6248 replaced the one-minute retry: the pool moves to the free account itself.
        p = self.run_off("limit:" + self.LIMIT_5H, {"CLAUDE_HAVUZ_HESAPLAR": "02 03", "CLAUDE_HAVUZ_SIRA": "02 03",
                                                    "FAKE_DOLU_HESAPLAR": "02"})
        self.assertEqual(self.used_accounts(), ["02", "03"])
        self.assertEqual(p.returncode, 0)
        self.assertIsNotNone(self.marker("02.dolu"), "the full account is still marked")
        res = self.results(p.stdout)
        self.assertEqual(len(res), 1, p.stdout)
        self.assertFalse(res[0]["is_error"])

    def test_10_gemini_off_all_full_uses_earliest_reopening(self):
        self.mark("03", 2 * 3600)
        acilis_03 = self.marker("03.dolu")
        p = self.run_off("limit:" + self.weekly_limit_far(),
                         {"CLAUDE_HAVUZ_HESAPLAR": "02 03", "CLAUDE_HAVUZ_SIRA": "02 03"})
        self.assertEqual(self.used_accounts(), ["02"])
        self.assertEqual(p.returncode, HEPSI_DOLU_KODU)
        self.assertGreater(self.marker("02.dolu"), acilis_03)
        res = self.results(p.stdout)
        self.assertEqual(len(res), 1, p.stdout)
        self.assert_clock(res[0]["result"], acilis_03)

    def test_10b_closed_owner_account_is_not_counted(self):
        # 01 is closed: "acik_son" passed. It has no marker, so it must not look free.
        gecmis = datetime.now(ZoneInfo(TZ)) - timedelta(minutes=1)
        extra = self.config_01(gecmis)
        extra.update(CLAUDE_HAVUZ_HESAPLAR="01 02 03", CLAUDE_HAVUZ_SIRA="02 03 01")
        self.mark("03", 2 * 3600)
        acilis_03 = self.marker("03.dolu")
        p = self.run_off("limit:" + self.weekly_limit_far(), extra)
        self.assertEqual(self.used_accounts(), ["02"])
        res = self.results(p.stdout)
        self.assertEqual(len(res), 1, p.stdout)
        self.assert_clock(res[0]["result"], acilis_03)

    def test_10c_owner_account_at_measured_limit_is_not_counted_as_free(self):
        # 01 is open but its last measurement reached the limit (race: no marker yet).
        extra = self.config_01(datetime.now(ZoneInfo(TZ)) + timedelta(days=1))
        extra.update(CLAUDE_HAVUZ_HESAPLAR="01 02 03", CLAUDE_HAVUZ_SIRA="02 03 01")
        yenilenme = int(time.time()) + 5 * 3600
        with open(os.path.join(self.dir, "durum", "01.olcum"), "w") as fh:
            json.dump({"oran": 0.6, "yenilenme": yenilenme, "durum": "allowed"}, fh)
        self.mark("03", 2 * 3600)
        acilis_03 = self.marker("03.dolu")
        p = self.run_off("limit:" + self.weekly_limit_far(), extra)
        self.assertEqual(self.used_accounts(), ["02"])
        res = self.results(p.stdout)
        self.assertEqual(len(res), 1, p.stdout)
        self.assert_clock(res[0]["result"], acilis_03)

    def test_11_gemini_off_success_output_and_exit_code_unchanged(self):
        p = self.run_off("ok")
        self.assertEqual(p.returncode, 0)
        lines = [json.loads(line) for line in p.stdout.splitlines() if line.strip()]
        self.assertEqual(lines, [
            {"type": "system", "subtype": "init", "session_id": "s1"},
            {"type": "result", "subtype": "success", "is_error": False, "result": "tamam"},
        ])

    def test_11b_gemini_off_other_errors_pass_through_unchanged(self):
        p = self.run_off("auth")
        self.assertEqual(p.returncode, 1)
        res = self.results(p.stdout)
        self.assertEqual(res, [{"type": "result", "subtype": "success", "is_error": True,
                                "result": "Invalid API key · Please run /login"}])


class AyniCalismadaGecis(PoolFixture):
    """AJA-6248: on a limit the pool moves to the next free Claude account in the same run."""

    LIMIT_5H = "You've hit your 5-hour limit · resets 3am (Europe/Istanbul)"
    ISTEM = "Gorevi yap: AJA-6248"

    def calistir(self, scenario, hesaplar="02 03", dolu="02", extra=None):
        env = dict(self.env, FAKE_SCENARIO=scenario, CLAUDE_HAVUZ_GEMINI="0", CLAUDE_HAVUZ_HESAPLAR=hesaplar,
                   CLAUDE_HAVUZ_SIRA=hesaplar, FAKE_DOLU_HESAPLAR=dolu, FAKE_READ_STDIN="1")
        env.update(extra or {})
        return subprocess.run([HAVUZ, "--print", "-", "--output-format", "stream-json", "--verbose",
                               "--model", "claude-fable-5-2"], env=env, input=self.ISTEM,
                              capture_output=True, text=True, timeout=30)

    def olaylar(self, stdout):
        return [json.loads(line) for line in stdout.splitlines() if line.strip()]

    def assert_gecti(self, p):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.used_accounts(), ["02", "03"])
        olaylar = self.olaylar(p.stdout)
        self.assertNotRegex(p.stdout, r"hit your", "no quota text reaches Paperclip")
        self.assertEqual([o for o in olaylar if o["type"] == "result"],
                         [{"type": "result", "subtype": "success", "is_error": False, "result": "tamam"}])
        inits = [o for o in olaylar if o["type"] == "system"]
        self.assertEqual(inits[-1]["session_id"], "s-03", "Paperclip reads the last init: the new account's session")
        self.assertEqual([r["stdin"] for r in self.records()], [self.ISTEM, self.ISTEM],
                         "the prompt reaches the second account too")

    def test_01_full_account_switches_to_next_in_the_same_run(self):
        p = self.calistir("limit:" + self.LIMIT_5H)
        self.assert_gecti(p)
        self.assertIsNotNone(self.marker("02.dolu"))
        self.assertIn("hesap=02 DOLU", Path(self.dir, "havuz.log").read_text())

    def test_02_synthetic_assistant_limit_message_also_switches(self):
        self.assert_gecti(self.calistir("limit_synthetic:" + self.LIMIT_5H))

    def test_03_model_limit_switches_too(self):
        p = self.calistir("limit:You've hit your fable limit · resets 3am (Europe/Istanbul)")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertNotRegex(p.stdout, r"hit your")
        self.assertIsNotNone(self.marker("02-claude-fable-5-2.dolu"))

    @unittest.skipUnless(PAPERCLIP_PARSE, "Paperclip parse.js path not given")
    def test_04_paperclip_sees_no_quota_result(self):
        p = self.calistir("limit:" + self.LIMIT_5H)
        js = (
            "import {isClaudeProviderQuotaError,parseClaudeStreamJson} from %s;"
            "const s=process.argv[1];const p=parseClaudeStreamJson(s);"
            "console.log(JSON.stringify({q:isClaudeProviderQuotaError({parsed:p.resultJson,stdout:s,stderr:'',"
            "errorMessage:null})}));"
        ) % json.dumps(PAPERCLIP_PARSE)
        out = subprocess.run(["node", "--input-type=module", "-e", js, p.stdout], capture_output=True, text=True)
        self.assertFalse(json.loads(out.stdout)["q"], out.stderr)

    def test_05_returns_to_own_account_when_it_reopens(self):
        self.assert_gecti(self.calistir("limit:" + self.LIMIT_5H))
        self.mark("02", -1)  # the full account reopened
        p = self.calistir("ok", dolu="")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.used_accounts()[-1], "02")

    def test_06_all_full_exits_with_distinct_code_and_quota_result(self):
        p = self.calistir("limit:" + self.LIMIT_5H, dolu="02 03")
        self.assertEqual(p.returncode, HEPSI_DOLU_KODU, p.stdout + p.stderr)
        self.assertEqual(self.used_accounts(), ["02", "03"])
        self.assertIsNotNone(self.marker("02.dolu"))
        self.assertIsNotNone(self.marker("03.dolu"))
        sonuclar = [o for o in self.olaylar(p.stdout) if o["type"] == "result"]
        self.assertEqual(len(sonuclar), 1, p.stdout)
        self.assertRegex(sonuclar[0]["result"], r"You've hit your limit · resets")

    def test_07_all_full_before_start_uses_the_same_code(self):
        for n in ("02", "03"):
            self.mark(n)
        p = self.calistir("ok", dolu="")
        self.assertEqual(p.returncode, HEPSI_DOLU_KODU)
        self.assertEqual(self.records(), [])

    def test_08_exit_code_is_documented_in_the_header(self):
        with open(HAVUZ) as fh:
            bas = fh.read().split('"""')[1]
        self.assertRegex(bas, r"\b%d\b" % HEPSI_DOLU_KODU)
        self.assertIn(HEPSI_DOLU_SOZCUK, bas)
        self.assertIn("durum/hepsi-dolu", bas)

    def test_09_limit_after_real_output_is_not_replayed(self):
        # Work already reached Paperclip, so the pool does not start it again elsewhere.
        p = self.calistir("limit_after_work:" + self.LIMIT_5H)
        self.assertEqual(self.used_accounts(), ["02"])
        self.assertEqual(p.returncode, 1)
        self.assertIn("Dosyayi okuyorum.", p.stdout)
        self.assertIsNotNone(self.marker("02.dolu"))

    def test_10_other_errors_do_not_switch(self):
        p = self.calistir("auth", dolu="")
        self.assertEqual(self.used_accounts(), ["02"])
        self.assertEqual(p.returncode, 1)

    # "Bütün hesaplar dolu çıkışı", items 2, 3 and 6.
    def hepsi_dolu_satiri(self, stderr):
        satirlar = [l for l in stderr.splitlines() if l.startswith(HEPSI_DOLU_SOZCUK)]
        self.assertEqual(len(satirlar), 1, stderr)
        m = re.fullmatch(HEPSI_DOLU_SOZCUK + r" en_erken=(\d+)", satirlar[0])
        self.assertIsNotNone(m, satirlar[0])
        return int(m.group(1))

    def test_11_all_full_before_start_writes_one_stderr_line(self):
        self.mark("02", 3600)
        self.mark("03", 7200)
        p = self.calistir("ok", dolu="")
        en_erken = self.hepsi_dolu_satiri(p.stderr)
        self.assertEqual(en_erken, self.marker("02.dolu"))
        self.assertGreater(en_erken, time.time())

    def test_12_all_full_before_start_writes_the_state_file(self):
        self.mark("02", 3600)
        self.mark("03", 7200)
        p = self.calistir("ok", dolu="")
        self.assertEqual(self.marker("hepsi-dolu"), self.hepsi_dolu_satiri(p.stderr))
        self.assertEqual(os.listdir(os.path.join(self.dir, "durum")).count("hepsi-dolu.tmp"), 0)

    def test_13_state_file_is_never_shortened_or_removed(self):
        uzak = int(time.time()) + 9 * 86400
        with open(os.path.join(self.dir, "durum", "hepsi-dolu"), "w") as fh:
            fh.write(str(uzak))
        self.mark("02")
        self.mark("03")
        self.calistir("ok", dolu="")
        self.assertEqual(self.marker("hepsi-dolu"), uzak)
        for n in ("02", "03"):
            os.remove(os.path.join(self.dir, "durum", n + ".dolu"))
        p = self.calistir("ok", dolu="")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.marker("hepsi-dolu"), uzak, "a free run leaves the file as it is")

    def test_14_free_run_writes_no_state_file_and_no_stderr_line(self):
        p = self.calistir("limit:" + self.LIMIT_5H)
        self.assert_gecti(p)
        self.assertNotIn(HEPSI_DOLU_SOZCUK, p.stderr)
        self.assertIsNone(self.marker("hepsi-dolu"))

    def test_15_last_account_full_during_the_run_gives_the_same_exit(self):
        p = self.calistir("limit:" + self.LIMIT_5H, dolu="02 03")
        self.assertEqual(p.returncode, HEPSI_DOLU_KODU)
        en_erken = self.hepsi_dolu_satiri(p.stderr)
        self.assertEqual(self.marker("hepsi-dolu"), en_erken)
        self.assertGreater(en_erken, time.time())

    def test_16_single_account_pool_full_during_the_run(self):
        p = self.calistir("limit:" + self.LIMIT_5H, hesaplar="02", dolu="02")
        self.assertEqual(p.returncode, HEPSI_DOLU_KODU)
        self.assertEqual(self.used_accounts(), ["02"])
        self.assertEqual(self.marker("hepsi-dolu"), self.hepsi_dolu_satiri(p.stderr))
        sonuclar = [o for o in self.olaylar(p.stdout) if o["type"] == "result"]
        self.assertEqual(len(sonuclar), 1, p.stdout)
        self.assertRegex(sonuclar[0]["result"], r"You've hit your limit · resets")


class ReddedilenSinirOlayi(AyniCalismadaGecis):
    """AJA-6266: a rejected rate_limit_event never reaches Paperclip; the pool only logs it."""

    def calistir(self, scenario, hesaplar="02 03", dolu="02", extra=None):
        return super().calistir(scenario, hesaplar, dolu, dict(extra or {}, FAKE_RED_OLAYI="1"))

    def reddedilenler(self, stdout):
        return [o for o in self.olaylar(stdout) if o.get("type") == "rate_limit_event"
                and (o.get("rate_limit_info") or {}).get("status") == "rejected"]

    def test_01_rejected_event_is_not_forwarded_but_logged(self):
        p = self.calistir("limit:" + self.LIMIT_5H)
        self.assert_gecti(p)
        self.assertEqual(self.reddedilenler(p.stdout), [], p.stdout)
        self.assertNotIn('"rejected"', p.stdout)
        log = Path(self.dir, "havuz.log").read_text()
        self.assertRegex(log, r"hesap=02 RED OLAYI .*Paperclip'e gecirilmedi")

    def test_02_switched_run_exits_zero_without_limit_text(self):
        p = self.calistir("limit_synthetic:" + self.LIMIT_5H)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotRegex(p.stdout, r"hit your|rejected")

    @unittest.skipUnless(PAPERCLIP_PARSE, "Paperclip parse.js path not given")
    def test_03_real_paperclip_reader_sees_no_quota_or_rate_limit(self):
        p = self.calistir("limit:" + self.LIMIT_5H)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        # failed=true is the worst case: Paperclip classifies only failed runs.
        js = (
            "import {isClaudeProviderQuotaError,isClaudeTransientUpstreamError,parseClaudeStreamJson,"
            "extractClaudeRetryNotBefore} from %s;"
            "const s=process.argv[1];const p=parseClaudeStreamJson(s);"
            "const i={parsed:p.resultJson,stdout:s,stderr:process.argv[2],errorMessage:null};"
            "console.log(JSON.stringify({q:isClaudeProviderQuotaError(i),t:isClaudeTransientUpstreamError(i),"
            "r:extractClaudeRetryNotBefore(i),sid:p.sessionId}));"
        ) % json.dumps(PAPERCLIP_PARSE)
        out = subprocess.run(["node", "--input-type=module", "-e", js, p.stdout, p.stderr],
                             capture_output=True, text=True)
        sonuc = json.loads(out.stdout)
        self.assertFalse(sonuc["q"], "no provider_quota code")
        self.assertFalse(sonuc["t"], "no rate_limit error type")
        self.assertIsNone(sonuc["r"], "no reopening time for a wait")
        self.assertEqual(sonuc["sid"], "s-03")

    def test_04_all_full_still_sends_the_limit_line_with_earliest_time(self):
        p = self.calistir("limit:" + self.LIMIT_5H, dolu="02 03")
        self.assertEqual(p.returncode, HEPSI_DOLU_KODU, p.stdout + p.stderr)
        self.assertEqual(self.reddedilenler(p.stdout), [])
        sonuclar = [o for o in self.olaylar(p.stdout) if o["type"] == "result"]
        self.assertEqual(len(sonuclar), 1, p.stdout)
        en_erken = self.hepsi_dolu_satiri(p.stderr)
        saat = datetime.fromtimestamp(en_erken, ZoneInfo(TZ))
        self.assertRegex(sonuclar[0]["result"], r"You've hit your limit · resets")
        self.assertIn(saat.strftime("%-I:%M%p").lower().replace(":00", ""), sonuclar[0]["result"].lower())

    def test_05_sigterm_does_not_switch(self):
        env = dict(self.env, FAKE_SCENARIO="limit_then_hang:" + self.LIMIT_5H, CLAUDE_HAVUZ_GEMINI="0",
                   CLAUDE_HAVUZ_HESAPLAR="02 03", CLAUDE_HAVUZ_SIRA="02 03", FAKE_DOLU_HESAPLAR="02",
                   FAKE_RED_OLAYI="1")
        p = subprocess.Popen([HAVUZ, "--print", "--output-format", "stream-json", "--verbose"], env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True)
        try:
            son = time.time() + 10
            while not self.records() and time.time() < son:
                time.sleep(0.05)
            time.sleep(0.5)
            os.killpg(p.pid, signal.SIGTERM)
            out, err = p.communicate(timeout=10)
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
        self.assertEqual(p.returncode, 128 + signal.SIGTERM, out + err)
        self.assertEqual(self.used_accounts(), ["02"], "no second account after SIGTERM")
        self.assertEqual(self.reddedilenler(out), [])


class Doluluk(PoolFixture):
    """AJA-6254: every account's state and usage ratio in durum/doluluk.json."""

    def setUp(self):
        super().setUp()
        self.codex = os.path.join(self.root, "codex-02-availability.json")
        self.env["CLAUDE_HAVUZ_CODEX_02"] = self.codex

    def codex_yaz(self, state="available", used=7, resets=None, secondary=None):
        windows = {"primary": {"usedPercent": used, "resetsAt": resets or int(time.time()) + 86400,
                               "windowDurationMins": 10080}}
        if secondary is not None:
            windows["secondary"] = secondary
        with open(self.codex, "w") as fh:
            json.dump({"state": state, "observed_at_unix": time.time(), "windows": windows,
                       "account": "gizli.kisi@example.com", "source": "test"}, fh)

    def olcum_yaz(self, n, oran, yenilenme, durum="allowed"):
        with open(os.path.join(self.dir, "durum", n + ".olcum"), "w") as fh:
            json.dump({"oran": oran, "yenilenme": yenilenme, "durum": durum, "zaman": int(time.time())}, fh)

    def doluluk(self):
        with open(os.path.join(self.dir, "durum", "doluluk.json")) as fh:
            veri = json.load(fh)
        satirlar = {"%s-%s" % (s["saglayici"], s["hesap"]): s for s in veri["hesaplar"]}
        return veri, satirlar

    def test_doluluk_01_run_writes_every_account(self):
        self.codex_yaz()
        p = self.run_pool("--print", "--", "x")
        self.assertEqual(p.returncode, 0, p.stderr)
        veri, s = self.doluluk()
        self.assertEqual(veri["surum"], 1)
        self.assertLess(abs(veri["zaman"] - time.time()), 120)
        self.assertEqual(set(s), {"claude-01", "claude-02", "claude-03", "claude-04",
                                  "codex-01", "codex-02", "gemini-google"})
        for n in ("02", "03", "04"):
            self.assertEqual(s["claude-" + n]["durum"], "açık")
            self.assertIsNone(s["claude-" + n]["acilis"])

    def test_doluluk_02_full_account_shows_reopening_time(self):
        self.mark("03", 7200)
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        r = s["claude-03"]
        self.assertEqual(r["durum"], "dolu")
        self.assertEqual(r["acilis"], self.marker("03.dolu"))
        self.assertEqual(datetime.fromisoformat(r["acilis_metni"]).timestamp(), r["acilis"])

    def test_doluluk_03_claude_ratio_from_measurement_or_none(self):
        self.olcum_yaz("02", 0.58, int(time.time()) + 86400)
        self.run_pool("--print", "--", "x", extra={"CLAUDE_HAVUZ_HESAPLAR": "02 03 04", "CLAUDE_HAVUZ_SIRA": "03"})
        _, s = self.doluluk()
        self.assertEqual(s["claude-02"]["oran"], 0.58)
        self.assertEqual(s["claude-02"]["oran_metni"], "yüzde 58 kullanıldı")
        self.assertIsNone(s["claude-04"]["oran"])
        self.assertEqual(s["claude-04"]["oran_metni"], "ölçüm yok")

    def test_doluluk_04_expired_measurement_is_not_reported(self):
        self.olcum_yaz("02", 0.9, int(time.time()) - 60)
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        self.assertIsNone(s["claude-02"]["oran"])
        self.assertEqual(s["claude-02"]["oran_metni"], "ölçüm yok")

    def test_doluluk_05_codex_02_ratio_and_no_personal_data(self):
        self.codex_yaz(used=7)
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        r = s["codex-02"]
        self.assertEqual(r["durum"], "açık")
        self.assertEqual(r["oran"], 0.07)
        self.assertEqual(r["oran_metni"], "yüzde 7 kullanıldı")
        with open(os.path.join(self.dir, "durum", "doluluk.json")) as fh:
            metin = fh.read()
        self.assertNotIn("@", metin)
        self.assertNotIn("gizli", metin)
        self.assertNotIn("account", metin)

    def test_doluluk_06_codex_02_full_until_reset(self):
        reset = int(time.time()) + 5 * 3600
        self.codex_yaz(state="subscription_wait", used=100, resets=reset)
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        self.assertEqual(s["codex-02"]["durum"], "dolu")
        self.assertEqual(s["codex-02"]["acilis"], reset)
        self.assertEqual(s["codex-02"]["oran_metni"], "yüzde 100 kullanıldı")

    def test_doluluk_07_codex_02_missing_source_invents_nothing(self):
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        self.assertEqual(s["codex-02"]["durum"], "bilinmiyor")
        self.assertIsNone(s["codex-02"]["oran"])
        self.assertEqual(s["codex-02"]["oran_metni"], "ölçüm yok")

    def test_doluluk_08_codex_01_is_never_used(self):
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        self.assertEqual(s["codex-01"]["durum"], "kullanılmaz")
        self.assertIsNone(s["codex-01"]["oran"])

    def test_doluluk_09_gemini_has_no_ratio_and_reads_its_marker(self):
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        self.assertEqual(s["gemini-google"]["durum"], "açık")
        self.assertIsNone(s["gemini-google"]["oran"])
        self.assertEqual(s["gemini-google"]["oran_metni"], "ölçüm yok")
        self.mark("gemini", 3600)
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        self.assertEqual(s["gemini-google"]["durum"], "dolu")
        self.assertEqual(s["gemini-google"]["acilis"], self.marker("gemini.dolu"))

    def test_doluluk_10_all_full_run_still_updates_the_file(self):
        for n in ("02", "03", "04"):
            self.mark(n)
        self.codex_yaz(used=12)
        p = self.run_pool("--print", "--output-format", "stream-json", "--", "x")
        self.assertNotEqual(p.returncode, 0)
        _, s = self.doluluk()
        self.assertEqual([s["claude-" + n]["durum"] for n in ("02", "03", "04")], ["dolu"] * 3)
        self.assertEqual(s["codex-02"]["oran"], 0.12)

    def test_doluluk_11_limit_hit_during_run_is_in_the_file(self):
        msg = "You've hit your 5-hour limit · resets 3am (Europe/Istanbul)"
        self.run_pool("--print", scenario="limit:" + msg, extra={"CLAUDE_HAVUZ_HESAPLAR": "02"})
        _, s = self.doluluk()
        self.assertEqual(s["claude-02"]["durum"], "dolu")
        self.assertEqual(s["claude-02"]["acilis"], self.marker("02.dolu"))

    def test_doluluk_12_model_markers_are_listed(self):
        self.mark("02-claude-fable-5-2", 3600)
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        self.assertEqual(s["claude-02"]["durum"], "açık")
        self.assertEqual(s["claude-02"]["dolu_modeller"],
                         {"claude-fable-5-2": self.marker("02-claude-fable-5-2.dolu")})

    def test_doluluk_13_owner_account_not_allowed_is_not_open(self):
        self.run_pool("--print", "--", "x")
        _, s = self.doluluk()
        self.assertEqual(s["claude-01"]["durum"], "kullanılmaz")

    def test_doluluk_14_format_is_documented_at_the_top(self):
        with open(HAVUZ) as fh:
            bas = fh.read().split('"""')[1]
        for alan in ("doluluk.json", "surum", "saglayici", "hesap", "durum", "acilis",
                     "acilis_metni", "oran", "oran_metni", "dolu_modeller", "CLAUDE_HAVUZ_CODEX_02"):
            self.assertIn(alan, bas)


class DenemeKipi(PoolFixture):
    """Trial mode for coordination agents (AJA-6404, AJA-6399, analysis AJA-6334)."""

    PO = "232b482e-7230-42fd-b36a-f2c762c2eb70"

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".claude"))
        self.hesap_metni = "# Hesap talimati\n\nKural bir.\n"
        self.ev_metni = "# Ev talimati\n\nKural iki."  # no final newline on purpose
        self.ajan_metni = "# Ajan talimati\n\nRol kurali.\n"
        with open(os.path.join(self.root, ".claude", "CLAUDE.md"), "w") as fh:
            fh.write(self.hesap_metni)
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as fh:
            fh.write(self.ev_metni)
        self.ajan_dosyasi = os.path.join(self.root, "AGENTS.md")
        with open(self.ajan_dosyasi, "w") as fh:
            fh.write(self.ajan_metni)
        self.proje = os.path.join(self.root, "proje")
        os.makedirs(self.proje)
        self.bos = os.path.join(self.root, "Developer", "ajan-calisma", "koordinasyon")

    def calistir(self, *ek, ajan=None, extra=None):
        args = ["--print", "--output-format", "stream-json", "--model", "claude-fable-5-2",
                "--append-system-prompt-file", self.ajan_dosyasi, *ek, "--", "istem"]
        env = dict(self.env, FAKE_SCENARIO="ok", PAPERCLIP_AGENT_ID=ajan or self.PO)
        env.update(extra or {})
        p = subprocess.run([HAVUZ, *args], env=env, cwd=self.proje, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return self.records()[-1]

    def ek_dosyalar(self, args):
        return [args[i + 1] for i, a in enumerate(args) if a == "--append-system-prompt-file"] + \
               [a.split("=", 1)[1] for a in args if a.startswith("--append-system-prompt-file=")]

    def beklenen(self):
        return "\n\n".join([self.hesap_metni, self.ev_metni, self.ajan_metni])

    def test_deneme_01_merged_file_is_exact_concatenation(self):
        r = self.calistir()
        dosyalar = self.ek_dosyalar(r["args"])
        self.assertEqual(len(dosyalar), 1)
        self.assertNotEqual(dosyalar[0], self.ajan_dosyasi)
        with open(dosyalar[0]) as fh:
            self.assertEqual(fh.read(), self.beklenen())
        self.assertEqual(r["disable_claude_mds"], "1")

    def test_deneme_02_runs_in_empty_folder(self):
        r = self.calistir()
        self.assertEqual(os.path.realpath(r["cwd"]), os.path.realpath(self.bos))
        self.assertEqual(os.listdir(self.bos), [])

    def test_deneme_03_same_content_gives_same_name(self):
        ilk = self.ek_dosyalar(self.calistir()["args"])[0]
        ikinci = self.ek_dosyalar(self.calistir()["args"])[0]
        self.assertEqual(ilk, ikinci)
        with open(self.ajan_dosyasi, "a") as fh:
            fh.write("Yeni kural.\n")
        ucuncu = self.ek_dosyalar(self.calistir()["args"])[0]
        self.assertNotEqual(ilk, ucuncu)

    def test_deneme_04_equals_form_and_repeated_flag_use_the_last_file(self):
        eski = os.path.join(self.root, "eski.md")
        with open(eski, "w") as fh:
            fh.write("eski\n")
        r = self.calistir("--append-system-prompt-file=" + eski)
        dosyalar = self.ek_dosyalar(r["args"])
        self.assertEqual(len(dosyalar), 1)
        with open(dosyalar[0]) as fh:
            metin = fh.read()
        self.assertTrue(metin.endswith("\n\neski\n"))
        self.assertNotIn("Rol kurali", metin)

    def test_deneme_05_other_agents_are_unchanged(self):
        r = self.calistir(ajan="baska-ajan")
        self.assertEqual(self.ek_dosyalar(r["args"]), [self.ajan_dosyasi])
        self.assertIsNone(r["disable_claude_mds"])
        self.assertEqual(os.path.realpath(r["cwd"]), os.path.realpath(self.proje))
        self.assertFalse(os.path.exists(self.bos))

    def test_deneme_06_list_comes_from_env(self):
        extra = {"CLAUDE_HAVUZ_DENEME_AJANLAR": "ajan-x ajan-y"}
        r = self.calistir(ajan="ajan-y", extra=extra)
        self.assertEqual(r["disable_claude_mds"], "1")
        r = self.calistir(ajan=self.PO, extra=extra)
        self.assertIsNone(r["disable_claude_mds"])

    def test_deneme_07_resume_of_new_session_runs_in_empty_folder(self):
        klasor = os.path.join(self.accounts, "03", "projects",
                              "".join(c if c.isalnum() else "-" for c in os.path.realpath(self.bos)))
        os.makedirs(klasor)
        open(os.path.join(klasor, "oturum-1.jsonl"), "w").close()
        r = self.calistir("--resume", "oturum-1")
        self.assertEqual(os.path.basename(r["config_dir"]), "03")
        self.assertIn("--resume", r["args"])
        self.assertEqual(r["args"][r["args"].index("--resume") + 1], "oturum-1")
        self.assertEqual(os.path.realpath(r["cwd"]), os.path.realpath(self.bos))
        self.assertEqual(r["disable_claude_mds"], "1")

    def test_deneme_08_resume_of_old_session_keeps_its_folder(self):
        # A session started before the trial lives under the project folder.
        # Claude finds a session only from its own folder, so the run stays there.
        open(os.path.join(self.accounts, "04", "projects", "p", "eski-oturum.jsonl"), "w").close()
        r = self.calistir("--resume", "eski-oturum")
        self.assertEqual(os.path.basename(r["config_dir"]), "04")
        self.assertEqual(r["args"][r["args"].index("--resume") + 1], "eski-oturum")
        self.assertEqual(os.path.realpath(r["cwd"]), os.path.realpath(self.proje))
        self.assertEqual(r["disable_claude_mds"], "1")
        self.assertEqual(len(self.ek_dosyalar(r["args"])), 1)

    def test_deneme_09_missing_source_turns_trial_off(self):
        os.remove(os.path.join(self.root, "CLAUDE.md"))
        r = self.calistir()
        self.assertEqual(self.ek_dosyalar(r["args"]), [self.ajan_dosyasi])
        self.assertIsNone(r["disable_claude_mds"])
        self.assertEqual(os.path.realpath(r["cwd"]), os.path.realpath(self.proje))
        self.assertIn("DENEME KAPALI", self.log_text())

    def log_text(self):
        try:
            with open(os.path.join(self.dir, "havuz.log")) as fh:
                return fh.read()
        except OSError:
            return ""
