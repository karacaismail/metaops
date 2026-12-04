#!/usr/bin/env python3
"""Decide the next step for pull requests from the approved rule table.

For every open pull request the script returns exactly one decision: the rule
that matched, the work to do and the role that does it. It never returns
"ask the user". The rules live in kurallar.json next to this file.

Usage:
  pr_karar.py <owner/repo> [--pr N] [--json]
  pr_karar.py denetim --commits <commits.json> [--mode rapor|durdur]
  pr_karar.py ana-ci <owner/repo> --pr N
  pr_karar.py review <owner/repo> --pr N [--json]
Needs the gh CLI. The script only reads from GitHub and from the local ProPR API.
"""
import argparse
import collections
import fnmatch
import json
import os
import pwd
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

DEFAULT_DATA_FILES = {
    "BIRLESTIRME_PR_KAYITLARI": ".config/metaops/birlestirme/pr-kayitlari.json",
    "BIRLESTIRME_GECIS_LISTESI": ".config/metaops/birlestirme/gecis-listesi.json",
}

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_FILE = os.environ.get("BIRLESTIRME_KURALLARI", os.path.join(HERE, "kurallar.json"))
PROPR_API = os.environ.get("PROPR_API", "http://localhost:4000/api")

FAILED = {"FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}
PENDING = {"IN_PROGRESS", "QUEUED", "PENDING", "WAITING", "REQUESTED"}
MERGED_PULL_REQUEST = re.compile(r"^Merge pull request #\d+")


def latest_checks(checks):
    """Keep only the latest result of each check name in a statusCheckRollup list (AJA-7034).

    GitHub keeps a cancelled older run next to the newer run of the same check. The REST
    path already asks for `filter=latest`. A check is the workflow name plus the job name,
    or the status context. A group with a missing start time keeps every result.
    """
    def key(check):
        if check.get("context") is not None and check.get("name") is None:
            return ("status", check.get("context"))
        return ("run", check.get("workflowName") or "", check.get("name") or "")

    groups = {}
    for check in checks:
        groups.setdefault(key(check), []).append(check)
    keep = set()
    for group in groups.values():
        times = [check.get("startedAt") for check in group]
        if len(group) == 1 or not all(isinstance(t, str) and t for t in times):
            keep.update(id(check) for check in group)
            continue
        newest = max(times)
        keep.update(id(check) for check in group if check.get("startedAt") == newest)
    return [check for check in checks if id(check) in keep]


def load_settings(path=RULES_FILE):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["settings"]


def path_matches(path, globs):
    for glob in globs:
        root = glob[:-3] if glob.endswith("/**") else glob
        if path == root or path.startswith(root + "/") or fnmatch.fnmatch(path, glob):
            return True
    return False


def is_propr_repository(repo, settings):
    return (repo or "").lower() in {name.lower() for name in settings["propr_repositories"]}


def risky_changed_paths(paths, repo, settings):
    repo = (repo or "").lower()
    repo = settings.get("repository_aliases", {}).get(repo, repo)
    exact_paths = set(settings.get("risky_paths_by_repository", {}).get(repo, ()))
    return {
        path for path in paths
        if path in exact_paths or path_matches(path, settings["risky_paths"])
    }


def forbidden_line(message, patterns):
    for line in message.splitlines():
        for pattern in patterns:
            if re.search(pattern, line.strip(), re.I):
                return line.strip()
    return None


def decision(rule, action, owner, **extra):
    result = {"rule": rule, "action": action, "owner": owner}
    result.update(extra)
    return result


AUDIT_MODES = ("rapor", "durdur")


def commit_violations(commits, settings):
    """Every K-07 and K-08 violation, K-07 first. decide() and the audit both use this code."""
    found = []
    for commit in commits:
        line = forbidden_line(commit.get("message") or "", settings["forbidden_commit_line_patterns"])
        if line:
            found.append(decision("K-07", "Yazar commit mesajındaki yasak satırı siler ve dalı --force-with-lease ile gönderir.", "Geliştirici",
                                  commit=(commit.get("oid") or "")[:8], line=line))
    for commit in commits:
        oid = (commit.get("oid") or "")[:8]
        emails = set(commit.get("author_emails") or [])
        if emails and emails != {settings["allowed_author_email"]}:
            found.append(decision("K-08", "Yazar commit kimliğini düzeltir. Commit başka bir kişinin korunan işiyse PR RTE'ye gider.", "Geliştirici",
                                  commit=oid))
            continue
        committer = commit.get("committer_email")
        if committer and committer != settings["allowed_author_email"]:
            # GitHub writes itself as committer. That is accepted only on the merge commit of a pull request.
            if commit.get("committer_name") == "GitHub" and MERGED_PULL_REQUEST.match(commit.get("message") or ""):
                continue
            if commit.get("committer_name") == "GitHub":
                found.append(decision("K-08", "Bu commit GitHub'ın dal güncelleme düğmesiyle oluştu. Yazar commit'i yerelde yeniden oluşturur. Kod aynı kalırsa kabul düşmez.",
                                      "Geliştirici", commit=oid))
            else:
                found.append(decision("K-08", "Yazar commit'in committer kimliğini düzeltir.", "Geliştirici", commit=oid))
    return found


def commit_from_api(c):
    """One commit from the GitHub REST list, in the shape the rules read."""
    commit = c.get("commit") or {}
    author = commit.get("author") or {}
    committer = commit.get("committer") or {}
    return {"oid": c.get("sha") or "", "message": commit.get("message") or "",
            "author_emails": [author.get("email")], "committer_email": committer.get("email"),
            "committer_name": committer.get("name"), "committed_at": committer.get("date"),
            "parents": [parent.get("sha") for parent in c.get("parents") or []]}


def read_commit_pages(path):
    """`gh api --paginate` writes one JSON array per page. Join the pages into one list."""
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    decoder, pos, commits = json.JSONDecoder(), 0, []
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return commits
        page, pos = decoder.raw_decode(text, pos)
        commits.extend(page if isinstance(page, list) else [page])


def audit(commits_path, mode):
    """Print K-07 and K-08 violations. Return 1 only in "durdur" mode with a violation."""
    settings = load_settings()
    mode = mode or settings.get("commit_audit_mode")
    if mode not in AUDIT_MODES:
        raise SystemExit("Bilinmeyen kip: %r. Kip \"rapor\" ya da \"durdur\" olur." % mode)
    commits = [commit_from_api(c) for c in read_commit_pages(commits_path)]
    found = commit_violations(commits, settings)
    level = "error" if mode == "durdur" else "warning"
    print("Kimlik ve mesaj denetimi. Kip: %s. %d commit denetlendi." % (mode, len(commits)))
    for v in found:
        detail = " Satır: %s" % v["line"] if v.get("line") else ""
        print("::%s title=%s::Commit %s. %s%s" % (level, v["rule"], v["commit"], v["action"], detail))
    if not found:
        print("İhlal yok.")
        return 0
    print("%d ihlal bulundu." % len(found))
    if mode == "durdur":
        return 1
    print("Kip \"rapor\" olduğu için PR durdurulmadı.")
    return 0


# The target name goes into decision texts and GitHub API paths. Anything outside this set is treated as unknown.
# Every part also follows git check-ref-format: no part starts with "." or ends with ".lock", no "..", no trailing ".".
# A branch name also never starts with "-" and is never "HEAD" (git check-ref-format --branch).
_REF_PART = r"(?!\.)(?![A-Za-z0-9._-]*\.lock(?:/|$))[A-Za-z0-9._-]+"
SAFE_REF = re.compile(r"(?!-)(?!HEAD$)(?!.*\.\.)(?!.*\.$)%s(/%s)*" % (_REF_PART, _REF_PART))


def safe_ref(base):
    return isinstance(base, str) and SAFE_REF.fullmatch(base) is not None


def branch_label(base):
    """Agents run decision texts as written. An unsafe name never reaches them."""
    return base if safe_ref(base) else "Hedef"


def blocked_main(base="main"):
    return decision("K-16", "Beklenir. %s dalının CI'ı kırmızı. Committer geri alma PR'ı açar." % branch_label(base), "Committer")


def unverified_base_text(base):
    return "%s denetimleri doğrulanamadı. RTE kaydı inceler." % branch_label(base)


def is_stale(pr):
    """GitHub says BLOCKED for many reasons. Only a real distance to the target branch makes it stale."""
    state = pr.get("merge_state")
    return state == "BEHIND" or (state == "BLOCKED" and pr.get("behind") is True)


def ultrafix_label_expired(labelled_at, max_age_hours):
    if not labelled_at or type(max_age_hours) is not int or max_age_hours <= 0:
        return False
    try:
        added = datetime.fromisoformat(labelled_at.replace("Z", "+00:00"))
        return added.tzinfo is not None and time.time() - added.timestamp() >= max_age_hours * 3600
    except (ValueError, OverflowError, OSError):
        return False


def base_update_pattern(base):
    """The message of a commit that only takes the target branch into the pull request branch.

    K-11 and the author record both use this one definition (AJA-3789, AJA-6639).
    """
    target = re.escape(base)
    return re.compile(
        rf"^(Merge (remote-tracking )?branch '(origin/)?{target}'|Birleştir: origin/{target}(?=\s|,|$))"
    )


def decide(pr, settings, main_ci_red=False):
    """Return the single decision for one pull request. The first matching rule wins.

    `pr` is a plain dict: repo, number, head, base, is_draft, mergeable, merge_state,
    behind, labels, checks, paths, commits, approval_labelled_at, propr_verdict, secops_at_head.
    `main_ci_red` is the CI result of the target branch `base`. The default target is main.
    """
    base = pr.get("base", "main")
    if not safe_ref(base):
        return decision("K-06", "Hedef dalın adı geçersiz. Betik bu adı karar metnine yazmaz. PR RTE'ye gider.", "Team SAFe RTE")
    labels = set(pr.get("labels") or [])
    checks = latest_checks(pr.get("checks") or [])
    paths = pr.get("paths") or []
    legacy = pr.get("legacy_rules", False)
    commits = pr.get("commits") or []

    # A merged or closed pull request has no work. GitHub reports UNKNOWN mergeability for it,
    # so this rule must come before K-06 and every other rule (AJA-3269).
    state = (pr.get("state") or "OPEN").upper()
    if state == "MERGED":
        merge_commit = pr.get("merge_commit") or ""
        return decision("K-19", "PR birleşmiş, iş yok. Birleşme commit'i: %s." % (merge_commit or "bilinmiyor"), "Kimse",
                        merge_commit=merge_commit)
    if state == "CLOSED":
        return decision("K-19", "PR kapalı, iş yok.", "Kimse")

    if pr.get("is_draft"):
        return decision("K-01", "Beklenir. Yazar taslağı bitirir.", "Geliştirici")
    # ProPR keeps this label on the pull request while its Ultrafix loop runs. Only ProPR commits
    # to the branch then (U-4), so no later rule may send anyone to the branch (AJA-4018).
    ultrafix_label = settings.get("ultrafix_label")
    if ultrafix_label and ultrafix_label in labels and is_propr_repository(pr.get("repo"), settings):
        risky = sorted(risky_changed_paths(paths, pr.get("repo"), settings))
        remove_label = "Committer `%s` etiketini kaldırır." % ultrafix_label
        if risky:
            return decision("K-21", "PR, U-3 kuralındaki riskli bir yolu değiştiriyor. " + remove_label,
                            "Committer", paths=risky[:5])
        if ultrafix_label_expired(pr.get("ultrafix_labelled_at"), settings.get("ultrafix_max_age_hours")):
            return decision("K-21", "Etiket süre sınırına ulaştı. " + remove_label, "Committer")
        return decision("K-21", "Ultrafix sürüyor, beklenir. Dala yalnız ProPR commit atar. "
                        "Committer döngüyü durdurmak için `%s` etiketini kaldırır." % ultrafix_label, "Kimse")
    if pr.get("mergeable") == "CONFLICTING" or pr.get("merge_state") == "DIRTY":
        return decision("K-02", "Yazar çakışmayı yerelde `git merge origin/%s` ile çözer ve gönderir. ProPR çakışma çözmez." % base, "Geliştirici")
    red = sorted({c.get("name") or "?" for c in checks if (c.get("conclusion") or "") in FAILED})
    if red:
        return decision("K-03", "Yazar kırmızı denetimi aynı dalda düzeltir.", "Geliştirici", checks=red)
    if any((c.get("status") or "") in PENDING for c in checks):
        return decision("K-04", "Beklenir. Denetim sürüyor.", "Kimse")
    forward = pr.get("forward_fix") or {}
    strict = {"strict": forward["strict"]} if "strict" in forward else {}
    if main_ci_red and not pr.get("restores_green_main") and forward.get("behind"):
        return decision("K-05", "Geliştirici dalı yerelde günceller ve GitHub'a gönderir.",
                        "Geliştirici", command="git merge origin/%s" % base, **strict)
    if main_ci_red and not pr.get("restores_green_main"):
        if forward.get("unreadable"):
            return decision("K-16", "Betik dalı veya CI sonucunu doğrulayamadı. RTE kaydı inceler.",
                            "Team SAFe RTE", **strict)
        if is_stale(pr) or not checks:
            return {**blocked_main(base), **strict}
    # BLOCKED without checks updates the branch only when it is really behind. Otherwise K-06 retries.
    if is_stale(pr) or (not checks and pr.get("merge_state") != "BLOCKED"):
        return decision("K-05", "Dal yerelde `git merge origin/%s` ile güncel %s dalıyla birleştirilir ve GitHub'a gönderilir." % (base, base),
                        "Geliştirici ya da Committer",
                        limit="Bir depoda aynı anda en çok %d dal güncellenir." % settings["max_branch_updates_per_repository"])
    if (pr.get("merge_state") == "UNKNOWN" or pr.get("mergeable") == "UNKNOWN"
            or (pr.get("merge_state") == "BLOCKED" and (pr.get("behind") is None or not checks))):
        return decision("K-06", "Betik 10 dakika sonra yeniden çalıştırılır. Üçüncü denemede PR RTE'ye gider.", "Kimse, sonra RTE")
    violations = commit_violations(commits, settings)
    if violations:
        return violations[0]
    risky = sorted(
        risky_changed_paths(paths, pr.get("repo"), settings)
        | set(forward.get("deleted_sensitive") or [])
    )
    if risky and settings["security_label"] not in labels:
        return decision("K-09", "SecOps PR'ı inceler. Uygunsa `%s` etiketini koyar." % settings["security_label"], "SecOps", paths=risky[:5])
    # The label stays on the pull request when a new commit arrives. Only the status of the
    # newest commit proves that SecOps saw it. An unread status counts as no approval (AJA-3989).
    if risky and pr.get("secops_at_head") is not True:
        return decision("K-09", "SecOps PR'ın son commit'ini inceler. Uygunsa onayı `secops_onay.py` aracıyla yazar.",
                        "SecOps", paths=risky[:5])
    acceptance = None if legacy else pr.get("committer_acceptance")
    if acceptance == "unknown":
        return decision("K-18", "Paperclip yazar ya da kabul kaydını doğrulayamadı. RTE kaydı inceler.", "Team SAFe RTE")
    if acceptance == "stale":
        return decision("K-11", "QA ve diğer takımın Committer'ı güncel commit'i yeniden inceler.", "QA, sonra diğer takımın Committer'ı")
    if acceptance == "accepted" and pr.get("qa_at_head") is False:
        return decision("K-10", "QA güncel commit'i dener ve sonucu yazar.", "QA")
    if acceptance == "missing":
        return decision("K-10", "QA dener. Diğer takımın Committer'ı Paperclip'e kabulü yazar.", "QA, sonra diğer takımın Committer'ı")
    if settings["approval_label"] not in labels:
        return decision("K-10", "QA PR'ı dener. QA geçerse Committer inceler ve `%s` etiketini koyar." % settings["approval_label"], "QA, sonra Committer")
    labelled_at = pr.get("approval_labelled_at") or ""
    base_update = base_update_pattern(base)
    later = [
        commit for commit in commits
        if (commit.get("committed_at") or "") > labelled_at
        and not base_update.match(commit.get("message") or "")
    ]
    if acceptance != "accepted" and labelled_at and later:
        return decision("K-11", "Kabul düştü. QA ve Committer yeni commit'i yeniden kabul eder.", "QA, sonra Committer",
                        commit=(later[-1].get("oid") or "")[:8])

    merge_command = "gh pr merge %s -R %s --merge --match-head-commit %s" % (pr["number"], pr["repo"], pr.get("head") or "")
    in_propr = is_propr_repository(pr["repo"], settings)
    protected = any(path_matches(p, settings["propr_protected_paths"]) for p in paths)
    if in_propr and not protected and pr.get("propr_verdict") not in (None, "ready", "unavailable"):
        return decision("K-12", "Yazar ProPR'ın yazdığı nedeni giderir.", "Geliştirici", propr_verdict=pr.get("propr_verdict"))
    restores = bool(pr.get("restores_green_main"))
    allow_forward_fix = not legacy and forward.get("verified") is True
    if main_ci_red and not restores and not allow_forward_fix:
        return {**(pr.get("revert_decision") or blocked_main(base)), **strict}
    # A verified revert can restore the target branch with scoped corrections.
    note = ("%s dalı kırmızı. Bu PR son yeşil içeriği temel alarak %s dalını onarır. " % (base, base)) if main_ci_red and restores else ""
    one_step = " Committer birleşme adımındaki beş işi tek çalışmada sırayla yapar."
    pr = {**pr, "board_repository": is_board_repository(pr["repo"], settings)}
    gh_merge = merge_steps(pr, base, "Committer PR'ı birleştirir: `gh pr merge %s -R %s --merge --match-head-commit <son commit>`. "
                           "Dal 1. işte güncellenmediyse son commit %s olur." % (pr["number"], pr["repo"], pr.get("head") or ""))
    if not in_propr or protected or (main_ci_red and allow_forward_fix):
        return decision("K-14", note + "Committer PR'ı gh ile birleştirir." + one_step, "Committer",
                        command=merge_command, steps=gh_merge, **strict)
    if settings.get("propr_merge_access") != "ready":
        return decision("K-15", note + "Committer PR'ı gh ile birleştirir. ProPR'ın birleştirme erişimi henüz bağlı değil." + one_step,
                        "Committer", command=merge_command, steps=gh_merge)
    return decision("K-13", note + "Committer birleştirmeyi ProPR'a yaptırır." + one_step, "Committer", tool="ProPR",
                    steps=merge_steps(pr, base, "Committer PR'ı birleştirir. Birleştirmeyi ProPR yapar."))


REVIEW_COMMAND = re.compile(r"^/review(?:\s|$)")
REVIEW_FINDING = re.compile(r"\[(P\d)\]")


def is_review_request(body):
    return bool(REVIEW_COMMAND.match((body or "").strip()))


def review_rounds(comments):
    """R-1 counts every `/review` comment on the pull request as one round."""
    return sum(1 for c in comments if is_review_request(c.get("body")))


def last_round_levels(comments):
    """Finding levels (P0..P3) written after the last `/review` comment.

    Returns None when the last round has no answer yet, and an empty set when the
    answer has no finding.
    """
    last = max((i for i, c in enumerate(comments) if is_review_request(c.get("body"))), default=None)
    if last is None:
        return set()
    # Only ProPR answers a round. A QA note that quotes an old finding does not count.
    answers = [c for c in comments[last + 1:] if "propr" in (c.get("author") or "").lower()]
    if not answers:
        return None
    return {level for c in answers for level in REVIEW_FINDING.findall(c.get("body") or "")}


def review_decision(comments, settings):
    """R-1 and R-2: may an agent write a new `/review` comment on this pull request?"""
    limit = settings["review_round_limit"]
    ceiling = settings["review_round_max"]
    extra = set(settings["review_extra_round_levels"])
    count = review_rounds(comments)
    levels = last_round_levels(comments)
    shown = ", ".join(sorted(levels)) if levels else "yok"
    found = {"rounds": count, "levels": sorted(levels or ())}
    if levels is None:
        return decision("R-2", "Son /review turunun sonucu henüz gelmedi. Bu PR'da %d tur var. "
                        "Yeni /review yazılmaz. Geliştirici sonucu bekler. Sonra bütün bulguları birlikte düzeltir." % count,
                        "Geliştirici", review_allowed=False, **found)
    if count < limit:
        return decision("R-2", "Bu PR'da %d /review turu var. Son turun bulguları: %s. "
                        "Geliştirici önce turun bütün bulgularını düzeltir. Sonra tek bir /review yazar." % (count, shown),
                        "Geliştirici", review_allowed=True, **found)
    serious = levels & extra
    if count >= ceiling:
        if serious:
            return decision("R-1", "Bu PR'da %d /review turu var. Tavan %d turdur. Son turda %s bulgusu sürüyor. "
                            "Yeni /review yazılmaz. RTE PR'ın yolunu seçer." % (count, ceiling, shown),
                            "Team SAFe RTE", review_allowed=False, **found)
        return decision("R-1", "Bu PR'da %d /review turu var. Tavan %d turdur. Son turun bulguları: %s. "
                        "Bu yüzden yeni /review yazılmaz. Geliştirici P3 bulgularını ayrı bir işe yazar. "
                        "PR kendi kabul ölçütüyle değerlendirilir." % (count, ceiling, shown),
                        "Geliştirici", review_allowed=False, **found)
    if serious:
        return decision("R-1", "Bu PR'da %d /review turu var. Son turda %s bulgusu var. "
                        "Geliştirici bütün bulguları düzeltir. Sonra son bir /review yazar. "
                        "Yorumda \"Neden:\" satırı bulunur. Bu tur son turdur." % (count, shown),
                        "Geliştirici", review_allowed=True, **found)
    return decision("R-1", "Bu PR'da %d /review turu var. Son turun bulguları: %s. "
                    "Bu yüzden yeni /review yazılmaz. Geliştirici P3 bulgularını ayrı bir işe yazar. "
                    "PR kendi kabul ölçütüyle değerlendirilir." % (count, shown),
                    "Geliştirici", review_allowed=False, **found)


def merge_steps(pr, base, merge_work):
    """The single merge step of K-13, K-14 and K-15 (AJA-6318).

    Nothing is opened after the merge. The Committer does all five tasks in one run.
    """
    repo, number = pr["repo"], pr["number"]
    return [
        "Committer dalı `git merge origin/%s` ile günceller ve gönderir. Dal güncelse bu iş atlanır. "
        "Çakışma çıkarsa Committer durur ve PR yazara döner (K-02)." % base,
        "Committer birleşmiş hâlin CI sonucunun yeşil olduğunu denetler: "
        "`gh pr checks %s --repo %s --watch --fail-fast`. Sonuç kırmızıysa Committer durur ve PR yazara döner (K-03)."
        % (number, repo),
        merge_work,
        "Committer %s dalının CI sonucunu denetler. Komut birleşme commit'inin bütün denetimleri bitene kadar bekler: "
        "`python3 -I %s ana-ci %s --pr %s`. Sonuç kırmızıysa Committer geri alma PR'ı açar (K-16). "
        "Sonuç bilinmiyorsa Committer komutu yeniden çalıştırır." % (base, TOOL_PATH, repo, number),
        "Committer sürüm notu satırını aynı çalışmada ekler. Bu iş için ayrı iş açılmaz." + board_record(pr),
    ]


TOOL_PATH = "/Users/w6x/Documents/metaops/birlestirme/pr_karar.py"
# Same line as the product check (atonota/corecore PR #227, AJA-6306).
REQUIREMENT_LINE = re.compile(r"Gereksinim:[ \t]+(?:(G-[0-9]+)|yok,[ \t]+(\S.*))")


def requirement_line(body):
    """Requirement ids and the "yok" reason from the PR description."""
    ids, reason = [], None
    for line in (body or "").splitlines():
        match = REQUIREMENT_LINE.fullmatch(line.strip())
        if match and match.group(1):
            ids.append(match.group(1))
        elif match and reason is None:
            reason = match.group(2).strip()
    return ids, (None if ids else reason)


def is_board_repository(repo, settings):
    repo = (repo or "").lower()
    repo = settings.get("repository_aliases", {}).get(repo, repo)
    return repo in {name.lower() for name in settings.get("board_repositories", ())}


def board_record(pr):
    """P-1: the board record of a product PR is part of the fifth task (AJA-6303 D)."""
    if not pr.get("board_repository"):
        return ""
    ids, reason = requirement_line(pr.get("body"))
    if ids:
        return (" Committer pano kaydını da aynı çalışmada yazar. Ayrı iş açılmaz. Pano frappesetup deposundaki "
                "`src/data/task-board.json` dosyasıdır. Gereksinim: %s. Kalem \"Bitti\" olursa kanıt birleşme commit'i "
                "ve depoda var olan test dosyasıdır. Kanıt yoksa kalem \"Sürüyor\" kalır." % ", ".join(ids))
    if reason:
        return " Pano kaydı yazılmaz. PR gereksinim bağı taşımaz. Neden: %s." % reason
    return (" PR açıklamasında geçerli \"Gereksinim:\" satırı yok. Pano kaydı yazılmaz. "
            "Committer bu birleşmeyi gereksinim bağı olmayan birleşme olarak sayar.")


def stale_copy_decision(status):
    """K-20: only a verified current copy can make a decision."""
    state = (status or {}).get("state")
    if state == "current":
        return None
    if state == "behind":
        return decision("K-20", "Betiğin kopyası eski. Kopya origin/main dalının gerisinde. Betik karar vermez. RTE kopyayı günceller ve betiği yeniden çalıştırır.",
                        "Team SAFe RTE")
    if state == "modified":
        return decision("K-20", "Betiğin klasöründe yerel değişiklik var. Betik karar vermez. RTE kopyayı inceler.",
                        "Team SAFe RTE")
    return decision("K-20", "Betik kopyanın yerini veya origin/main ile uyumunu doğrulayamadı. Betik karar vermez. RTE kopyayı inceler.",
                    "Team SAFe RTE")


# ---- Reading the real state. Everything below talks to gh or ProPR. ----

# Git reads these before -C. An inherited value would point the check at another repository.
GIT_LOCATION_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                          "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES")


