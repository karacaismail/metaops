#!/usr/bin/env python3
"""Generate PR author records, write one record line, or freeze a transition list."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import functools
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

# Python's isolated mode does not add the script directory to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pr_karar import (  # noqa: E402
    SHA, agent_comment_has_provenance, data_file_path, gh, load_settings,
    marker_repository_names,
)

REPO = re.compile(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+")
ISSUE = re.compile(r"(?<![a-zA-Z0-9])AJA-[1-9][0-9]*(?![a-zA-Z0-9])")
CLAIM = re.compile(r"PR-YAZAR (\S+) ([0-9a-f]{40})")
MARKER = re.compile(r"(PR-YAZAR|PR-KABUL) (\S+) ([0-9a-f]{40})")
LINES = ("PR-YAZAR", "PR-KABUL", "K-18")


class LineError(Exception):
    """The tool refuses to write a record line. The message tells the agent why."""


def read_issue(read, identifier, company):
    issue = read(f"issues/{identifier}")
    if (not issue or issue["identifier"] != identifier or issue["companyId"] != company
            or not re.fullmatch(r"[a-zA-Z0-9-]+", issue["id"])):
        return None, []
    comments = read(f"issues/{issue['id']}/comments")
    if not isinstance(comments, list):
        return None, []
    return issue, comments


def claims(comments, issue, company, marker_keys, head, read_run):
    for item in comments:
        if (item.get("companyId") != company or item.get("issueId") != issue
                or item.get("authorType") != "agent" or not item.get("authorAgentId")
                or item.get("deletedAt") or not item.get("createdAt")
                or item["createdAt"] != item.get("updatedAt")):
            continue
        match = CLAIM.fullmatch(item.get("body", "").strip())
        if (match and match[1] in marker_keys and match[2] == head
                and agent_comment_has_provenance(item, read_run)):
            yield item


def paperclip_time(value):
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo is not None else None


def has_assignment_at_or_before(read, issue, author, comment_times):
    try:
        activity = read(f"issues/{issue['id']}/activity")
    except (OSError, ValueError):
        return False
    if not isinstance(activity, list):
        return False
    latest_comment = max(filter(None, map(paperclip_time, comment_times)), default=None)
    if latest_comment is None:
        return False
    for event in activity:
        if not isinstance(event, dict) or event.get("companyId") != issue["companyId"]:
            continue
        assigned_at = paperclip_time(event.get("createdAt"))
        if assigned_at is None or assigned_at > latest_comment:
            continue
        details = event.get("details")
        if not isinstance(details, dict):
            continue
        if event.get("action") == "issue.created" and details.get("assigneeAgentId") == author:
            return True
        if event.get("action") == "issue.updated":
            changes = details.get("changes")
            assignment = changes.get("assigneeAgentId") if isinstance(changes, dict) else None
            if isinstance(assignment, dict) and assignment.get("to") == author:
                return True
    return False


def no_committer_work(read, linked, committers):
    if not committers:
        return False
    for issue, comments in linked:
        runs = read(f"issues/{issue['id']}/runs")
        activity = read(f"issues/{issue['id']}/activity")
        if not isinstance(runs, list) or not isinstance(activity, list):
            return False
        if any(not run["agentId"] or run["agentId"] in committers for run in runs):
            return False
        if any(event["companyId"] != issue["companyId"]
               or event.get("agentId") in committers
               or (event["actorType"] == "agent" and event["actorId"] in committers)
               for event in activity):
            return False
        if (issue["assigneeAgentId"] in committers
                or any(item.get("authorAgentId") in committers for item in comments)):
            return False
    return True


def build_records(pulls, existing, company, committers, read, *, freeze=True):
    registry = {key: existing[key] for key in ("ci_inputs", "check_aliases") if key in existing}
    transition = {}

    def read_run(run_id):
        return read(f"heartbeat-runs/{run_id}")

    for repo, pr in pulls:
        head = pr["head"]["sha"]
        if not SHA.fullmatch(head):
            continue
        key = f"{repo}#{pr['number']}"
        marker_keys = {f"{name}#{pr['number']}" for name in marker_repository_names(repo)}
        identifiers = set(ISSUE.findall(pr.get("body") or ""))
        identifiers.update(ISSUE.findall(pr["head"]["ref"]))
        linked = [read_issue(read, identifier, company) for identifier in sorted(identifiers)]
        if not linked or any(issue is None for issue, _ in linked):
            continue

        def authors_at(sha):
            found = defaultdict(list)
            for issue, comments in linked:
                for claim in claims(comments, issue["id"], company, marker_keys, sha, read_run):
                    found[(claim["authorAgentId"], issue["id"])].append(claim["createdAt"])
            return found

        authors = authors_at(head)
        # A branch update moves the head and the author writes no new line. The earlier record
        # stays in the file. pr_karar.py decides whether that record still holds (AJA-6639).
        earlier = existing.get(key)
        earlier_head = earlier.get("head") if isinstance(earlier, dict) else None
        kept = not authors and isinstance(earlier_head, str) and bool(SHA.fullmatch(earlier_head))
        if kept:
            authors = authors_at(earlier_head)
            if set(authors) != {(earlier.get("author_agent_id"), earlier.get("issue_id"))}:
                continue
        if len(authors) != 1:
            continue
        (author, issue_id), comment_times = next(iter(authors.items()))
        issue = next(issue for issue, _ in linked if issue["id"] == issue_id)
        if issue["assigneeAgentId"] != author and not has_assignment_at_or_before(
            read, issue, author, comment_times,
        ):
            continue
        registry[key] = {"issue_id": issue_id, "author_agent_id": author,
                         "head": earlier_head if kept else head}
        if not kept and freeze and author not in committers and no_committer_work(read, linked, committers):
            transition[key] = head
    return registry, transition


def pull_head(pr):
    head = pr["head"]["sha"]
    if not SHA.fullmatch(head):
        raise LineError("PR'ın son commit kodu okunamadı.")
    return head


def linked_issues(read, pr, company):
    identifiers = set(ISSUE.findall(pr.get("body") or ""))
    identifiers.update(ISSUE.findall(pr["head"]["ref"]))
    if not identifiers:
        raise LineError("PR açıklamasında ve dal adında iş numarası yok.")
    linked = [read_issue(read, identifier, company) for identifier in sorted(identifiers)]
    if any(issue is None for issue, _ in linked):
        raise LineError("PR'a bağlı bir iş okunamadı.")
    return linked


def was_assigned(read, issue, agent):
    if issue.get("assigneeAgentId") == agent:
        return True
    now = datetime.now(timezone.utc).isoformat()
    return has_assignment_at_or_before(read, issue, agent, [now])


def worked_on(read, issue, agent):
    runs = read(f"issues/{issue['id']}/runs")
    return isinstance(runs, list) and any(
        isinstance(run, dict) and run.get("agentId") == agent for run in runs)


def author_line(repo, pr, caller, company, read):
    """PR-YAZAR line for the calling agent. Only an agent assigned to and working on the issue."""
    head = pull_head(pr)
    marker_keys = {f"{name}#{pr['number']}" for name in marker_repository_names(repo)}
    linked = linked_issues(read, pr, company)

    def read_run(run_id):
        return read(f"heartbeat-runs/{run_id}")

    for issue, comments in linked:
        for item in comments:
            if (not isinstance(item, dict) or item.get("companyId") != company
                    or item.get("authorType") != "agent" or item.get("deletedAt")):
                continue
            match = MARKER.fullmatch((item.get("body") or "").strip())
            if not match or match[2] not in marker_keys:
                continue
            if match[1] == "PR-KABUL" and item.get("authorAgentId") == caller:
                raise LineError("Bu PR'ı kabul eden ajan yazar satırı yazamaz.")
            if (match[1] == "PR-YAZAR" and match[3] == head
                    and item.get("authorAgentId") != caller
                    and agent_comment_has_provenance(item, read_run)):
                raise LineError("Bu commit için başka bir ajanın yazar satırı var.")
    targets = [issue for issue, _ in linked
               if was_assigned(read, issue, caller) and worked_on(read, issue, caller)]
    if len(targets) != 1:
        raise LineError("Yazar bulunamadı. Ajan, bağlı tek bir işe atanmış ve "
                        "o işte çalışmış olmalı.")
    return targets[0]["id"], f"PR-YAZAR {repo}#{pr['number']} {head}"


def verified_author(repo, pr, company, committers, read):
    pull_head(pr)
    built, _ = build_records([(repo, pr)], {}, company, committers, read, freeze=False)
    record = built.get(f"{repo}#{pr['number']}")
    if not record:
        raise LineError("Doğrulanmış yazar satırı yok. Önce yazar PR-YAZAR satırını yazar.")
    return record


def acceptance_line(repo, pr, caller, company, teams, read):
    """PR-KABUL line. The author and the author's own Committer team cannot accept."""
    head = pull_head(pr)
    team_of = {agent: team for team, agents in teams.items() for agent in agents}
    if caller not in team_of:
        raise LineError("Kabul satırını yalnız Committer yazar.")
    record = verified_author(repo, pr, company, set(team_of), read)
    author = record["author_agent_id"]
    if author == caller:
        raise LineError("Yazar kendi PR'ının kabul satırını yazamaz.")
    if author in team_of and team_of[author] == team_of[caller]:
        raise LineError("PR'ı diğer takımın Committer'ı kabul eder.")
    return record["issue_id"], f"PR-KABUL {repo}#{pr['number']} {head}"


