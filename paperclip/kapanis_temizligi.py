#!/usr/bin/env python3
"""Bu Mac'teki bir iş klasörünü, Git kayıtlarını koruyarak temizler."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys


class CleanupError(Exception):
    """Temizlik güvenle ilerleyemedi."""


def git(path, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", "-C", str(path), *args],
        env=env, capture_output=True, text=True, timeout=30, check=True,
    ).stdout.rstrip("\n")


def verify_worktree(path):
    head = git(path, "rev-parse", "HEAD")
    git_dir = git(path, "rev-parse", "--absolute-git-dir")
    common_dir = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if git_dir == common_dir or Path(git(path, "rev-parse", "--show-toplevel")) != path:
        raise CleanupError(f"{path} bağlı bir Git çalışma kopyası değil.")

    index_entries = git(path, "ls-files", "-v", "-z").split("\0")
    if any(entry and (entry[0].islower() or entry[0] == "S") for entry in index_entries):
        raise CleanupError(f"{path} içinde Git durum denetiminin atladığı dosyalar var.")

    if git(path, "status", "--porcelain=v1", "--untracked-files=all",
           "--ignored=matching", "--ignore-submodules=none"):
        raise CleanupError(f"{path} içinde kayıtsız değişiklik veya Git'in izlemediği dosya var.")

    branch = git(path, "rev-parse", "--symbolic-full-name", "HEAD")
    if not branch.startswith("refs/heads/"):
        raise CleanupError(f"{path} için geçerli bir yerel dal yok.")
    upstream = git(path, "for-each-ref", "--format=%(upstream:remotename)%00%(upstream:remoteref)",
                   branch).split("\0")
    if len(upstream) != 2 or upstream[0] in {"", "."} or not upstream[1].startswith("refs/heads/"):
        raise CleanupError(f"{path} için Git sunucusunda izlenen dal yok.")
    remote, ref = upstream
    git(path, "remote", "get-url", remote)
    published = git(path, "ls-remote", "--exit-code", "--refs", "--", remote, ref).split("\t")
    if len(published) != 2 or published[1] != ref:
        raise CleanupError(f"{path} için Git sunucusundaki dal doğrulanamadı.")
    local_commits = {head, *git(path, "reflog", "show", "--format=%H", "HEAD").splitlines()}
    for commit in local_commits:
        try:
            git(path, "merge-base", "--is-ancestor", commit, published[0])
        except subprocess.CalledProcessError as error:
            if error.returncode == 1:
                raise CleanupError(f"{path} içinde gönderilmemiş commit var.") from error
            raise CleanupError(f"{path} için Git sunucusundaki commit yerelde doğrulanamadı.") from error
    return head


def raise_walk_error(error):
    raise error


def find_worktrees(job):
    worktrees = []
    for directory, subdirs, files in os.walk(job, onerror=raise_walk_error):
        path = Path(directory)
        if {"HEAD", "objects", "refs"}.issubset(set(subdirs) | set(files)):
            raise CleanupError(f"{path} içinde ayrı bir Git deposu var.")
        if ".git" in subdirs or ".git" in files:
            if path != job and (path.parent != job or job in worktrees):
                raise CleanupError(f"{path} içinde iç içe bir Git çalışma kopyası var.")
            worktrees.append(path)
            if ".git" in subdirs:
                subdirs.remove(".git")
    return worktrees


def clean_job(job, move_to_trash):
    if job.is_symlink() or not job.is_dir() or job.resolve() != job:
        raise CleanupError("İş klasörü için doğrudan ve tam bir yol verin.")
    if Path.cwd() == job or job in Path.cwd().parents:
        raise CleanupError("Betiği iş klasörünün dışından çalıştırın.")

    verified_heads = {path: verify_worktree(path) for path in find_worktrees(job)}
    for path, head in verified_heads.items():
        if git(path, "rev-parse", "HEAD") != head:
            raise CleanupError(f"{path} denetimden sonra değişti.")
        git(path, "worktree", "remove", "--", str(path))

    if job.exists():
        if find_worktrees(job):
            raise CleanupError("İş klasöründe denetimden sonra Git çalışma kopyası oluştu.")
        move_to_trash(job)


def move_to_macos_trash(path):
    subprocess.run(["/usr/bin/trash", str(path)], check=True, timeout=30)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Önce iş klasörünü kullanan ajanları, terminalleri ve testleri kapatın.",
    )
    parser.add_argument("job", type=Path, help="İş klasörünün tam yolu")
    job = parser.parse_args().job
    root = Path.home() / "Developer" / "ajan-calisma"
    try:
        if sys.platform != "darwin" or not Path("/usr/bin/trash").is_file():
            raise CleanupError("Bu betik macOS ve /usr/bin/trash gerektirir.")
        if job.parent != root or not re.fullmatch(r"aja-?[0-9]+", job.name, re.IGNORECASE):
            raise CleanupError("ajan-calisma içindeki AJA numaralı iş klasörünü verin.")
        clean_job(job, move_to_macos_trash)
    except CleanupError as error:
        print(f"Temizlik durdu. {error}", file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError) as error:
        if isinstance(error, subprocess.SubprocessError) and error.cmd[0] == "git":
            print(f"Temizlik durdu. Git {error.cmd[3]} adımı tamamlanamadı.", file=sys.stderr)
        else:
            print("Temizlik durdu. Dosya işlemi tamamlanamadı.", file=sys.stderr)
        return 1
    print("İş klasörü temizlendi.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