GIT_CONFIG_VARIABLES = ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM")
GIT_CONFIG_PREFIXES = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")


def copy_status(directory=HERE):
    """Verify the rule directory against the live main branch on its origin remote.

    Returns a state (current, behind, modified or unreadable) and verified commit IDs when available.
    """
    env = {
        key: value for key, value in os.environ.items()
        if key not in GIT_LOCATION_VARIABLES + GIT_CONFIG_VARIABLES
        and not key.startswith(GIT_CONFIG_PREFIXES)
    }
    env["GIT_TERMINAL_PROMPT"] = "0"
    directory = os.path.abspath(directory)
    expected_root, rule_directory = os.path.split(directory)

    def git(*args):
        return subprocess.run(["git", "-C", directory, *args], capture_output=True, text=True, env=env, timeout=60)

    try:
        root = git("rev-parse", "--show-toplevel")
        if root.returncode or os.path.realpath(root.stdout.rstrip("\n")) != os.path.realpath(expected_root):
            return {"state": "unreadable"}
        dirty = git("status", "--porcelain=v1", "--untracked-files=all", "--", ".")
        if dirty.returncode:
            return {"state": "unreadable"}
        if dirty.stdout:
            return {"state": "modified"}

        head = git("rev-parse", "--verify", "HEAD^{commit}")
        remote = git("ls-remote", "--exit-code", "origin", "refs/heads/main")
        head_sha = head.stdout.strip()
        fields = remote.stdout.split()
        remote_sha = fields[0] if remote.returncode == 0 and len(fields) == 2 else ""
        if head.returncode or not SHA.fullmatch(head_sha) or not SHA.fullmatch(remote_sha):
            return {"state": "unreadable"}
        status = {"head": head_sha, "origin_main": remote_sha}
        if remote_sha == head_sha:
            return {"state": "current", **status}
        # The newest main commit is not in this copy at all: the copy is behind.
        if git("cat-file", "-e", remote_sha + "^{commit}").returncode != 0:
            return {"state": "behind", **status}
        ancestor = git("merge-base", "--is-ancestor", remote_sha, head_sha).returncode
        if ancestor == 1:
            return {"state": "behind", **status}
        if ancestor == 0:
            diff = git("diff", "--quiet", "--no-ext-diff", "--no-textconv",
                       remote_sha, head_sha, "--", f":(top,literal){rule_directory}").returncode
            if diff in (0, 1):
                return {"state": "modified" if diff else "current", **status}
    except (OSError, subprocess.SubprocessError):
        return {"state": "unreadable"}
    return {"state": "unreadable", **status}


