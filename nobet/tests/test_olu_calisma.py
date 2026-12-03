"""Tests for the dead-run step (design AJA-4267 sections 5 and 6, work AJA-4278).

The duty step reads the Paperclip API, warns about dead
records and changes nothing (AJA-5024).

orkestrator/olu_calisma_kapat.cjs is tested with a fake "pg" module and the
fake Paperclip API. No test reaches a real database, Paperclip or account.
"""
import contextlib
import io
import json
import os
import subprocess
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone

from yardim import COMPANY, NOBET, DutyCase, load

ORKESTRATOR = os.path.join(os.path.dirname(NOBET), "orkestrator")
SCRIPT = os.path.join(ORKESTRATOR, "olu_calisma_kapat.cjs")

# Stands in for the `pg` package. Rows come from FAKE_RUNS (a JSON list).
# Every query and the connection settings are written to FAKE_PG_RECORD.
FAKE_PG = r"""
const fs = require('fs');
class Client {
  constructor(config) { this.config = config; this.log = []; }
  async connect() {}
  async query(text) {
    this.log.push(text);
    if (/^\s*select/i.test(text)) return { rows: JSON.parse(process.env.FAKE_RUNS || '[]') };
    return { rows: [] };
  }
  async end() {
    fs.writeFileSync(process.env.FAKE_PG_RECORD, JSON.stringify({ config: this.config, log: this.log }));
  }
}
module.exports = { Client };
"""


def dead_pid():
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


class DeadRunBase(DutyCase):
    def setUp(self):
        super().setUp()
        self.fake_pg = os.path.join(self.root, "fakepg.js")
        with open(self.fake_pg, "w") as handle:
            handle.write(FAKE_PG)
        self.record = os.path.join(self.root, "pg-record.json")

    def run_script(self, runs, args=("--apply",), **extra):
        env = {
            "PATH": os.environ["PATH"],
            "HOME": self.root,
            "PAPERCLIP_API": self.api.url,
            "PAPERCLIP_PG_MODULE": self.fake_pg,
            "PAPERCLIP_DB_URL": "postgres://fake.invalid/db",
            "FAKE_RUNS": json.dumps(runs),
            "FAKE_PG_RECORD": self.record,
        }
        env.update(extra)
        env = {k: v for k, v in env.items() if v is not None}
        return subprocess.run(["node", SCRIPT, *args], env=env, capture_output=True, text=True, timeout=60)

    def cancels(self):
        return [p for p in self.api.paths() if p.endswith("/cancel")]


def run(run_id, name, pid, age=600):
    return {"id": run_id, "name": name, "pid": pid, "age": age, "started": 1}


