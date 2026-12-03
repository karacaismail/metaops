#!/usr/bin/env python3
"""Generate PR author records or freeze an eligible transition list."""
import argparse
from collections import defaultdict
from datetime import datetime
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


def valid_record(record):
    return (
        isinstance(record, dict)
        and all(isinstance(record.get(field), str) and record[field]
                for field in ("head", "issue_id", "author_agent_id"))
        and bool(SHA.fullmatch(record["head"]))
    )


def build_records(pulls, existing, company, committers, read, *, freeze=True):
    registry = {key: existing[key] for key in ("ci_inputs", "check_aliases") if key in existing}
    transition = {}

    def read_run(run_id):
        return read(f"heartbeat-runs/{run_id}")

    for repo, pr in pulls:
        key = f"{repo}#{pr['number']}"
        earlier = existing.get(key)

        def report_removal(reason):
            if not freeze and key in existing:
                print(f"{key} kaydı yeni çıktıya alınmadı. {reason}", file=sys.stderr)

        head = pr["head"]["sha"]
        if not SHA.fullmatch(head):
            report_removal("PR'ın son commit kodu geçersiz.")
            continue
        marker_keys = {f"{name}#{pr['number']}" for name in marker_repository_names(repo)}
        identifiers = set(ISSUE.findall(pr.get("body") or ""))
        identifiers.update(ISSUE.findall(pr["head"]["ref"]))
        linked = [read_issue(read, identifier, company) for identifier in sorted(identifiers)]
        if not linked or any(issue is None for issue, _ in linked):
            if valid_record(earlier):
                registry[key] = earlier
            else:
                report_removal("Eski kayıt geçersiz. Bağlı iş bilgisi eksik.")
            continue

        def authors_at(sha):
            found = defaultdict(list)
            for issue, comments in linked:
                for claim in claims(comments, issue["id"], company, marker_keys, sha, read_run):
                    found[(claim["authorAgentId"], issue["id"])].append(claim["createdAt"])
            return found

        authors = authors_at(head)
        kept = not authors and valid_record(earlier)
        if kept and earlier["head"] != head:
            authors = authors_at(earlier["head"])
            if authors and set(authors) != {(earlier["author_agent_id"], earlier["issue_id"])}:
                report_removal("Eski commit için bulunan yazar yorumu kayıtla çelişiyor.")
                continue
        if not authors:
            if kept:
                # The decision script validates preserved evidence at use time.
                registry[key] = earlier
            else:
                report_removal("Eski kayıt geçersiz. Son commit için yazar yorumu yok.")
            continue
        if len(authors) != 1:
            report_removal("Son commit için birden çok yazar kaydı bulundu.")
            continue
        (author, issue_id), comment_times = next(iter(authors.items()))
        issue = next(issue for issue, _ in linked if issue["id"] == issue_id)
        if issue["assigneeAgentId"] != author and not has_assignment_at_or_before(
            read, issue, author, comment_times,
        ):
            report_removal("Yazarın bağlı işi taşıdığı doğrulanamadı.")
            continue
        registry[key] = earlier if kept else {
            "issue_id": issue_id, "author_agent_id": author, "head": head,
        }
        if not kept and freeze and author not in committers and no_committer_work(read, linked, committers):
            transition[key] = head
    return registry, transition


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def paperclip_reader(api, key):
    if urllib.parse.urlsplit(api).scheme not in {"http", "https"}:
        raise ValueError("Paperclip adresi HTTP veya HTTPS olmalı.")
    opener = urllib.request.build_opener(NoRedirect())

    @functools.lru_cache(maxsize=None)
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

    return read


def open_pulls(repos):
    for repo in sorted(set(repos)):
        pages = gh("api", f"repos/{repo}/pulls?state=open&per_page=100", "--paginate", "--slurp")
        for page in pages:
            for pr in page:
                if pr["state"] == "open":
                    yield repo, pr


def write_json(path, data, *, once=False):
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
    args = parser.parse_args()
    if any(not REPO.fullmatch(repo) for repo in args.repos):
        parser.error("Depoları sahip/depo biçiminde yazın.")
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


if __name__ == "__main__":
    main()