def gh(*args):
    last = None
    for _ in range(3):
        last = subprocess.run(["gh", *args], capture_output=True, text=True)
        if last.returncode == 0:
            return json.loads(last.stdout or "null")
    raise SystemExit("gh hata verdi: " + last.stderr[:300])


def gh_token():
    return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()


def propr_verdict(repo, number, token):
    request = urllib.request.Request("%s/pull-requests/%s/readiness?repository=%s" % (PROPR_API, number, repo),
                                     headers={"Authorization": "Bearer " + token})
    try:
        return json.load(urllib.request.urlopen(request, timeout=30)).get("verdict")
    except Exception:
        return "unavailable"


def label_time(repo, number, label):
    pages = gh("api", "repos/%s/issues/%s/events" % (repo, number), "--paginate", "--slurp")
    events = (event for page in pages for event in page)
    times = [e["created_at"] for e in events if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == label]
    return max(times) if times else None


def check_ref(base):
    if not safe_ref(base):
        raise ValueError("Hedef dalın adı geçersiz.")
    return base


def base_is_red(repo, base="main"):
    """CI result of the newest commit on the target branch: True, False or None when not verified."""
    check_ref(base)
    branch = gh("api", f"repos/{repo}/branches/{base}")
    head = branch["commit"]["sha"]
    if not SHA.fullmatch(head):
        raise ValueError("Hedef dalın commit kodu geçersiz.")
    return {"red": True, "green": False}.get(ci_state(commit_checks(repo, head)))