def registry_line(repo, pr, existing, company, committers, read):
    """K-18 record for one pull request. Other keys stay as they are."""
    record = verified_author(repo, pr, company, committers, read)
    key = f"{repo}#{pr['number']}"
    if existing.get(key) == record:
        return existing, False
    return {**existing, key: record}, True


def write_registry_line(path, repo, pr, company, committers, read):
    with path.open(encoding="utf-8") as source:
        existing = json.load(source)
    if not isinstance(existing, dict):
        raise ValueError("RTE kayıt dosyasının biçimi geçersiz.")
    updated, changed = registry_line(repo, pr, existing, company, committers, read)
    if changed:
        write_json(path, updated)
    return changed


def post_once(read, post, issue_id, caller, company, body):
    """Post the line as a comment on its own. Return False when the caller already wrote it.

    An existing line counts only when the decision script would trust it: unedited,
    on this issue and with agent provenance. Otherwise a fresh line is posted (AJA-6481).
    """
    comments = read(f"issues/{issue_id}/comments")
    if not isinstance(comments, list):
        raise LineError("İşin yorumları okunamadı.")

    def read_run(run_id):
        return read(f"heartbeat-runs/{run_id}")

    for item in comments:
        if (isinstance(item, dict) and item.get("companyId") == company
                and item.get("issueId") == issue_id
                and item.get("authorType") == "agent" and item.get("authorAgentId") == caller
                and not item.get("deletedAt") and item.get("createdAt")
                and item["createdAt"] == item.get("updatedAt")
                and (item.get("body") or "").strip() == body
                and agent_comment_has_provenance(item, read_run)):
            return False
    post(issue_id, body)
    return True


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def paperclip_reader(api, key, *, cache=True):
    if urllib.parse.urlsplit(api).scheme not in {"http", "https"}:
        raise ValueError("Paperclip adresi HTTP veya HTTPS olmalı.")
    opener = urllib.request.build_opener(NoRedirect())

    def read(path):
        request = urllib.request.Request(
            f"{api.rstrip('/')}/api/{path}",
            headers={"Authorization": f"Bearer {key}"},
            method="GET",
        )
        try:
            with opener.open(request, timeout=10) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise

    return functools.lru_cache(maxsize=None)(read) if cache else read


