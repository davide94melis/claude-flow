"""Read-only access to client code repos, at the pinned commit (plan decision DP9).

Code is read from git objects, never from the working tree: a dirty checkout, or one converted
to CRLF, cannot change a hash. A :class:`RepoSnapshot` lists the tree with ``git ls-tree``
(which gives the blob sha of every file without computing anything), reads contents through ONE
``git cat-file --batch`` process and lists the commits of the last N days with ``git log``.

Every git call runs in an isolated environment: no ``GIT_*`` variable of the caller, no system or
global configuration (``GIT_CONFIG_NOSYSTEM``, ``GIT_CONFIG_GLOBAL``; the latter needs git 2.32
or later), no prompt, ``LC_ALL=C``, ``core.quotepath=off``, no lazy fetch (``GIT_NO_LAZY_FETCH``:
a partial clone reports a missing blob instead of downloading it into the checkout) and git is not
allowed to look for a repository above the checkout folder. No command here writes into a checkout:
the clone itself is made by the skill, not by this package. A shallow clone is refused: its
boundary commit looks like a root commit that touches every file, which would inflate every churn.

Paths are the exact path names of the tree, POSIX style, decoded as UTF-8. A repo with a path
name that is not valid UTF-8 cannot be listed: that is a :class:`RepoError`, not a silent
replacement character.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from .config import checkouts_dir
from .spans import normalize_text

SECONDS_PER_DAY = 86400
# `git log --since` gets one more day than the window; the exact window is applied in Python.
_SINCE_MARGIN_SECONDS = SECONDS_PER_DAY
# A NUL byte among the first bytes marks a file as binary (the heuristic git itself uses).
_BINARY_PROBE_BYTES = 8000
_MODE_LINK = "120000"
_MODE_SUBMODULE = "160000"
_RECORD_MARK = b"\x01"

# A commit pin is a hex object id, abbreviated or not (SHA-1 or SHA-256); a ref name or an
# option-looking string is not one and is refused before it can reach git.
_COMMIT_ID_RE = re.compile(r"[0-9a-fA-F]{4,64}")
# Same grammar as `perimeter.repos[].id` in the landscape schema: a plain folder name.
_REPO_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


# What a RepoError is about, for the caller that has to act on it (the ``repos`` command maps them to statuses).
KIND_GIT_MISSING = "git-missing"  # the git executable is not installed
KIND_MISSING = "missing"  # the checkout folder does not exist
KIND_NOT_A_REPO = "not-a-repo"  # the folder exists but is not a git repo of its own
KIND_COMMIT_MISSING = "commit-missing"  # the repo does not hold the pinned commit
KIND_SHALLOW = "shallow"  # the repo is a shallow clone, which is refused
KIND_OTHER = "other"  # anything else: a git failure, an unexpected answer, a bad argument
REPO_ERROR_KINDS = (
    KIND_GIT_MISSING, KIND_MISSING, KIND_NOT_A_REPO, KIND_COMMIT_MISSING, KIND_SHALLOW, KIND_OTHER,
)


class RepoError(Exception):
    """A code repo cannot be read: git is missing, the folder is not a repo, the commit is unknown...

    ``kind`` says which, in machine-readable form (one of ``REPO_ERROR_KINDS``; ``KIND_OTHER`` when none of the
    specific ones applies), so that nobody has to read the message to decide what to do. The message is for people.
    """

    def __init__(self, message: str, *, kind: str = KIND_OTHER) -> None:
        super().__init__(message)
        if kind not in REPO_ERROR_KINDS:
            raise ValueError(f"unknown RepoError kind {kind!r}: expected one of {', '.join(REPO_ERROR_KINDS)}")
        self.kind = kind


@dataclass(frozen=True)
class TreeEntry:
    """One file of the tree at the pinned commit: path, blob sha (a commit sha for a submodule), git mode."""

    path: str
    blob_sha: str
    mode: str


def _isolated_env(ceiling: Path) -> dict[str, str]:
    """Environment of every git call: the caller's, minus ``GIT_*``, plus the isolation switches."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",  # git 2.44+: a partial clone must never fetch (invariant 4: read-only)
        GIT_CEILING_DIRECTORIES=str(ceiling),
        LC_ALL="C",
    )
    return env