def ci_state(checks):
    """red, green, pending (not started or running) or unknown for one commit."""
    outcomes = {(run["conclusion"] or "").upper() for run in checks}
    if outcomes & FAILED:
        return "red"
    if not checks or any(run["status"] != "completed" for run in checks):
        return "pending"
    if "SUCCESS" not in outcomes or not outcomes <= {"SUCCESS", "SKIPPED", "NEUTRAL"}:
        return "unknown"
    return "green"


def main_ci_after_merge(repo, number, limit=540, pause=15):
    """Fourth task of the merge step: wait for every check of the merge commit.

    0 green, 1 red, 2 unknown. The newest run on the branch is not used: it may
    belong to the commit before the merge.
    """
    view = gh("pr", "view", str(number), "-R", repo, "--json", "state,mergeCommit,baseRefName")
    sha = (view.get("mergeCommit") or {}).get("oid") or ""
    if view.get("state") != "MERGED" or not SHA.fullmatch(sha):
        print("PR #%s birleşmemiş ya da birleşme commit'i okunamadı. Sonuç bilinmiyor." % number)
        return 2
    base = view.get("baseRefName") or "main"
    deadline = time.monotonic() + limit
    while True:
        try:
            state = ci_state(commit_checks(repo, sha))
        except READ_ERRORS:
            state = "pending"
        if state == "green":
            print("%s dalı yeşil. Birleşme commit'i %s denetimlerini geçti." % (base, sha[:8]))
            return 0
        if state == "red":
            print("%s dalı kırmızı. Birleşme commit'i %s denetimde kaldı. Committer geri alma PR'ı açar (K-16)." % (base, sha[:8]))
            return 1
        if state == "unknown" or time.monotonic() >= deadline:
            print("Birleşme commit'i %s denetimleri bitmedi ya da okunamadı. Sonuç bilinmiyor." % sha[:8])
            return 2
        time.sleep(pause)


def main_is_red(repo):
    return base_is_red(repo, "main")


READ_ERRORS = (SystemExit, OSError, KeyError, ValueError, TypeError, AttributeError)