def paperclip_poster(api, key, run_id):
    if urllib.parse.urlsplit(api).scheme not in {"http", "https"}:
        raise ValueError("Paperclip adresi HTTP veya HTTPS olmalı.")
    opener = urllib.request.build_opener(NoRedirect())
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if run_id:
        headers["X-Paperclip-Run-Id"] = run_id

    def post(issue_id, body):
        request = urllib.request.Request(
            f"{api.rstrip('/')}/api/issues/{urllib.parse.quote(issue_id, safe='')}/comments",
            data=json.dumps({"body": body}).encode("utf-8"), headers=headers, method="POST",
        )
        with opener.open(request, timeout=10) as response:
            return json.load(response)

    return post


def open_pulls(repos):
    for repo in sorted(set(repos)):
        pages = gh("api", f"repos/{repo}/pulls?state=open&per_page=100", "--paginate", "--slurp")
        for page in pages:
            for pr in page:
                if pr["state"] == "open":
                    yield repo, pr


def write_json(path, data, *, once=False):
    if not once:
        path = path.resolve()
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False,
    ) as temporary:
        staged = Path(temporary.name)
        try:
            json.dump(data, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
            temporary.close()
            if once:
                os.link(staged, path)
            else:
                staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="PR yazar kaydını veya geçiş listesini üretir.")
    parser.add_argument("repos", nargs="+", metavar="SAHIP/DEPO")
    parser.add_argument(
        "--registry", type=Path,
        help="RTE kayıt dosyasının yolu",
    )
    parser.add_argument(
        "--transition", nargs="?", type=Path, const=True,
        help="Geçiş listesini bir kez yaz. Yol verilmezse ayardaki yolu kullan.",
    )
    parser.add_argument("--pr", type=int, help="Tek satır yazılacak PR numarası")
    parser.add_argument(
        "--satir", choices=LINES,
        help="PR'dan üretilip yazılacak kayıt satırı. --pr ile birlikte kullanılır.",
    )
    args = parser.parse_args()
    if any(not REPO.fullmatch(repo) for repo in args.repos):
        parser.error("Depoları sahip/depo biçiminde yazın.")
    if (args.satir is None) != (args.pr is None):
        parser.error("--satir ve --pr birlikte kullanılır.")
    if args.satir is not None:
        if len(args.repos) != 1 or args.transition is not None or args.pr < 1:
            parser.error("Tek satır için tek depo ve geçerli bir PR numarası verin.")
        write_one_line(parser, args)
        return
    try:
        registry_path = args.registry or Path(data_file_path("BIRLESTIRME_PR_KAYITLARI"))
        transition_path = args.transition
        if transition_path is True:
            transition_path = Path(data_file_path("BIRLESTIRME_GECIS_LISTESI"))
        if not registry_path.is_absolute() or (
            transition_path is not None and not transition_path.is_absolute()
        ):
            parser.error("Dosya yolunu kökten başlayarak yazın.")
        if transition_path is not None and transition_path.exists():
            parser.error("Geçiş listesi zaten var.")
        api = os.environ["PAPERCLIP_API_URL"]
        key = os.environ["PAPERCLIP_READ_ONLY_API_KEY"]
        company = os.environ["PAPERCLIP_COMPANY_ID"]
        if not all((api, key, company)):
            raise ValueError("Paperclip bağlantı bilgisi eksik.")
        read = paperclip_reader(api, key)
        with registry_path.open(encoding="utf-8") as source:
            existing = json.load(source)
        if not isinstance(existing, dict):
            raise ValueError("RTE kayıt dosyasının biçimi geçersiz.")
        committers = {agent for team in load_settings()["committer_teams"].values() for agent in team}
        registry, transition = build_records(
            open_pulls(args.repos), existing, company, committers, read,
            freeze=transition_path is not None,
        )
        if transition_path is not None:
            write_json(transition_path, transition, once=True)
        else:
            write_json(registry_path, registry)
    except (KeyError, OSError, ValueError, TypeError, AttributeError):
        parser.exit(1, "Kayıt yazılamadı. Dosyaları ve salt okunur erişimi kontrol edin.\n")


