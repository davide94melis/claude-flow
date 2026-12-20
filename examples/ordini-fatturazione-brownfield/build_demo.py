#!/usr/bin/env python3
"""Build the demo workbench: a git repo with a controlled history plus a copy of `specs/`.

    python build_demo.py <out_dir>        # prints the HEAD sha of <out_dir>/of-legacy

`<out_dir>` receives two folders:

* `of-legacy`: a git repo holding `code/` (the synthetic legacy codebase). Its history is
  generated from `churn.yaml`: one import commit, then N commits per module inside the 90
  days before `head_date`, so that `git log --since` reports a known amount of churn per
  module. The history is deterministic: same inputs, same HEAD sha, on any machine and
  whatever the line endings of the source copy.
* `of-specs`: a copy of `specs/` whose `.sdlc-local.json` has `"project_repo"` rewritten to
  the absolute path of `of-specs` itself.

How the history is built (details in `churn.yaml`):

1. Commit 0, dated `import_date`, holds the whole snapshot. In the files that a group will
   touch, the ticket of the header line (`Rif. ultima modifica: <TICKET>`, first line of
   the file, in the comment syntax of the file) is replaced by `import_ticket`.
2. Each group gets N commits. Commit k touches the files of the group in alphabetical
   rotation and sets the ticket to `<PREFIX>-<k>`; the last commit that touches a file sets
   the ticket written in the snapshot instead. A file that the group never reaches (more
   files than commits) keeps its snapshot ticket from commit 0.
3. Group commits are spread at equal intervals between `head_date - 89 days` and
   `head_date`, then merged by date (ties: order of the groups in `churn.yaml`).
4. Every commit pins author, committer and both dates; file bytes are LF-normalized and
   git is isolated from the user's configuration, hooks and attributes. The commits are fed
   to a single `git fast-import` (the objects are the same ones `git commit` would write,
   with the same fixed identities and dates, but without ~65 process launches).

Only the standard library and PyYAML are used.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import yaml

DATASET = Path(__file__).resolve().parent
CHURN_FILE = DATASET / "churn.yaml"
SPECS_DIR = DATASET / "specs"
SPECS_CONFIG = ".sdlc-local.json"

# Last day of the churn range: `head_date - 89 days` .. `head_date` lies inside the 90-day window.
CHURN_SPAN_DAYS = 89
SECONDS_PER_DAY = 86_400
UTF8_BOM = b"\xef\xbb\xbf"

# Comment syntax of the header line, by extension; `crontab` is recognized by name.
HEADER_SYNTAX: dict[str, tuple[str, str]] = {
    ".java": ("//", ""),
    ".js": ("//", ""),
    ".jsp": ("<%--", "--%>"),
    ".sql": ("--", ""),
    ".sh": ("#", ""),
    ".properties": ("#", ""),
}
CRONTAB_SYNTAX = ("#", "")

# Git options pinned on every call, so that the user's configuration cannot change the history.
GIT_CONFIG = (
    "core.autocrlf=false",
    "core.safecrlf=false",
    "core.fileMode=false",
    "commit.gpgsign=false",
    "init.defaultBranch=main",
    "user.useConfigOnly=false",
    f"core.attributesFile={os.devnull}",
)


class _Commit(NamedTuple):
    """One churn commit: which file gets which ticket, when and by whom."""

    epoch: int
    group_index: int
    k: int
    rel: str
    ticket: str


class _Plan(NamedTuple):
    import_tickets: dict[str, str]  # file -> ticket to write in the import commit
    commits: list[_Commit]  # churn commits in chronological order


def _header_regex(rel: str) -> re.Pattern[bytes]:
    name = rel.rsplit("/", 1)[-1]
    syntax = CRONTAB_SYNTAX if name == "crontab" else HEADER_SYNTAX.get(os.path.splitext(name)[1])
    if syntax is None:
        raise ValueError(f"{rel}: no header comment syntax is known for this file type")
    opener, closer = (part.encode("ascii") for part in syntax)
    tail = rb"\s*" + re.escape(closer) if closer else b""
    return re.compile(
        rb"^(" + re.escape(opener) + rb"\s*Rif\. ultima modifica: )(\S+?)(" + tail + rb")$"
    )


def _split_first_line(data: bytes) -> tuple[bytes, bytes]:
    first, sep, rest = data.partition(b"\n")
    return first, sep + rest


def _snapshot_ticket(rel: str, data: bytes, glob: str) -> str:
    """Ticket written in the first line of `data`; raises when the header is missing."""
    first, _ = _split_first_line(data)
    match = _header_regex(rel).match(first)
    if match is None:
        raise ValueError(
            f"{rel}: the first line has no 'Rif. ultima modifica: <TICKET>' header "
            f"(required because group {glob!r} matches this file): {first[:60]!r}"
        )
    return match.group(2).decode("ascii", errors="replace")


def _with_ticket(rel: str, data: bytes, ticket: str) -> bytes:
    """`data` with the ticket of the header replaced; every other byte is untouched."""
    first, rest = _split_first_line(data)
    match = _header_regex(rel).match(first)
    assert match is not None, rel  # checked while planning
    head, tail = match.group(1), match.group(3)
    return head + ticket.encode("ascii") + tail + rest


def _normalize(data: bytes) -> bytes:
    """LF line endings, no UTF-8 BOM: the form every hash and every commit is based on."""
    if data.startswith(UTF8_BOM):
        data = data[len(UTF8_BOM):]
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _read_snapshot(source: Path) -> dict[str, bytes]:
    if not source.is_dir():
        raise FileNotFoundError(f"source folder not found: {source}")
    files = {
        path.relative_to(source).as_posix(): _normalize(path.read_bytes())
        for path in source.rglob("*")
        if path.is_file()
    }
    return dict(sorted(files.items()))


def _glob_matches(glob: str, rel: str) -> bool:
    """`**` crosses folders, `*` and `?` do not; every other character is literal."""
    regex = ""
    i = 0
    while i < len(glob):
        if glob.startswith("**", i):
            regex += ".*"
            i += 2
        elif glob[i] == "*":
            regex += "[^/]*"
            i += 1
        elif glob[i] == "?":
            regex += "[^/]"
            i += 1
        else:
            regex += re.escape(glob[i])
            i += 1
    return re.fullmatch(regex, rel) is not None


def _parse_date(value: object, key: str) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        raise ValueError(f"churn.yaml: {key} must carry a UTC offset, got {value!r}")
    return parsed


def _git_date(moment: datetime) -> str:
    """`<epoch> <+hhmm>`: git's own unambiguous date format."""
    offset = moment.utcoffset() or timedelta(0)
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    return f"{int(moment.timestamp())} {sign}{abs(minutes) // 60:02d}{abs(minutes) % 60:02d}"