def red_for_base(repo, base, cache):
    """Read each target branch once. Unreadable CI stays unknown."""
    if base not in cache:
        try:
            cache[base] = base_is_red(repo, base)
        except READ_ERRORS:
            cache[base] = None
    return cache[base]


def behind_base(repo, base, head):
    """True when the head misses commits of the target branch. None when GitHub does not answer."""
    try:
        distance = gh("api", f"repos/{repo}/compare/{check_ref(base)}...{head}")["behind_by"]
        # bool is an int in Python and a negative distance is impossible. Both stay unknown.
        if type(distance) is not int or distance < 0:
            return None
        return distance > 0
    except READ_ERRORS:
        return None


BAD_RUN = {"failure", "cancelled", "timed_out", "startup_failure", "action_required"}


def last_green_main_sha(runs):
    """Newest main commit whose completed runs include a success and no failed or cancelled run."""
    by_commit = {}
    for run in runs:
        by_commit.setdefault(run.get("head_sha"), []).append(run.get("conclusion"))
    for sha, conclusions in by_commit.items():
        if sha and "success" in conclusions and not BAD_RUN.intersection(conclusions):
            return sha
    return None


def tree_of(repo, sha):
    return (gh("api", "repos/%s/git/commits/%s" % (repo, sha)).get("tree") or {}).get("sha")


def last_green_main(repo, base="main"):
    check_ref(base)
    runs = gh("api", "repos/%s/actions/runs?branch=%s&status=completed&per_page=40" % (repo, base)).get("workflow_runs") or []
    sha = last_green_main_sha(runs)
    return (sha, tree_of(repo, sha)) if sha else (None, None)


def comparison_paths(comparison, *, allow_added):
    files = comparison["files"]
    # GitHub returns at most 300 files. At the limit, completeness is unknown.
    if comparison["behind_by"] != 0 or not isinstance(files, list) or len(files) >= 300:
        raise ValueError("Dosya karşılaştırması eksik.")
    paths = set()
    for file in files:
        if file["status"] in {"added", "copied"} and not allow_added:
            raise ValueError("Düzeltme yeni dosya ekliyor.")
        paths.add(file["filename"])
        if file["status"] == "renamed":
            paths.add(file["previous_filename"])
    return paths


SECOPS_CONTEXT = "secops/approval"


def secops_description(number, base):
    """The text secops_onay.py writes on the status. It ties the approval to one pull request and target."""
    return "SecOps onayı: PR #%d, hedef %s" % (number, base)


def secops_at_head(pr, label):
    """True only when SecOps approved the newest commit of this pull request.

    A commit status belongs to one commit, so a commit pushed after the approval never carries it.
    Commit dates and label times are not read. Any unreadable answer means no approval.
    """
    if label not in pr["labels"]:
        return False
    try:
        status = gh("api", "repos/%s/commits/%s/status?per_page=100" % (pr["repo"], pr["head"]))
        statuses = status["statuses"]
        # The combined status lists the newest status of each name. A cut list proves nothing.
        if status["sha"] != pr["head"] or type(statuses) is not list:
            return False
        if type(status["total_count"]) is not int or status["total_count"] != len(statuses):
            return False
        approvals = [item for item in statuses if item["context"] == SECOPS_CONTEXT]
        return (len(approvals) == 1 and approvals[0]["state"] == "success"
                and approvals[0]["description"] == secops_description(pr["number"], pr.get("base", "main")))
    except READ_ERRORS:
        return False


def restores_green_main(pr, green, base="main", *, settings=None):
    """Return True for a verified revert, a K-16 decision for a blocked correction, or False."""
    repo, head = pr["repo"], pr["head"]
    try:
        if not safe_ref(base):
            return False
        green_sha, green_tree = green
        if not green_tree:
            return False
        root = f"repos/{repo}"
        main = gh("api", f"{root}/branches/{base}")["commit"]["sha"]
        comparison = gh("api", f"{root}/compare/{main}...{head}")
        if comparison["behind_by"] != 0:
            return False
        if tree_of(repo, head) == green_tree:
            return True
        commits = comparison["commits"]
        pr_commits = {commit["oid"] for commit in pr["commits"]}
        if len(commits) != comparison["total_commits"] or not any(
            commit["sha"] in pr_commits and commit["commit"]["tree"]["sha"] == green_tree
            for commit in commits
        ):
            return False
        checks = commit_checks(repo, head)
        if not checks or any(
            (check["status"], check["conclusion"]) != ("completed", "success") for check in checks
        ):
            return False
        main_paths = comparison_paths(gh("api", f"{root}/compare/{green_sha}...{main}"), allow_added=True)
        correction = gh("api", f"{root}/compare/{green_sha}...{head}")
        if not comparison_paths(correction, allow_added=False) <= main_paths:
            return False
        ci_inputs = protected_ci_inputs(repo)
        if not ci_inputs:
            return False
        files_with_paths = [
            (file, (file["filename"], file.get("previous_filename", file["filename"])))
            for file in correction["files"]
        ]
        if any(path_matches(path, CI_PATHS) for _, paths in files_with_paths for path in paths):
            return False
        sensitive_files = []
        protected_inputs = set()
        for file, paths in files_with_paths:
            inputs = {path for path in paths if path_matches(path, ci_inputs)}
            if inputs or any(path_matches(path, TEST_PATHS) for path in paths):
                if file["status"] in {"removed", "renamed"}:
                    return False
                sensitive_files.append(file)
                protected_inputs.update(inputs)
        if weakens_checks(sensitive_files, ()):
            return False
        if gh("api", f"{root}/branches/{base}")["commit"]["sha"] != main:
            return False
        if protected_inputs:
            if settings is None:
                return False
            label = settings["security_label"]
            if not secops_at_head(pr, label):
                return decision(
                    "K-16", "Beklenir. Düzeltmeli geri alma korunan CI girdisine dokunuyor. "
                    "SecOps farkı inceler. Uygunsa `%s` etiketini koyar." % label,
                    "SecOps", paths=sorted(protected_inputs),
                )
        return True
    except (SystemExit, OSError, KeyError, ValueError, TypeError, AttributeError):
        return False


SHA = re.compile(r"[0-9a-f]{40}")
REPOSITORY_RENAMES = {
    "metafrappe/backend": "atonota/corecore",
    "metafrappe/frontend": "atonota/corecore-web",
    "metafrappe/safeboard": "atonota/safeboard",
}
CI_PATHS = (".github/**", ".propr/**", ".circleci/**", ".gitlab-ci.yml", "Jenkinsfile",
            "Makefile", "**/Makefile", "package.json", "**/package.json", "pyproject.toml",
            "**/pyproject.toml", "pytest.ini", "**/pytest.ini", "tox.ini", "**/tox.ini",
            "setup.cfg", "**/setup.cfg", "conftest.py", "**/conftest.py",
            "playwright.config.*", "**/playwright.config.*", "vitest.config.*", "**/vitest.config.*")
TEST_BYPASS = re.compile(
    r"\b(?:skip\w*|xfail|todo|only|noqa|nosec)\b|pytestmark|continue-on-error",
    re.IGNORECASE,
)
TEST_PATHS = ("tests/**", "**/tests/**", "**/test/**", "test/**", "test_*.py",
              "**/test_*.py", "*.test.*", "*.spec.*", "**/*.test.*", "**/*.spec.*")


def agent_comment_has_provenance(item, read_run):
    if item.get("authorUserId"):
        return False
    delegate = item.get("onBehalfOfUserId")
    if not delegate:
        return True
    run_id = item.get("createdByRunId")
    if delegate != "local-board" or not isinstance(run_id, str) or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", run_id):
        return False
    run = read_run(run_id)
    if not isinstance(run, dict):
        return False
    # A run can post a marker on an issue other than the one that started it.
    return (run.get("id") == run_id and run.get("companyId") == item["companyId"]
            and run.get("agentId") == item["authorAgentId"])


