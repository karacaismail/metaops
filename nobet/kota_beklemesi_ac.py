#!/usr/bin/env python3
"""Release agents that Paperclip parked after one pool account ran out of quota.

Paperclip parks an agent until the exhausted account resets (error code
provider_limit_wait, retries in status scheduled_retry). It does not know that
the account pool still has other accounts. This script:

  1. finds agents with held retries (reason ai_connection_pool_wait),
  2. starts one manual heartbeat per agent (manual runs are exempt from the wait),
  3. once a manual run succeeds, promotes every held retry of that agent.

It stops for an agent when its manual run fails (then no account is free).
It starts nothing while the 1-minute load is at or above NOBET_YUK_SINIR.
Reads and changes use the Paperclip API.
KOTA_AC_DENEME sets the manual tries per agent, KOTA_AC_SURE the wait per try.
"""
import concurrent.futures
from datetime import datetime, timedelta, timezone
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paperclip_baglanti as pc  # noqa: E402

RUN_LIMIT = 1000
RUN_HISTORY = timedelta(hours=24)
ACTIVE_STATES = {"queued", "running"}
HELD_REASON = "ai_connection_pool_wait"
IDENTIFIER = re.compile(r"[a-zA-Z0-9_-]+")


def valid_id(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def read(path, expected):
    status, data = pc.get(path)
    if status != 200 or not isinstance(data, expected):
        raise RuntimeError(f"Paperclip kaydı okunamadı (HTTP {status}).")
    return data


def run_matches(run, company, agent):
    return (
        isinstance(run, dict) and valid_id(run.get("id"))
        and run.get("companyId") == company and run.get("agentId") == agent
        and isinstance(run.get("status"), str)
    )


def parse_date(value):
    if not isinstance(value, str):
        return None
    try:
        date = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return date if date.tzinfo is not None else None


def company_agents(company, *, reader=read):
    if not valid_id(company):
        raise RuntimeError("Paperclip şirket kimliği doğrulanamadı.")
    entries = {}
    for agent in reader(f"/companies/{company}/agents", list):
        if (not isinstance(agent, dict) or agent.get("companyId") != company
                or not valid_id(agent.get("id")) or not isinstance(agent.get("name"), str)):
            raise RuntimeError("Paperclip ajan kaydı doğrulanamadı.")
        entries[agent["id"]] = agent["name"]
    return entries


def agent_runs(company, agent, *, reader=read):
    path = f"/companies/{company}/heartbeat-runs?agentId={agent}&limit={RUN_LIMIT}"
    runs = reader(path, list)
    if not all(run_matches(run, company, agent) for run in runs):
        raise RuntimeError("Çalışma kayıtları ajan ve şirket bilgisiyle eşleşmedi.")
    return runs


def warn_short_history(name, runs):
    if len(runs) < RUN_LIMIT:
        return
    cutoff = datetime.now(timezone.utc) - RUN_HISTORY
    if not any(date is not None and date <= cutoff
               for date in (parse_date(run.get("createdAt")) for run in runs)):
        print(f"DİKKAT: {name} için 1.000 kayıt son 24 saati kapsamayabilir. "
              "Bazı bekleyen işler liste dışında kalmış olabilir.", flush=True)


def held_issues(company, runs):
    issues = {}
    for run in sorted(runs, key=lambda row: row.get("createdAt") or ""):
        if run["status"] != "scheduled_retry":
            continue
        if "scheduledRetryReason" not in run:
            raise RuntimeError("Çalışmanın bekleme nedeni doğrulanamadı.")
        if run["scheduledRetryReason"] != HELD_REASON:
            continue
        context = run.get("contextSnapshot")
        issue_id = context.get("issueId") if isinstance(context, dict) else None
        if not valid_id(issue_id):
            raise RuntimeError("Bekletilen çalışmanın işi doğrulanamadı.")
        if issue_id not in issues:
            issue = read(f"/issues/{issue_id}", dict)
            if (issue.get("companyId") != company or issue.get("id") != issue_id
                    or not valid_id(issue.get("identifier"))):
                raise RuntimeError("Bekletilen iş doğrulanamadı.")
            issues[issue_id] = issue["identifier"]
    return list(issues.values())


class Releaser:
    def __init__(self, company, post, load, sleep, tries, wait_seconds):
        self.company = company
        self.post = post
        self.load = load
        self.sleep = sleep
        self.tries = tries
        self.wait_seconds = wait_seconds

    def loaded_ok(self):
        return pc.wait_for_load(load=self.load, sleep=self.sleep)

    def run_state(self, run_id, agent):
        run = read(f"/heartbeat-runs/{run_id}", dict)
        if run.get("id") != run_id or not run_matches(run, self.company, agent):
            raise RuntimeError("Elle başlatılan çalışma doğrulanamadı.")
        return run["status"]

    def wait_cleared(self, runs):
        """Read the latest 25 settled runs, in order of completion."""
        recent = sorted(
            (run for run in runs if run["status"] not in ACTIVE_STATES | {"scheduled_retry"}),
            key=lambda row: row.get("finishedAt") or row.get("updatedAt") or "",
            reverse=True,
        )
        for run in recent[:25]:
            if run["status"] == "succeeded":
                return True
            if run["status"] == "failed":
                code = run.get("errorCode")
                if "errorCode" not in run or (code is not None and not isinstance(code, str)):
                    raise RuntimeError("Çalışmanın hata kodu doğrulanamadı.")
                if code and "quota" in code:
                    return False
        return len(runs) < RUN_LIMIT

    def manual_run(self, agent, name, runs):
        """Reuse a live manual run or start one for a visible held issue."""
        if self.wait_cleared(runs):
            print(name, "bekleme kalkmis, elle calisma gerekmedi", flush=True)
            return True
        run_id = None
        for attempt in range(1, self.tries + 1):
            if not self.loaded_ok():
                print(name, "yuk yuksek, elle calisma baslatilmadi", flush=True)
                return False
            if run_id is None:
                # The load gate can wait. Re-read before deciding to create a run.
                runs = agent_runs(self.company, agent)
                if self.wait_cleared(runs):
                    return True
                active = [run for run in runs if run["status"] in ACTIVE_STATES]
                if any(not isinstance(run.get("invocationSource"), str) for run in active):
                    raise RuntimeError("Etkin çalışmanın nasıl başladığı doğrulanamadı.")
                waiting = [run for run in active if run["invocationSource"] == "on_demand"]
                if waiting:
                    run_id = min(waiting, key=lambda row: row.get("createdAt") or "")["id"]
                else:
                    status, body = self.post("/agents/%s/heartbeat/invoke" % agent, {})
                    run_id = body.get("id") if isinstance(body, dict) else None
                    if status not in (200, 202) or not valid_id(run_id):
                        print(name, "elle calisma baslamadi", status, flush=True)
                        return False
            state = "queued"
            for _ in range(max(1, self.wait_seconds // 15)):
                self.sleep(15)
                state = self.run_state(run_id, agent)
                if state not in ACTIVE_STATES:
                    break
            print(time.strftime("%H.%M.%S"), name, "elle calisma", attempt, run_id[:8], state, flush=True)
            if state == "succeeded":
                return True
            if state not in ACTIVE_STATES:
                return False
        return False

    def release(self, entry):
        agent, name = entry
        try:
            runs = agent_runs(self.company, agent)
            warn_short_history(name, runs)
            issues = held_issues(self.company, runs)
            if issues:
                self.release_issues(agent, name, issues, runs)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"DİKKAT: {name} için kota adımı durdu. {error}", flush=True)
            return False
        return bool(issues)

    def release_issues(self, agent, name, issues, runs):
        print(name, "bekletilen isler:", " ".join(issues), flush=True)
        if not self.manual_run(agent, name, runs):
            print(name, "acilamadi, isler bekliyor", flush=True)
            return
        for issue in issues:
            if not self.loaded_ok():
                print(name, "yuk yuksek,", issue, "one alinmadi", flush=True)
                break
            status, body = self.post("/issues/%s/scheduled-retry/retry-now" % issue, {})
            if status not in (200, 202) or not isinstance(body, dict):
                print(f"DİKKAT: {issue} öne alınamadı (HTTP {status}).", flush=True)
            else:
                print("  ", name, issue, status, flush=True)
            self.sleep(4)


def main(post=None, load=None, sleep=None, tries=None, wait_seconds=None):
    company = os.environ.get("PAPERCLIP_COMPANY_ID")
    entries = company_agents(company)
    releaser = Releaser(
        company, post or pc.post, load, sleep or time.sleep,
        tries if tries is not None else int(os.environ.get("KOTA_AC_DENEME") or 3),
        wait_seconds if wait_seconds is not None else int(os.environ.get("KOTA_AC_SURE") or 420))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(releaser.release, entries.items()))
    if not any(results):
        print("Listede bekletilen iş bulunmadı.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