def _plan(config: dict, files: dict[str, bytes]) -> _Plan:
    """Decide every churn commit before anything is written; raises on any inconsistency."""
    head = _parse_date(config["head_date"], "head_date")
    head_epoch = int(head.timestamp())
    first_epoch = head_epoch - CHURN_SPAN_DAYS * SECONDS_PER_DAY
    span = CHURN_SPAN_DAYS * SECONDS_PER_DAY
    snapshot_tickets: dict[str, str] = {}
    members_of: list[list[str]] = []
    for group in config["groups"]:
        members = sorted(rel for rel in files if _glob_matches(group["glob"], rel))
        if not members:
            raise ValueError(f"group {group['glob']!r} matches no file under the source folder")
        for rel in members:
            if rel in snapshot_tickets:
                raise ValueError(f"{rel}: matched by more than one group")
            snapshot_tickets[rel] = _snapshot_ticket(rel, files[rel], group["glob"])
        members_of.append(members)

    last_k: dict[tuple[int, str], int] = {}
    for gi, group in enumerate(config["groups"]):
        for k in range(1, int(group["commits"]) + 1):
            last_k[(gi, members_of[gi][(k - 1) % len(members_of[gi])])] = k

    commits: list[_Commit] = []
    for gi, group in enumerate(config["groups"]):
        count = int(group["commits"])
        for k in range(1, count + 1):
            rel = members_of[gi][(k - 1) % len(members_of[gi])]
            ticket = snapshot_tickets[rel] if last_k[(gi, rel)] == k else f"{group['prefix']}-{k}"
            offset = span if count == 1 else (k - 1) * span // (count - 1)
            epoch = head_epoch if count == 1 else first_epoch + offset
            commits.append(_Commit(epoch, gi, k, rel, ticket))
    commits.sort(key=lambda c: (c.epoch, c.group_index, c.k))

    import_tickets = {rel: config["import_ticket"] for (_, rel) in last_k}
    current = {rel: import_tickets.get(rel, snapshot_tickets[rel]) for rel in snapshot_tickets}
    for commit in commits:
        if current[commit.rel] == commit.ticket:
            raise ValueError(
                f"{commit.rel}: commit {commit.group_index}/{commit.k} would not change the file "
                f"(ticket {commit.ticket!r} is already there)"
            )
        current[commit.rel] = commit.ticket
    return _Plan(import_tickets, commits)


class _Git:
    """Runs git in one repo with the user's configuration, hooks and environment neutralized."""

    def __init__(self, repo: Path, hooks_dir: Path) -> None:
        self.repo = repo
        self.base = ["git"]
        for setting in (*GIT_CONFIG, f"core.hooksPath={hooks_dir.as_posix()}"):
            self.base += ["-c", setting]
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env["GIT_CONFIG_NOSYSTEM"] = "1"
        self.env["GIT_CONFIG_GLOBAL"] = os.devnull

    def run(self, *args: str, stdin: bytes | None = None) -> str:
        done = subprocess.run(
            [*self.base, *args], cwd=self.repo, env=self.env, input=stdin, capture_output=True, check=False
        )
        if done.returncode != 0:
            stderr = done.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"git {' '.join(args)} failed ({done.returncode}): {stderr}")
        return done.stdout.decode("utf-8", errors="replace")