def _decode_path(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RepoError(f"path name is not valid UTF-8: {raw!r}", kind=KIND_OTHER) from exc


def _stop(proc: subprocess.Popen[bytes], *, graceful: bool) -> None:
    """End a ``cat-file --batch`` process: close its input and wait, or kill it, then free the pipes."""
    if not graceful:
        proc.kill()
    try:
        proc.stdin.close()  # `cat-file --batch` exits at the end of its input
    except OSError:
        pass  # the process is already gone and its pipe with it
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    proc.stdout.close()


def _classify_bytes(raw: bytes) -> str:
    """``text``, ``non-utf8`` or ``binary`` for the content of a regular file."""
    if b"\x00" in raw[:_BINARY_PROBE_BYTES]:
        return "binary"
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return "non-utf8"
    return "text"


class RepoSnapshot:
    """A code repo read at one commit. Use it as a context manager, or call :meth:`close`.

    ``checkout`` is the clone folder and ``commit`` a hex commit id (abbreviated is fine). The
    constructor resolves it; the other calls read it.

    Attributes:
        checkout: the clone folder, as given.
        commit: the full 40-hex commit id (64 in a SHA-256 repo).
        commit_time: committer time of the commit, in epoch seconds.

    Raises:
        RepoError: ``checkout`` is not a folder, git is not installed, the folder is not a git
            repo of its own, the repo is a shallow clone (a full clone is required), ``commit`` is
            not a hex id, names no commit of the repo, or resolves to a commit whose id does not
            start with it (a branch or tag named like the abbreviation shadows the commit).
    """

    def __init__(self, checkout: Path, commit: str) -> None:
        self.checkout = Path(checkout)
        if not self.checkout.is_dir():
            raise RepoError(f"checkout {self.checkout} is not a folder", kind=KIND_MISSING)
        if not _COMMIT_ID_RE.fullmatch(commit):
            raise RepoError(f"commit pin {commit!r} is not a hex commit id (4 to 64 hex digits)", kind=KIND_OTHER)
        # Git never climbs above the parent of the checkout: a folder that is not a repo of its
        # own (an empty or failed clone) must not resolve into the project repo around it.
        self._env = _isolated_env(self.checkout.resolve().parent)
        self._base = ["git", "-c", "core.quotepath=off"]
        self._proc: subprocess.Popen[bytes] | None = None
        self._closed = False
        self._entries: tuple[TreeEntry, ...] | None = None
        self._index: dict[str, TreeEntry] = {}

        # ONE call answers "is it shallow?" (first line) and "which commit?" (second line): a git
        # call costs ~0.4 s on Windows. `--verify --quiet` exits 1, after the first line, for an unknown commit.
        done = self._run("rev-parse", "--is-shallow-repository", "--verify", "--quiet", f"{commit}^{{commit}}", check=False)
        answer = done.stdout.decode("ascii", errors="replace").split()
        if done.returncode not in (0, 1):
            # git's own words (LC_ALL=C), read once, here, where the answer is: a repo that git refuses for any
            # other reason (ownership, corruption) stays KIND_OTHER and is not mistaken for a folder to re-clone.
            not_a_repo = b"not a git repository" in done.stderr
            raise RepoError(self._failure("rev-parse", done), kind=KIND_NOT_A_REPO if not_a_repo else KIND_OTHER)
        if answer[:1] == ["true"]:
            raise RepoError(
                f"{self.checkout} is a shallow clone: a full clone is required "
                "(the boundary commit of a shallow clone looks like a root commit that touches every file, "
                "and would inflate every churn figure)",
                kind=KIND_SHALLOW,
            )
        if done.returncode == 1:
            raise RepoError(f"commit {commit} not found in {self.checkout}", kind=KIND_COMMIT_MISSING)
        if len(answer) != 2:
            raise RepoError(
                f"unexpected output of git rev-parse in {self.checkout}: {done.stdout[:80]!r}", kind=KIND_OTHER
            )
        self.commit = answer[1]
        if not self.commit.startswith(commit.lower()):
            raise RepoError(
                f"commit pin {commit!r} resolved to {self.commit} in {self.checkout}, which does not start with it: "
                "a branch or tag named like the pin shadows the commit",
                kind=KIND_OTHER,
            )
        stamp = self._run("log", "-1", "--format=%ct", self.commit, "--").stdout.decode("ascii").strip()
        self.commit_time = int(stamp)

    # -- context management ------------------------------------------------

    def __enter__(self) -> RepoSnapshot:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        """Stop the ``cat-file`` process, if one was started. Safe to call more than once."""
        self._closed = True
        proc, self._proc = self._proc, None
        if proc is not None:
            _stop(proc, graceful=True)

    # -- git plumbing -------------------------------------------------------

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
        try:
            done = subprocess.run(
                [*self._base, *args],
                cwd=self.checkout,
                env=self._env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RepoError(
                "git executable not found: install git and put it on PATH", kind=KIND_GIT_MISSING
            ) from exc
        if check and done.returncode != 0:
            raise RepoError(self._failure(args[0], done), kind=KIND_OTHER)
        return done

    def _failure(self, command: str, done: subprocess.CompletedProcess[bytes]) -> str:
        stderr = done.stderr.decode("utf-8", errors="replace").strip()
        return f"git {command} failed in {self.checkout} (exit {done.returncode}): {stderr}"

    # -- tree ---------------------------------------------------------------

    def entries(self) -> list[TreeEntry]:
        """Every file of the tree at the pinned commit, ordered by path; submodules included.

        Raises:
            RepoError: a path name is not valid UTF-8, or git fails.
        """
        if self._entries is None:
            output = self._run("ls-tree", "-r", "-z", "--full-tree", self.commit).stdout
            found: list[TreeEntry] = []
            for record in output.split(b"\0"):
                if not record:
                    continue
                meta, _, raw_path = record.partition(b"\t")
                mode, _kind, sha = meta.decode("ascii").split(" ")
                found.append(TreeEntry(path=_decode_path(raw_path), blob_sha=sha, mode=mode))
            found.sort(key=lambda entry: entry.path)
            self._entries = tuple(found)
            self._index = {entry.path: entry for entry in found}
        return list(self._entries)

    def _entry(self, path: str) -> TreeEntry:
        self.entries()
        try:
            return self._index[path]
        except KeyError:
            raise KeyError(f"{path!r} is not in the tree of commit {self.commit}") from None

    # -- contents -----------------------------------------------------------

    def _cat_file(self) -> subprocess.Popen[bytes]:
        if self._closed:
            raise RepoError("the snapshot is closed", kind=KIND_OTHER)
        if self._proc is None:
            try:
                self._proc = subprocess.Popen(
                    [*self._base, "cat-file", "--batch"],
                    cwd=self.checkout,
                    env=self._env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
            except FileNotFoundError as exc:
                raise RepoError(
                    "git executable not found: install git and put it on PATH", kind=KIND_GIT_MISSING
                ) from exc
        return self._proc

    def _discard_cat_file(self) -> None:
        """Drop a cat-file process whose protocol went out of step; the next read starts a new one."""
        proc, self._proc = self._proc, None
        if proc is not None:
            _stop(proc, graceful=False)

    def _read_blob(self, sha: str) -> bytes:
        proc = self._cat_file()
        stdin: IO[bytes] = proc.stdin
        stdout: IO[bytes] = proc.stdout
        try:
            stdin.write(sha.encode("ascii") + b"\n")
            stdin.flush()
            header = stdout.readline().split()
            if len(header) == 2 and header[1] == b"missing":
                raise RepoError(f"object {sha} is missing from {self.checkout}", kind=KIND_OTHER)
            if len(header) != 3 or header[1] != b"blob":
                raise RepoError(
                    f"unexpected answer of git cat-file for {sha}: {b' '.join(header)!r}", kind=KIND_OTHER
                )
            size = int(header[2])
            data = stdout.read(size)
            terminator = stdout.read(1)
            if len(data) != size or terminator != b"\n":
                raise RepoError(f"git cat-file ended in the middle of object {sha}", kind=KIND_OTHER)
            return data
        except (OSError, ValueError) as exc:
            self._discard_cat_file()
            raise RepoError(
                f"git cat-file failed on object {sha} in {self.checkout}: {exc}", kind=KIND_OTHER
            ) from exc
        except RepoError:
            self._discard_cat_file()
            raise

    def read_bytes(self, path: str) -> bytes:
        """Content of ``path`` at the pinned commit, byte for byte (a link gives its target).

        Raises:
            KeyError: ``path`` is not in the tree.
            RepoError: ``path`` is a submodule (its content is another repo), or git fails.
        """
        entry = self._entry(path)
        if entry.mode == _MODE_SUBMODULE:
            raise RepoError(f"{path!r} is a submodule: its content is not in this repo", kind=KIND_OTHER)
        return self._read_blob(entry.blob_sha)

    def read_classified(self, path: str) -> tuple[str, bytes | None]:
        """``(kind, raw bytes)`` of ``path`` from ONE blob read; ``kind`` is as in :meth:`classify`.

        The bytes are those of the blob (``text``, ``non-utf8`` and ``binary`` files); a link and a
        submodule give ``None``, and no blob is read for them.

        Raises:
            KeyError: ``path`` is not in the tree.
            RepoError: git fails.
        """
        entry = self._entry(path)
        if entry.mode == _MODE_SUBMODULE:
            return "submodule", None
        if entry.mode == _MODE_LINK:
            return "link", None
        raw = self._read_blob(entry.blob_sha)
        return _classify_bytes(raw), raw

    def classify(self, path: str) -> str:
        """One of ``text``, ``non-utf8``, ``binary``, ``link``, ``submodule``.

        ``binary`` is a NUL byte among the first 8000 bytes; ``non-utf8`` a file without NUL that
        does not decode as UTF-8; ``text`` the rest (an empty file included).

        Raises:
            KeyError: ``path`` is not in the tree.
            RepoError: git fails.
        """
        return self.read_classified(path)[0]

    def read_text(self, path: str) -> str | None:
        """The LF-normalized text of a ``text`` file (``spans.normalize_text``), else ``None``.

        Raises:
            KeyError: ``path`` is not in the tree.
            RepoError: git fails.
        """
        kind, raw = self.read_classified(path)
        return normalize_text(raw) if kind == "text" else None

    # -- history ------------------------------------------------------------

    def commits_by_path(self, window_days: int = 90) -> dict[str, frozenset[str]]:
        """For each path, the commits that touched it within the last ``window_days`` days.

        Only non-merge commits reachable from the pinned commit count, those whose committer time
        is in ``(commit_time - window_days * 86400, commit_time]``: the window is open at its start
        (a commit exactly ``window_days`` days before the pin is out) and closed at the pin.
        Renames are not followed: the old and the new path are both listed. The result is ordered
        by path. ``git log`` is given a margin of one day and the exact window is applied here;
        its ``--since`` trusts the committer dates to grow along the history.

        Raises:
            ValueError: ``window_days`` is less than 1.
            RepoError: a path name is not valid UTF-8, or git fails.
        """
        if window_days < 1:
            raise ValueError(f"window_days must be at least 1, found {window_days}")
        lower = self.commit_time - window_days * SECONDS_PER_DAY
        done = self._run(
            "log", "--no-merges", "--no-renames", "-z",
            f"--since={lower - _SINCE_MARGIN_SECONDS}",
            "--format=%x01%H%x00%ct", "--name-only",
            self.commit, "--",
        )
        found: dict[str, set[str]] = {}
        for sha, stamp, names in _log_records(done.stdout):
            if lower < stamp <= self.commit_time:
                for name in names:
                    found.setdefault(name, set()).add(sha)
        return {path: frozenset(found[path]) for path in sorted(found)}


def _log_records(output: bytes) -> list[tuple[str, int, list[str]]]:
    """Parse ``git log -z --format=%x01%H%x00%ct --name-only`` into ``(sha, time, paths)`` records.

    The NUL-separated tokens run ``\\x01<sha>``, ``<time>``, then the paths (the first one is
    preceded by a newline in current git); the next ``\\x01`` token starts the next commit.
    """
    tokens = output.split(b"\0")
    records: list[tuple[str, int, list[str]]] = []
    position = 0
    while position < len(tokens):
        head = tokens[position]
        if not head:
            position += 1
            continue
        if not head.startswith(_RECORD_MARK) or position + 1 >= len(tokens):
            raise RepoError(f"unexpected output of git log: {head[:80]!r}", kind=KIND_OTHER)
        sha = head[1:].decode("ascii")
        try:
            stamp = int(tokens[position + 1])
        except ValueError as exc:
            raise RepoError(
                f"unexpected committer time in the output of git log: {tokens[position + 1]!r}", kind=KIND_OTHER
            ) from exc
        position += 2
        names: list[str] = []
        while position < len(tokens) and not tokens[position].startswith(_RECORD_MARK):
            token = tokens[position]
            if not names and token.startswith(b"\n"):
                token = token[1:]
            if token:
                names.append(_decode_path(token))
            position += 1
        records.append((sha, stamp, names))
    return records


def snapshot_for(project_root: Path, repo_id: str, commit_pin: str, cfg: dict[str, str]) -> RepoSnapshot:
    """Open the checkout of ``repo_id`` (``<asis_checkouts_dir>/<repo_id>``) at ``commit_pin``.

    Raises:
        RepoError: ``repo_id`` is not a plain folder name, or the checkout cannot be read
            (see :class:`RepoSnapshot`).
        ValueError: ``asis_checkouts_dir`` is blank (see ``config.checkouts_dir``).
    """
    if not _REPO_ID_RE.fullmatch(repo_id):
        raise RepoError(f"repo id {repo_id!r} is not a plain folder name", kind=KIND_OTHER)
    return RepoSnapshot(checkouts_dir(project_root, cfg) / repo_id, commit_pin)