def write_one_line(parser, args):
    repo = args.repos[0]
    try:
        api = os.environ["PAPERCLIP_API_URL"]
        company = os.environ["PAPERCLIP_COMPANY_ID"]
        pr = gh("api", f"repos/{repo}/pulls/{args.pr}")
        if not isinstance(pr, dict) or pr.get("state") != "open":
            raise LineError("PR açık değil.")
        settings = load_settings()
        if args.satir == "K-18":
            path = args.registry or Path(data_file_path("BIRLESTIRME_PR_KAYITLARI"))
            if not path.is_absolute():
                parser.error("Dosya yolunu kökten başlayarak yazın.")
            key = (os.environ.get("PAPERCLIP_READ_ONLY_API_KEY")
                   or os.environ["PAPERCLIP_API_KEY"])
            if not all((api, key, company)):
                raise ValueError("Paperclip bağlantı bilgisi eksik.")
            committers = {agent for team in settings["committer_teams"].values()
                          for agent in team}
            changed = write_registry_line(path, repo, pr, company, committers,
                                          paperclip_reader(api, key))
            print(f"K-18 kaydı {'yazıldı' if changed else 'zaten var'}: {repo}#{args.pr}")
            return
        key = os.environ["PAPERCLIP_API_KEY"]
        if not all((api, key, company)):
            raise ValueError("Paperclip bağlantı bilgisi eksik.")
        read = paperclip_reader(api, key)
        me = read("agents/me")
        if not isinstance(me, dict) or me.get("companyId") != company or not me.get("id"):
            raise LineError("Çalışan ajan doğrulanamadı.")
        caller = me["id"]
        if args.satir == "PR-YAZAR":
            issue_id, body = author_line(repo, pr, caller, company, read)
        else:
            issue_id, body = acceptance_line(
                repo, pr, caller, company, settings["committer_teams"], read)
        posted = post_once(
            paperclip_reader(api, key, cache=False),
            paperclip_poster(api, key, os.environ.get("PAPERCLIP_RUN_ID")),
            issue_id, caller, company, body,
        )
        print(f"{body} {'yazıldı' if posted else 'zaten yazılmış'}.")
    except LineError as error:
        parser.exit(1, f"Satır yazılmadı. {error}\n")
    except (KeyError, OSError, ValueError, TypeError, AttributeError):
        parser.exit(1, "Satır yazılmadı. Paperclip erişimini ve dosyaları kontrol edin.\n")


if __name__ == "__main__":
    main()