class DeadRunScriptTests(DeadRunBase):
    def test_1_dead_old_run_is_cancelled(self):
        result = self.run_script([run("r-dead", "Team B QA", dead_pid())], OLU_CALISMA_MIN_SANIYE="180")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cancels(), ["/api/heartbeat-runs/r-dead/cancel"])
        self.assertIn("OLU KAYIT KAPANDI Team B QA", result.stdout)
        self.assertIn("r-dead", result.stdout)

    def test_2_live_process_is_not_cancelled(self):
        # The test process itself is alive, like the RTE's own run.
        result = self.run_script([run("r-live", "Team SAFe RTE", os.getpid())])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cancels(), [])
        self.assertNotIn("KAPANDI", result.stdout)

    def test_3_without_apply_it_only_lists(self):
        result = self.run_script([run("r-dead", "Team B QA", dead_pid())], args=())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cancels(), [])
        self.assertIn("OLU Team B QA", result.stdout)

    def test_young_dead_run_is_left_alone(self):
        result = self.run_script([run("r-new", "Team B QA", dead_pid(), age=30)], OLU_CALISMA_MIN_SANIYE="180")
        self.assertEqual(self.cancels(), [])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_mixed_rows_cancel_only_the_dead_one(self):
        rows = [run("r-live", "Team SAFe RTE", os.getpid()), run("r-dead", "Team A QA", dead_pid())]
        self.run_script(rows)
        self.assertEqual(self.cancels(), ["/api/heartbeat-runs/r-dead/cancel"])

    def test_missing_pg_module_variable_stops_with_a_clear_error(self):
        result = self.run_script([], PAPERCLIP_PG_MODULE=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PAPERCLIP_PG_MODULE", result.stderr)

    def test_missing_db_url_stops_with_a_clear_error(self):
        result = self.run_script([], PAPERCLIP_DB_URL=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PAPERCLIP_DB_URL", result.stderr)

    def test_connection_comes_from_the_url_and_query_is_read_only(self):
        self.run_script([run("r-dead", "Team B QA", dead_pid())])
        with open(self.record) as handle:
            seen = json.load(handle)
        self.assertEqual(seen["config"]["connectionString"], "postgres://fake.invalid/db")
        self.assertNotIn("password", seen["config"])
        self.assertTrue(seen["log"][0].upper().startswith("BEGIN READ ONLY"))
        for text in seen["log"]:
            self.assertNotRegex(text, r"(?i)^\s*(insert|update|delete)")

    def test_cancel_failure_sets_exit_code(self):
        self.api.responses["/api/heartbeat-runs/r-dead/cancel"] = (500, {})
        result = self.run_script([run("r-dead", "Team B QA", dead_pid())])
        self.assertEqual(result.returncode, 1)
        self.assertIn("KAPANMADI", result.stderr)


class DeadRunApiStepTests(DutyCase):
    """Without a database address the step reads the API and only warns (AJA-5024)."""

    LIVE = f"/api/companies/{COMPANY}/live-runs"

    def setUp(self):
        super().setUp()
        self.mod = load("nobet")
        self.live = []
        self.api.get_responses[self.LIVE] = (200, self.live)

    def add(self, run_id, name, pid, age=600, status="running", detail=None):
        started = (datetime.now(timezone.utc) - timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        agent = "agent-" + run_id
        self.live.append({"id": run_id, "companyId": COMPANY, "agentId": agent, "agentName": name,
                          "status": status, "startedAt": started})
        record = {"id": run_id, "companyId": COMPANY, "agentId": agent, "status": status,
                  "startedAt": started, "processStartedAt": started, "processPid": pid}
        record.update(detail or {})
        self.api.get_responses["/api/heartbeat-runs/" + run_id] = (200, record)

    def step(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.mod.dead_run_step({})
        return out.getvalue()

    def assert_read_only(self):
        self.assertEqual(self.api.writes(), [])
        self.assertTrue(self.api.requests)
        self.assertEqual({r["method"] for r in self.api.requests}, {"GET"})

    def test_no_database_address_reads_the_api_without_error(self):
        self.assertNotIn("PAPERCLIP_DB_URL", os.environ)
        out = self.step()
        self.assertEqual(self.api.paths(), [self.LIVE])
        self.assertNotIn("DİKKAT", out)
        self.assertIn("Ölü çalışma kaydı yok.", out)

    def test_live_processes_give_no_warning(self):
        self.add("r-live", "Team SAFe RTE", os.getpid())
        self.add("r-queued", "Team A QA", None, status="queued")
        out = self.step()
        self.assertNotIn("DİKKAT", out)
        self.assertIn("/api/heartbeat-runs/r-live", self.api.paths())
        self.assertNotIn("/api/heartbeat-runs/r-queued", self.api.paths())
        self.assert_read_only()

    def test_dead_record_warns_with_agent_name_and_run_id(self):
        self.add("r-live", "Team SAFe RTE", os.getpid())
        self.add("r-dead", "Team B QA", dead_pid())
        out = self.step()
        lines = [line for line in out.splitlines() if line.startswith("DİKKAT")]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("Team B QA", lines[0])
        self.assertIn("r-dead", lines[0])
        self.assertIn("r-dead", self.log_text())
        self.assertNotIn("r-live", out)

    def test_dead_record_is_never_cancelled_or_changed(self):
        self.add("r-dead", "Team B QA", dead_pid())
        self.step()
        self.assert_read_only()
        self.assertEqual([p for p in self.api.paths() if "cancel" in p], [])

    def test_young_dead_record_is_left_alone(self):
        self.add("r-new", "Team B QA", dead_pid(), age=30)
        self.assertNotIn("DİKKAT", self.step())

    def test_minimum_age_variable_is_used(self):
        self.add("r-dead", "Team B QA", dead_pid(), age=300)
        os.environ["OLU_CALISMA_MIN_SANIYE"] = "900"
        try:
            self.assertNotIn("DİKKAT", self.step())
        finally:
            del os.environ["OLU_CALISMA_MIN_SANIYE"]

    def test_record_that_finished_meanwhile_is_not_reported(self):
        self.add("r-done", "Team B QA", dead_pid(), detail={"status": "succeeded"})
        self.assertNotIn("DİKKAT", self.step())

    def test_running_record_without_process_number_warns(self):
        self.add("r-nopid", "Team B QA", None)
        out = self.step()
        self.assertIn("DİKKAT", out)
        self.assertIn("Team B QA", out)
        self.assertIn("r-nopid", out)
        self.assert_read_only()

    def add_full_list(self):
        for number in range(50):
            self.add("r-%02d" % number, "Team A QA", None, status="queued")

    def add_agent_history(self, pid):
        self.add("r-extra", "Team B QA", pid)
        extra = self.live.pop()
        base = f"/api/companies/{COMPANY}"
        self.api.get_responses[base + "/agents"] = (200, [
            {"id": row["agentId"], "name": row["agentName"], "companyId": COMPANY}
            for row in [*self.live, extra]
        ])
        for row in [*self.live, extra]:
            path = base + f"/heartbeat-runs?agentId={row['agentId']}&limit=1000"
            self.api.get_responses[path] = (200, [row])

    def test_finds_dead_run_beyond_first_50_records(self):
        self.add_full_list()
        self.add_agent_history(dead_pid())
        out = self.step()
        warnings = [line for line in out.splitlines() if line.startswith("DİKKAT")]
        self.assertEqual(len(warnings), 1, out)
        self.assertIn("r-extra", warnings[0])
        self.assert_read_only()

    def test_complete_fallback_does_not_warn(self):
        self.add_full_list()
        self.add_agent_history(os.getpid())
        self.assertNotIn("DİKKAT", self.step())

    def test_full_agent_history_warns_and_checks_other_agents(self):
        self.add_full_list()
        self.add_agent_history(dead_pid())
        path = f"/api/companies/{COMPANY}/heartbeat-runs?agentId=agent-r-00&limit=1000"
        row = self.live[0]
        self.api.get_responses[path] = (200, [
            {**row, "id": f"history-{number}"} for number in range(1000)
        ])
        out = self.step()
        self.assertIn("liste eksik olabilir", out)
        self.assertIn("r-extra", out)
        self.assert_read_only()

    def test_fallback_respects_the_existing_deadline(self):
        self.add_full_list()
        with unittest.mock.patch.object(self.mod.time, "monotonic", side_effect=[0, 0, 121]):
            out = self.step()
        self.assertIn("DİKKAT", out)
        self.assertIn("Süre sınırı doldu.", out)
        self.assertEqual(self.api.paths(), [self.LIVE])

    def test_database_address_does_not_enable_cancellation(self):
        self.add("r-dead", "Team B QA", dead_pid())
        with unittest.mock.patch.dict(os.environ, {"PAPERCLIP_DB_URL": "postgres://fake.invalid/db"}):
            with unittest.mock.patch.object(self.mod.subprocess, "run") as run_script:
                self.assertIn("r-dead", self.step())
        run_script.assert_not_called()
        self.assert_read_only()

    def test_full_live_list_warns_if_fallback_fails(self):
        for number in range(50):
            self.add("r-%02d" % number, "Team A QA", None, status="queued")
        out = self.step()
        self.assertIn("DİKKAT", out)
        self.assert_read_only()

    def test_list_below_the_limit_does_not_warn(self):
        for number in range(49):
            self.add("r-%02d" % number, "Team A QA", None, status="queued")
        self.assertNotIn("DİKKAT", self.step())

    def test_unreadable_list_warns_and_does_not_raise(self):
        self.api.get_responses[self.LIVE] = (500, {})
        self.assertIn("DİKKAT", self.step())
        self.assert_read_only()

    def test_record_of_another_company_stops_the_step_with_a_warning(self):
        self.add("r-other", "Team B QA", dead_pid())
        self.live[0]["companyId"] = "22222222-2222-2222-2222-222222222222"
        out = self.step()
        self.assertIn("DİKKAT", out)
        self.assertNotIn("r-other", out)

    def test_remote_paperclip_is_not_checked(self):
        # A process number only means something on the machine Paperclip runs on.
        os.environ["PAPERCLIP_API"] = "http://paperclip.invalid/api"
        out = self.step()
        self.assertIn("DİKKAT", out)
        self.assertEqual(self.api.requests, [])

    def test_api_path_does_not_start_the_cancel_script(self):
        with unittest.mock.patch.object(self.mod.subprocess, "run") as run_script:
            self.step()
        run_script.assert_not_called()


class SingleCopyTests(unittest.TestCase):
    def test_script_has_exactly_one_copy(self):
        self.assertTrue(os.path.isfile(SCRIPT))
        self.assertFalse(os.path.exists(os.path.join(NOBET, "olu_calisma_kapat.cjs")))

    def test_script_has_no_secret_and_no_npx_path(self):
        with open(SCRIPT, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("_npx", text)
        self.assertNotRegex(text, r"password\s*:\s*['\"]")
        self.assertNotIn("PAPERCLIP_DB_PORT", text)


if __name__ == "__main__":
    unittest.main()