SAFE_PATH = re.compile(r"[A-Za-z0-9._/-]+")


def _commit_record(*, author: dict, moment: datetime, message: str, changes: dict[str, bytes]) -> bytes:
    """One `commit refs/heads/main` record of a fast-import stream, on top of the previous one."""
    who = f"{author['name']} <{author['email']}> {_git_date(moment)}"
    text = (message + "\n").encode("utf-8")
    out = [b"commit refs/heads/main\n", f"author {who}\n".encode(), f"committer {who}\n".encode()]
    out.append(b"data %d\n" % len(text) + text + b"\n")
    for rel, data in changes.items():
        if not SAFE_PATH.fullmatch(rel):
            raise ValueError(f"{rel}: unsupported character in the path of a snapshot file")
        out.append(f"M 100644 inline {rel}\ndata {len(data)}\n".encode() + data + b"\n")
    return b"".join(out)


def _build_legacy(out: Path, config: dict, files: dict[str, bytes], plan: _Plan) -> str:
    repo = out / "of-legacy"
    repo.mkdir()
    head = _parse_date(config["head_date"], "head_date")
    imported = _parse_date(config["import_date"], "import_date")
    authors = config["authors"]
    initial = {
        rel: data if rel not in plan.import_tickets else _with_ticket(rel, data, plan.import_tickets[rel])
        for rel, data in files.items()
    }
    records = [
        _commit_record(
            author=authors[0], moment=imported, changes=initial,
            message=f"{config['import_ticket']}: import iniziale della codebase",
        )
    ]
    for index, commit in enumerate(plan.commits):
        records.append(
            _commit_record(
                author=authors[index % len(authors)],
                moment=datetime.fromtimestamp(commit.epoch, tz=head.tzinfo),
                message=f"{commit.ticket}: aggiorna {commit.rel}",
                changes={commit.rel: _with_ticket(commit.rel, files[commit.rel], commit.ticket)},
            )
        )
    with tempfile.TemporaryDirectory(prefix="of-nohooks-") as empty:
        git = _Git(repo, Path(empty))
        git.run("init", "-q", f"--template={empty}")
        git.run("fast-import", "--quiet", stdin=b"".join(records))
        git.run("reset", "-q", "--hard", "main")
        return git.run("rev-parse", "HEAD").strip()


def _build_specs(out: Path) -> None:
    specs = out / "of-specs"
    if not (SPECS_DIR / SPECS_CONFIG).is_file():
        raise FileNotFoundError(f"specs template not found: {SPECS_DIR / SPECS_CONFIG}")
    shutil.copytree(SPECS_DIR, specs)
    config_file = specs / SPECS_CONFIG
    config = json.loads(config_file.read_bytes().decode("utf-8-sig"))
    # POSIX separators keep the value free of backslashes, so a plain `grep -oP` can read it.
    config["project_repo"] = specs.resolve().as_posix()
    text = json.dumps(config, indent=2, ensure_ascii=False) + "\n"
    config_file.write_bytes(text.encode("utf-8"))


def build(out_dir: Path, source: Path | None = None) -> str:
    """Create `<out_dir>/of-legacy` and `<out_dir>/of-specs`; return the HEAD sha of `of-legacy`.

    `source` replaces the `code/` folder (the tests pass a copy with CRLF line endings).
    Raises `FileExistsError` when `out_dir` exists and is not an empty folder, and
    `ValueError` when a group of `churn.yaml` cannot be applied to the source (no matching
    file, or a matching file without the `Rif. ultima modifica` header); in both cases
    nothing is written.
    """
    out = Path(out_dir)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise FileExistsError(f"output folder exists and is not empty: {out}")
    config = yaml.safe_load(CHURN_FILE.read_bytes().decode("utf-8"))
    files = _read_snapshot(Path(source) if source is not None else DATASET / "code")
    plan = _plan(config, files)
    out.mkdir(parents=True, exist_ok=True)
    out = out.resolve()
    sha = _build_legacy(out, config, files, plan)
    _build_specs(out)
    return sha


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the of-legacy git repo and the of-specs copy.")
    parser.add_argument("out_dir", type=Path, help="folder that receives of-legacy/ and of-specs/ (new or empty)")
    args = parser.parse_args(argv)
    try:
        print(build(args.out_dir))
    except (FileExistsError, FileNotFoundError, ValueError, RuntimeError) as error:
        print(f"build_demo: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