def read_heartbeat_run(api, token, run_id):
    request = urllib.request.Request(
        f"{api.rstrip('/')}/api/heartbeat-runs/{run_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    except ValueError:
        return None


def marker_repository_names(repo):
    current = REPOSITORY_RENAMES.get(repo, repo)
    return [current, *(old for old, new in REPOSITORY_RENAMES.items() if new == current)]


def committer_acceptance(api, token, company, issue, repo, number, head, teams, author=None,
                         author_head=None):
    """Accept only an exact comment by an authenticated agent from the other team.

    `author_head` is the commit the author line names. It differs from `head` only when every
    later commit takes the target branch and changes nothing else (AJA-6639).
    """
    author_head = head if author_head is None else author_head
    if (not SHA.fullmatch(head) or not SHA.fullmatch(author_head)
            or not re.fullmatch(r"[a-zA-Z0-9-]+", issue)):
        return "unknown"
    request = urllib.request.Request(
        f"{api.rstrip('/')}/api/issues/{issue}/comments",
        headers={"Authorization": f"Bearer {token}"},
    )
    team_of = {agent: team for team, agents in teams.items() for agent in agents}
    if len(team_of) != sum(map(len, teams.values())):
        return "unknown"
    repo_pattern = "|".join(re.escape(name) for name in marker_repository_names(repo))
    marker = re.compile(rf"(PR-YAZAR|PR-KABUL) (?:{repo_pattern})#{re.escape(str(number))} ([0-9a-f]{{40}})")

    def read_run(run_id):
        return read_heartbeat_run(api, token, run_id)

    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            comments = json.load(response)
        records = []
        for item in comments:
            if (item["companyId"] != company or item["issueId"] != issue
                    or item.get("deletedAt") or item["authorType"] != "agent"):
                continue
            match = marker.fullmatch(item["body"].strip())
            if match and agent_comment_has_provenance(item, read_run):
                if author is not None and match[1] == "PR-YAZAR" and (
                    not item.get("createdAt") or item["createdAt"] != item.get("updatedAt")
                ):
                    continue
                records.append((item["authorAgentId"], *match.groups()))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return "unknown"
    authors = {agent for agent, action, sha in records if action == "PR-YAZAR" and sha == author_head}
    if len(authors) != 1 or (author is not None and authors != {author}):
        return "unknown"
    author = authors.pop()
    if author not in team_of:
        return "regular"
    if not (set(teams) - {team_of[author]}):
        return "unknown"
    votes = [sha for agent, action, sha in records if action == "PR-KABUL"
             and agent in team_of and team_of[agent] != team_of[author]]
    if head in votes:
        return "accepted"
    if votes:
        return "stale"
    return "missing" if any(action == "PR-KABUL" for _, action, _ in records) else "unknown"


def data_file_path(variable):
    path = os.environ.get(variable)
    if path is None:
        home = pwd.getpwuid(os.getuid()).pw_dir
        path = os.path.join(home, DEFAULT_DATA_FILES[variable])
    if not os.path.isabs(path):
        raise ValueError(f"{variable} requires an absolute path")
    return path


def trusted_registry():
    with open(data_file_path("BIRLESTIRME_PR_KAYITLARI"), encoding="utf-8") as source:
        return json.load(source)


def protected_ci_inputs(repo):
    try:
        paths = trusted_registry()["ci_inputs"][repo]
        if isinstance(paths, list) and paths and all(
                isinstance(path, str) and path.strip() for path in paths):
            return tuple(paths)
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return ()


def check_aliases(repo):
    """Trusted map from a check name on the target branch to its name on a pull request."""
    try:
        names = trusted_registry()["check_aliases"][repo]
        # Two branch names for one pull request name would let one green check stand for both.
        if (isinstance(names, dict) and len(set(names.values())) == len(names) and all(
                isinstance(name, str) and name.strip() for pair in names.items() for name in pair)):
            return dict(names)
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return {}


def comparison_entries(comparison, merge_base):
    """Changed files of one GitHub comparison, keyed by path. A rename also lists its old path."""
    files = comparison["files"]
    # GitHub returns at most 300 files. At the limit, completeness is unknown.
    if comparison["merge_base_commit"]["sha"] != merge_base or not isinstance(files, list) or len(files) >= 300:
        raise ValueError("Dosya karşılaştırması eksik.")
    entries = {}
    for file in files:
        entry = (file["status"], file["sha"], file.get("previous_filename"))
        for path in {file["filename"], file.get("previous_filename") or file["filename"]}:
            if entries.setdefault(path, entry) != entry:
                raise ValueError("Dosya karşılaştırması tutarsız.")
    return entries


def takes_only_base(repo, base, previous, taken, merged):
    """True when `merged` adds nothing but the target branch commit `taken` to `previous`.

    The work of the branch must be the same before and after the merge, file by file. No file of
    that work may also change on the target branch. A resolved conflict breaks one of the two.
    """
    root = f"repos/{repo}/compare"
    if gh("api", f"{root}/{check_ref(base)}...{taken}")["ahead_by"] != 0:
        return False  # The second parent is not on the target branch.
    before = gh("api", f"{root}/{taken}...{previous}")
    common = before["merge_base_commit"]["sha"]
    own = comparison_entries(before, common)
    kept = comparison_entries(gh("api", f"{root}/{taken}...{merged}"), taken)
    arrived = comparison_entries(gh("api", f"{root}/{previous}...{taken}"), common)
    return own == kept and not set(own) & set(arrived)


def author_record_survives(pr, recorded):
    """True when the recorded head is an ancestor of the pull request head and every commit
    in between only takes the target branch (AJA-6639). Any doubt keeps K-18."""
    try:
        if not SHA.fullmatch(recorded) or not SHA.fullmatch(pr["head"]):
            return False
        base = pr.get("base", "main")
        update = base_update_pattern(base)
        commits = {commit["oid"]: commit for commit in pr.get("commits") or []}
        merges, tip = [], pr["head"]
        # Walk the first parents back to the recorded head. Nothing is read from GitHub here.
        while tip != recorded:
            commit = commits.pop(tip)
            previous, taken = commit["parents"]
            if not update.match(commit.get("message") or "") or not SHA.fullmatch(taken):
                return False
            merges.append((previous, taken, tip))
            tip = previous
        return all(takes_only_base(pr["repo"], base, *merge) for merge in merges)
    except READ_ERRORS:
        return False


def paperclip_evidence(pr, settings):
    # The operator supplies the author/issue mapping independently of PR contents.
    try:
        record = trusted_registry()[f"{pr['repo']}#{pr['number']}"]
        author = record["author_agent_id"]
        if not isinstance(author, str) or not author:
            return "unknown"
        # A branch update moves the head. The record stays valid when nothing else changed.
        if record["head"] != pr["head"] and not author_record_survives(pr, record["head"]):
            return "unknown"
        return committer_acceptance(
            os.environ["PAPERCLIP_API_URL"], os.environ["PAPERCLIP_API_KEY"],
            os.environ["PAPERCLIP_COMPANY_ID"], record["issue_id"],
            pr["repo"], pr["number"], pr["head"], settings["committer_teams"], author,
            author_head=record["head"],
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "unknown"


def unique_entries(pairs):
    entries = dict(pairs)
    if len(entries) != len(pairs):
        raise ValueError("Duplicate transition entry")
    return entries


def load_transition_list():
    try:
        with open(data_file_path("BIRLESTIRME_GECIS_LISTESI"), encoding="utf-8") as source:
            entries = json.load(source, object_pairs_hook=unique_entries)
        if isinstance(entries, dict) and all(
            re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+#[1-9][0-9]*", key)
            and isinstance(sha, str) and SHA.fullmatch(sha)
            for key, sha in entries.items()
        ):
            return entries
    except (OSError, KeyError, ValueError):
        pass
    return {}


def apply_paperclip_evidence(pr, settings, transition=None):
    if transition is None:
        transition = load_transition_list()
    head = pr["head"]
    pr["legacy_rules"] = bool(
        isinstance(head, str) and SHA.fullmatch(head)
        and transition.get(f"{pr['repo']}#{pr['number']}") == head
    )
    if not pr["legacy_rules"]:
        pr["committer_acceptance"] = paperclip_evidence(pr, settings)
        if pr["committer_acceptance"] == "accepted":
            pr["qa_at_head"] = qa_at_head(pr)


def weakens_checks(files, ci_inputs):
    """Reject CI edits and test changes that remove lines or add skip markers."""
    if any(path_matches(path, CI_PATHS + ci_inputs) for file in files
           for path in (file["filename"], file.get("previous_filename", file["filename"]))):
        return True
    for file in files:
        old = file.get("previous_filename", file["filename"])
        new = file["filename"]
        patch = file.get("patch")
        if not patch:
            return True
        # GitHub can omit or truncate patches. Check both counters before using the patch.
        added = [line[1:] for line in patch.splitlines() if line.startswith("+")]
        removed = [line[1:] for line in patch.splitlines() if line.startswith("-")]
        if (len(added) != file["additions"] or len(removed) != file["deletions"]):
            return True
        if path_matches(old, TEST_PATHS) or path_matches(new, TEST_PATHS):
            if removed or any(TEST_BYPASS.search(line) for line in added):
                return True
    return False


def commit_checks(repo, sha):
    data = gh("api", f"repos/{repo}/commits/{sha}/check-runs?filter=latest&per_page=100")
    runs = data["check_runs"]
    if data["total_count"] != len(runs) or any(run["head_sha"] != sha for run in runs):
        raise ValueError("Denetim kaydı eksik.")
    legacy = gh("api", f"repos/{repo}/commits/{sha}/status?per_page=100")
    statuses = legacy["statuses"]
    if legacy["sha"] != sha or legacy["total_count"] != len(statuses):
        raise ValueError("Durum kaydı eksik.")
    return runs + [
        {"name": status["context"], "app": {"id": None},
         "status": "in_progress" if status["state"] == "pending" else "completed",
         "conclusion": "failure" if status["state"] == "error" else status["state"]}
        for status in statuses
    ]


GREEN_OR_NOT_RUN = {"success", "skipped", "neutral"}


def forward_fix_evidence(pr, ci_inputs=(), aliases=None):
    """Read GitHub evidence for a forward fix. Unreadable evidence routes K-16 to RTE."""
    repo, head, number = pr["repo"], pr["head"], pr["number"]
    base = pr.get("base", "main")
    evidence = {}
    try:
        if not SAFE_REF.fullmatch(base or ""):
            return {}
        if not SHA.fullmatch(head):
            return {"unreadable": True}
        root = f"repos/{repo}"
        branch = gh("api", f"{root}/branches/{base}")
        main = branch["commit"]["sha"]
        if not SHA.fullmatch(main):
            return {"unreadable": True}
        behind = gh("api", f"{root}/compare/{main}...{head}")["behind_by"]
        if type(behind) is not int or behind < 0:
            return {"unreadable": True}
        rules = gh("api", f"{root}/rules/branches/{base}")
        protections = [rule["parameters"] for rule in rules if rule["type"] == "required_status_checks"]
        required = [(check["context"], check.get("integration_id"))
                    for policy in protections for check in policy["required_status_checks"]]
        classic_summary = branch["protection"].get("required_status_checks") or {}
        strict = False
        if classic_summary and classic_summary.get("enforcement_level") != "off":
            classic = gh("api", f"{root}/branches/{base}/protection/required_status_checks")
            strict = classic["strict"]
            required.extend((check["context"], (check.get("app_id") if check.get("app_id") != -1 else None)) for check in classic.get("checks", []))
            names = {name for name, _ in required}
            required.extend((name, None) for name in classic["contexts"] if name not in names)
        ruleset_strict = [policy["strict_required_status_checks_policy"] for policy in protections]
        if not all(isinstance(value, bool) for value in [strict, *ruleset_strict]):
            return {"unreadable": True}
        evidence["strict"] = strict or any(ruleset_strict)
        if behind:
            return {**evidence, "behind": True}
        if not ci_inputs:
            return evidence
        failed = [(run["name"], run["app"]["id"]) for run in commit_checks(repo, main)
                  if run["conclusion"] and run["conclusion"].upper() in FAILED]
        if not failed:
            return {**evidence, "unreadable": True}
        actual = commit_checks(repo, head)
        if not required:
            # The target branch has no required check. Then every check at the head must be green.
            results = [(run["conclusion"] or "").lower() for run in actual]
            if (any(run["status"] != "completed" for run in actual)
                    or not set(results) <= GREEN_OR_NOT_RUN or "success" not in results):
                return evidence
        # An alias must not hide the old name. A run with the old name on the head must not be red.
        renamed = {name for name, _ in failed if (aliases or {}).get(name, name) != name}
        # One run on the head must not stand for two failed checks of the branch.
        if len({((aliases or {}).get(name, name), app) for name, app in failed}) != len(set(failed)):
            return {**evidence, "unreadable": True}
        if any(run["status"] != "completed" or (run["conclusion"] or "").lower() not in GREEN_OR_NOT_RUN
               for run in actual if run["name"] in renamed):
            return evidence
        for name, app, any_app in (
            [(name, app, app is None) for name, app in required]
            + [((aliases or {}).get(name, name), app, False) for name, app in failed]
        ):
            matches = [run for run in actual if run["name"] == name
                       and (any_app or run["app"]["id"] == app)]
            if len(matches) != 1:
                return {**evidence, "unreadable": True}
            if (matches[0]["status"], matches[0]["conclusion"]) != ("completed", "success"):
                return evidence
        raw = gh("api", f"{root}/pulls/{number}")
        files = gh("api", f"{root}/pulls/{number}/files?per_page=100")
        if (raw["head"]["sha"] != head or raw["base"]["ref"] != base
                or raw["base"]["sha"] != main or not files or raw["changed_files"] != len(files)):
            return evidence
        if is_stale(pr):
            return evidence
        deleted = [file.get("previous_filename", file["filename"]) for file in files
                   if file["status"] in {"removed", "renamed"}
                   and path_matches(file.get("previous_filename", file["filename"]), CI_PATHS + ci_inputs + TEST_PATHS)]
        if deleted and "secops-onay" not in pr["labels"]:
            return {**evidence, "deleted_sensitive": deleted}
        if deleted or weakens_checks(files, ci_inputs):
            return evidence
        if gh("api", f"{root}/branches/{base}")["commit"]["sha"] != main:
            return {**evidence, "unreadable": True}
        return {**evidence, "verified": True}
    except (SystemExit, OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError, AttributeError):
        return {**evidence, "unreadable": True}


def pull_file_paths(repo, number, head):
    # The REST list includes previous_filename for renames.
    pages = gh("api", f"repos/{repo}/pulls/{number}/files?per_page=100", "--paginate", "--slurp")
    files = [file for page in pages for file in page]
    if len(files) >= 3000:
        raise SystemExit("PR dosya listesi GitHub sınırına ulaştı. Betik karar vermez.")
    paths = []
    for file in files:
        paths.append(file["filename"])
        if file["status"] == "renamed":
            old_path = file.get("previous_filename")
            if not old_path:
                raise SystemExit("GitHub dosyanın eski yolunu vermedi. Betik karar vermez.")
            paths.append(old_path)
    current = gh("pr", "view", str(number), "-R", repo, "--json", "headRefOid")
    if current["headRefOid"] != head:
        raise SystemExit("Dosyalar okunurken PR'ın son commit'i değişti. Betik karar vermez.")
    return paths


def normalize(repo, raw, settings, token):
    labels = [l["name"] for l in raw["labels"]]
    # The REST list carries the committer. `gh pr view --json commits` does not.
    commits = gh("api", "repos/%s/pulls/%s/commits" % (repo, raw["number"]), "--paginate")
    pr = {
        "repo": repo, "number": raw["number"], "title": raw["title"], "head": raw["headRefOid"],
        "state": raw.get("state") or "OPEN", "merge_commit": (raw.get("mergeCommit") or {}).get("oid"),
        "base": raw.get("baseRefName", "main"),
        "is_draft": raw["isDraft"], "mergeable": raw["mergeable"], "merge_state": raw["mergeStateStatus"],
        "labels": labels, "checks": raw.get("statusCheckRollup") or [],
        "paths": pull_file_paths(repo, raw["number"], raw["headRefOid"]),
        "commits": [commit_from_api(c) for c in commits],
        "approval_labelled_at": None, "propr_verdict": None, "body": raw.get("body") or "",
    }
    ultrafix_label = settings.get("ultrafix_label")
    if (ultrafix_label in labels and is_propr_repository(repo, settings)
            and not pr["is_draft"] and settings.get("ultrafix_max_age_hours")):
        try:
            pr["ultrafix_labelled_at"] = label_time(repo, raw["number"], ultrafix_label)
        except READ_ERRORS:
            pr["ultrafix_labelled_at"] = None
    if settings["approval_label"] in labels:
        pr["approval_labelled_at"] = label_time(repo, raw["number"], settings["approval_label"])
        if is_propr_repository(repo, settings):
            pr["propr_verdict"] = propr_verdict(repo, raw["number"], token)
    return pr


def qa_at_head(pr):
    try:
        status = gh("api", f"repos/{pr['repo']}/commits/{pr['head']}/status")
        return status["sha"] == pr["head"] and any(
            item["context"] == "qa/acceptance" and item["state"] == "success"
            for item in status["statuses"]
        )
    except (SystemExit, KeyError, TypeError, ValueError, OSError):
        return False


PR_FIELDS = "number,title,body,state,mergeCommit,headRefOid,baseRefName,isDraft,mergeable,mergeStateStatus,labels,statusCheckRollup"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["denetim"]:
        audit_parser = argparse.ArgumentParser(prog="pr_karar.py denetim", description="K-07 ve K-08 kurallarını commit listesinde denetler.")
        audit_parser.add_argument("--commits", required=True, help="GitHub REST commit listesi (JSON dosyası)")
        audit_parser.add_argument("--mode", help="rapor ya da durdur. Verilmezse kurallar.json değeri kullanılır.")
        audit_args = audit_parser.parse_args(argv[1:])
        return audit(audit_args.commits, audit_args.mode)
    if argv[:1] == ["ana-ci"]:
        ci_parser = argparse.ArgumentParser(prog="pr_karar.py ana-ci", description="Birleşme commit'inin bütün denetimlerini bekler.")
        ci_parser.add_argument("repo", help="owner/repo")
        ci_parser.add_argument("--pr", type=int, required=True, help="birleşmiş PR")
        ci_args = ci_parser.parse_args(argv[1:])
        return main_ci_after_merge(ci_args.repo, ci_args.pr)
    if argv[:1] == ["review"]:
        review_parser = argparse.ArgumentParser(prog="pr_karar.py review", description="R-1 ve R-2: PR'a yeni /review yazılır mı?")
        review_parser.add_argument("repo", help="owner/repo")
        review_parser.add_argument("--pr", type=int, required=True, help="PR numarası")
        review_parser.add_argument("--json", action="store_true", help="çıktıyı JSON yaz")
        review_args = review_parser.parse_args(argv[1:])
        return review_main(review_args.repo, review_args.pr, review_args.json)
    parser = argparse.ArgumentParser(description="Açık PR'lar için tek karar verir.")
    parser.add_argument("repo", help="owner/repo")
    parser.add_argument("--pr", type=int, help="yalnız bu PR")
    parser.add_argument("--json", action="store_true", help="çıktıyı JSON yaz")
    args = parser.parse_args(argv)
    settings = load_settings()
    token = gh_token()
    fields = PR_FIELDS
    if args.pr:
        raws = [gh("pr", "view", str(args.pr), "-R", args.repo, "--json", fields)]
    else:
        raws = gh("pr", "list", "-R", args.repo, "--state", "open", "-L", "300", "--json", fields)
    copy = copy_status()
    stale = stale_copy_decision(copy)
    if stale:
        # K-20 comes before every other rule. The script reads nothing else and decides nothing.
        results = [{**stale, "copy": copy, "repo": args.repo, "number": r["number"], "title": (r.get("title") or "")[:70]}
                   for r in sorted(raws, key=lambda r: r["number"])]
        # With no open pull request the refusal is still written, so RTE sees the stale copy.
        results = results or [{**stale, "copy": copy, "repo": args.repo, "number": None, "title": ""}]
        return report(results, args.json)
    # GitHub computes mergeability lazily. Ask again before treating the state as unknown.
    for attempt in range(2):
        unknown = [r for r in raws if (r.get("state") or "OPEN") == "OPEN" and r["mergeStateStatus"] == "UNKNOWN" or r["mergeable"] == "UNKNOWN"]
        if not unknown:
            break
        time.sleep(4)
        fresh = {r["number"]: gh("pr", "view", str(r["number"]), "-R", args.repo, "--json", fields) for r in unknown}
        raws = [fresh.get(r["number"], r) for r in raws]
    red_cache, green_by_base = {}, {}
    results = []
    transition = load_transition_list()
    for raw in sorted(raws, key=lambda r: r["number"]):
        if (raw.get("state") or "OPEN") != "OPEN":
            # Merged or closed: no GitHub or Paperclip evidence is needed for "no work".
            pr = {"number": raw["number"], "title": raw["title"], "state": raw["state"],
                  "merge_commit": (raw.get("mergeCommit") or {}).get("oid")}
            result = decide(pr, settings)
            result.update({"repo": args.repo, "number": pr["number"], "title": pr["title"][:70]})
            results.append(result)
            continue
        pr = normalize(args.repo, raw, settings, token)
        base = pr.get("base", "main")
        # K-16 looks at the CI of the branch this pull request targets.
        red = red_for_base(args.repo, base, red_cache)
        if red and base not in green_by_base:
            try:
                green_by_base[base] = last_green_main(args.repo, base)
            except READ_ERRORS:
                green_by_base[base] = (None, None)
        green = green_by_base.get(base, (None, None))
        if pr["merge_state"] == "BLOCKED":
            pr["behind"] = behind_base(args.repo, base, pr["head"])
        # K-09 needs the SecOps approval of the newest commit. Without the label nothing is read.
        pr["secops_at_head"] = secops_at_head(pr, settings["security_label"])
        apply_paperclip_evidence(pr, settings, transition)
        result = decide(pr, settings, main_ci_red=red)
        if red is None and result["rule"] in {"K-13", "K-14", "K-15"}:
            result = decision("K-16", unverified_base_text(base), "Team SAFe RTE")
        if red is True and result["rule"] == "K-16":
            restore = False
            if pr.get("checks") and not is_stale(pr):
                restore = restores_green_main(pr, green, base, settings=settings)
            if restore is True:
                pr["restores_green_main"] = True
            else:
                if isinstance(restore, dict):
                    pr["revert_decision"] = restore
                if not pr["legacy_rules"]:
                    pr["forward_fix"] = forward_fix_evidence(
                        pr, protected_ci_inputs(pr["repo"]), check_aliases(pr["repo"]))
            result = decide(pr, settings, main_ci_red=red)
        if "strict" in pr.get("forward_fix", {}):
            result["strict"] = pr["forward_fix"]["strict"]
        result.update({"repo": args.repo, "number": pr["number"], "title": pr["title"][:70]})
        results.append(result)
    report(results, args.json)


def review_main(repo, number, as_json):
    # K-20 comes first here too: a stale copy decides nothing.
    copy = copy_status()
    stale = stale_copy_decision(copy)
    if stale:
        return report([{**stale, "copy": copy, "repo": repo, "number": number, "title": ""}], as_json)
    pages = gh("api", "repos/%s/issues/%s/comments" % (repo, number), "--paginate", "--slurp")
    comments = [{"author": (c.get("user") or {}).get("login"), "body": c.get("body") or ""}
                for page in pages or () for c in page]
    result = review_decision(comments, load_settings())
    result.update({"repo": repo, "number": number, "title": ""})
    return report([result], as_json)


def report(results, as_json):
    if as_json:
        json.dump(results, sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0
    counts = collections.Counter(r["rule"] for r in results)
    for r in results:
        print("#%s %s | %s | İşi yapan: %s" % ("-" if r["number"] is None else r["number"], r["rule"], r["action"], r["owner"]))
        if "strict" in r:
            print("    strict: %s" % json.dumps(r["strict"]))
        for key in ("merge_commit", "command", "checks", "paths", "commit", "line", "limit", "propr_verdict"):
            if r.get(key):
                print("    %s: %s" % (key, r[key] if isinstance(r[key], str) else ", ".join(map(str, r[key]))))
        for n, step in enumerate(r.get("steps") or (), 1):
            print("    %d. %s" % (n, step))
    print("Toplam %d PR. Kurallara dağılım: %s" % (len(results), ", ".join("%s=%d" % kv for kv in sorted(counts.items()))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
