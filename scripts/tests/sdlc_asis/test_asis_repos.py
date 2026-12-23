"""Task 2 (plan 02) - read-only access to client code at the pinned commit, and the typed
reader of the flat keys of ``.sdlc-local.json``.

``RepoSnapshot`` reads git objects at one commit (``ls-tree``, one ``cat-file --batch``,
``log``), never the working tree, under an isolated git environment (DP9).
"""
from __future__ import annotations

import ast
import json
import subprocess
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path

import pytest

from sdlc_asis.config import (
    checkouts_dir,
    criticality_weight,
    interaction_language,
    read_sdlc_local,
    usd_per_mtok,
)
from sdlc_asis import repos as repos_module
from sdlc_asis.repos import RepoError, RepoSnapshot, TreeEntry, _isolated_env, snapshot_for

PIN = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
FULL_SHA = "0123456789abcdef0123456789abcdef01234567"


def _when(days: float = 0, seconds: int = 0) -> str:
    """ISO date ``days`` before the pin, plus ``seconds`` (negative moves it back further)."""
    return (PIN - timedelta(days=days) + timedelta(seconds=seconds)).isoformat()


def _hash_object(git_run, repo: Path, content: bytes) -> str:
    return git_run(repo, "hash-object", "--stdin", stdin=content)


# ---------------------------------------------------------------------------
# RepoSnapshot - tree and contents
# ---------------------------------------------------------------------------


def test_entries_carry_the_blob_sha_of_each_file(git_repo_factory, git_run):
    repo, shas = git_repo_factory([
        (_when(2), {"src/b.java": b"class B {}\n", "README.md": b"hello\n", "src/deep/a.txt": b"A\r\n"}),
        (_when(1), {"src/c.java": b"class C {}\n"}),
    ])

    with RepoSnapshot(repo, shas[-1]) as snap:
        entries = snap.entries()

    assert [e.path for e in entries] == ["README.md", "src/b.java", "src/c.java", "src/deep/a.txt"]
    assert all(isinstance(e, TreeEntry) for e in entries)
    by_path = {e.path: e for e in entries}
    assert by_path["src/b.java"].blob_sha == _hash_object(git_run, repo, b"class B {}\n")
    assert by_path["src/deep/a.txt"].blob_sha == _hash_object(git_run, repo, b"A\r\n")
    assert {e.mode for e in entries} == {"100644"}


def test_snapshot_exposes_the_full_sha_and_the_committer_time(git_repo_factory):
    repo, shas = git_repo_factory([(_when(3), {"a": b"1\n"}), (_when(0), {"a": b"2\n"})])

    with RepoSnapshot(repo, shas[0]) as first, RepoSnapshot(repo, shas[1]) as second:
        assert (first.checkout, first.commit) == (repo, shas[0])
        assert len(first.commit) == 40 and first.commit == first.commit.lower()
        assert first.commit_time == int((PIN - timedelta(days=3)).timestamp())
        assert second.commit_time == int(PIN.timestamp())


def test_reads_the_pinned_commit_not_the_worktree(git_repo_factory):
    repo, shas = git_repo_factory([
        (_when(1), {"src/a.txt": b"committed\n", "src/gone.txt": b"still there\n"}),
    ])
    (repo / "src/a.txt").write_bytes(b"edited in the working tree\r\n")
    (repo / "src/gone.txt").unlink()
    (repo / "src/untracked.txt").write_bytes(b"never committed\n")

    with RepoSnapshot(repo, shas[0]) as snap:
        assert [e.path for e in snap.entries()] == ["src/a.txt", "src/gone.txt"]
        assert snap.read_bytes("src/a.txt") == b"committed\n"
        assert snap.read_bytes("src/gone.txt") == b"still there\n"
        with pytest.raises(KeyError):
            snap.read_bytes("src/untracked.txt")


def test_read_bytes_of_a_path_outside_the_tree_is_a_key_error(git_repo_factory):
    repo, shas = git_repo_factory([
        (_when(2), {"old.txt": b"x\n", "keep.txt": b"k\n"}),
        (_when(1), {"old.txt": None}),
    ])

    with RepoSnapshot(repo, shas[-1]) as snap:
        for missing in ("old.txt", "nope.txt", "keep.txt/inner", ""):
            with pytest.raises(KeyError):
                snap.read_bytes(missing)
            with pytest.raises(KeyError):
                snap.classify(missing)
            with pytest.raises(KeyError):
                snap.read_text(missing)
    with RepoSnapshot(repo, shas[0]) as before:
        assert before.read_bytes("old.txt") == b"x\n"


def test_classify_text_non_utf8_binary(git_repo_factory):
    repo, shas = git_repo_factory([
        (_when(1), {
            "text.txt": "caffè\r\nsecond\n".encode("utf-8"),
            "bom.txt": b"\xef\xbb\xbfwith bom\n",
            "empty.txt": b"",
            "latin1.txt": b"caff\xe8",
            "with-nul.bin": b"a\x00b",
            "late-with-nul.bin": b"x" * 7999 + b"\x00",
            "after-probe.txt": b"x" * 8000 + b"\x00",
        }),
    ])

    with RepoSnapshot(repo, shas[0]) as snap:
        assert snap.classify("text.txt") == "text"
        assert snap.classify("bom.txt") == "text"
        assert snap.classify("empty.txt") == "text"
        assert snap.classify("latin1.txt") == "non-utf8"
        assert snap.classify("with-nul.bin") == "binary"
        assert snap.classify("late-with-nul.bin") == "binary"  # NUL is byte 8000, the last one probed
        assert snap.classify("after-probe.txt") == "text"  # NUL beyond the first 8000 bytes
        assert snap.read_text("text.txt") == "caffè\nsecond\n"  # normalize_text: CRLF -> LF
        assert snap.read_text("bom.txt") == "with bom\n"
        assert snap.read_text("empty.txt") == ""
        assert snap.read_text("latin1.txt") is None
        assert snap.read_text("with-nul.bin") is None
        assert snap.read_bytes("latin1.txt") == b"caff\xe8"  # the bytes stay untouched


def test_classify_link_and_submodule(git_repo_factory, git_run):
    repo, shas = git_repo_factory([(_when(2), {"real.txt": b"data\n"})])
    target = git_run(repo, "hash-object", "-w", "--stdin", stdin=b"real.txt")
    gitlink = "89abcdef0123456789abcdef0123456789abcdef"
    git_run(repo, "update-index", "--add", "--cacheinfo", f"120000,{target},alias.txt")
    git_run(repo, "update-index", "--add", "--cacheinfo", f"160000,{gitlink},vendor/lib")
    git_run(repo, "commit", "-q", "-m", "link and submodule", date=_when(1))
    pin = git_run(repo, "rev-parse", "HEAD")

    with RepoSnapshot(repo, pin) as snap:
        modes = {e.path: e.mode for e in snap.entries()}
        assert modes == {"alias.txt": "120000", "real.txt": "100644", "vendor/lib": "160000"}
        assert {e.path: e.blob_sha for e in snap.entries()}["vendor/lib"] == gitlink
        assert snap.classify("alias.txt") == "link"
        assert snap.classify("vendor/lib") == "submodule"
        assert snap.read_text("alias.txt") is None
        assert snap.read_text("vendor/lib") is None
        assert snap.read_bytes("alias.txt") == b"real.txt"  # a link is a blob holding its target
        with pytest.raises(RepoError, match="submodule"):
            snap.read_bytes("vendor/lib")


def test_reads_large_and_repeated_blobs_through_a_single_cat_file_process(git_repo_factory, monkeypatch):
    big = bytes(range(256)) * 2000  # 512000 bytes: well past any pipe buffer
    repo, shas = git_repo_factory([
        (_when(1), {"big.bin": big, "small.txt": b"s\n", "empty.txt": b"", "also-small.txt": b"s\n"}),
    ])
    started: list[list[str]] = []

    class SpyPopen(subprocess.Popen):
        def __init__(self, args, *popen_args, **kwargs):
            started.append(list(args))
            super().__init__(args, *popen_args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", SpyPopen)

    with RepoSnapshot(repo, shas[0]) as snap:
        assert snap.read_bytes("big.bin") == big
        assert snap.read_bytes("small.txt") == b"s\n"
        assert snap.read_bytes("empty.txt") == b""
        assert snap.read_bytes("big.bin") == big
        assert snap.read_bytes("also-small.txt") == b"s\n"
        assert snap.classify("big.bin") == "binary"

    assert len([cmd for cmd in started if "cat-file" in cmd]) == 1


def test_a_closed_snapshot_refuses_to_read_and_close_is_idempotent(git_repo_factory):
    repo, shas = git_repo_factory([(_when(1), {"a.txt": b"a\n"})])
    snap = RepoSnapshot(repo, shas[0])
    assert snap.read_bytes("a.txt") == b"a\n"

    snap.close()
    snap.close()

    with pytest.raises(RepoError, match="closed"):
        snap.read_bytes("a.txt")


def test_non_ascii_paths_come_back_unquoted(git_repo_factory):
    path = "src/città/è.txt"
    repo, shas = git_repo_factory([(_when(1), {path: b"x\n"})])

    with RepoSnapshot(repo, shas[0]) as snap:
        assert [e.path for e in snap.entries()] == [path]
        assert snap.read_bytes(path) == b"x\n"
        assert snap.commits_by_path() == {path: frozenset({shas[0]})}


def test_a_non_utf8_path_name_is_a_repo_error(git_repo_factory, git_run):
    repo, _ = git_repo_factory([(_when(2), {"seed.txt": b"s\n"})])
    blob = git_run(repo, "hash-object", "-w", "--stdin", stdin=b"x\n")
    tree = git_run(repo, "mktree", "-z", stdin=f"100644 blob {blob}\t".encode() + b"caff\xe8.txt\x00")
    pin = git_run(repo, "commit-tree", tree, "-m", "latin-1 file name", date=_when(1))

    with RepoSnapshot(repo, pin) as snap:
        with pytest.raises(RepoError, match="UTF-8"):
            snap.entries()


# ---------------------------------------------------------------------------
# RepoSnapshot - commits per path
# ---------------------------------------------------------------------------


def test_commits_by_path_window_is_open_at_start(git_repo_factory):
    repo, shas = git_repo_factory([
        (_when(100), {"src/a.java": b"v1\n", "src/old.java": b"o\n"}),
        (_when(90, -3600), {"src/inside-git-margin.java": b"m\n"}),  # 1 h older than the window
        (_when(90), {"src/a.java": b"v2\n"}),  # exactly window_days before the pin: excluded
        (_when(90, 1), {"src/c.java": b"c\n"}),  # one second inside the window: included
        (_when(50), {"src/a.java": b"v3\n", "src/b.java": b"b1\n"}),
        (_when(1), {"src/b.java": b"b2\n"}),
        (_when(0), {"src/a.java": b"v4\n"}),  # the pin itself: the window is closed at that end
    ])

    with RepoSnapshot(repo, shas[-1]) as snap:
        assert snap.commits_by_path() == {
            "src/a.java": frozenset({shas[4], shas[6]}),
            "src/b.java": frozenset({shas[4], shas[5]}),
            "src/c.java": frozenset({shas[3]}),
        }
        assert snap.commits_by_path(window_days=7) == {
            "src/a.java": frozenset({shas[6]}),
            "src/b.java": frozenset({shas[5]}),
        }
        everything = snap.commits_by_path(window_days=365)
    assert everything["src/old.java"] == frozenset({shas[0]})  # a root commit is a commit like any other
    assert everything["src/a.java"] == frozenset({shas[0], shas[2], shas[4], shas[6]})


def test_commits_by_path_returns_sorted_frozensets(git_repo_factory):
    repo, shas = git_repo_factory([
        (_when(3), {"z.txt": b"1\n", "a.txt": b"1\n"}),
        (_when(2), {"m.txt": b"1\n", "a.txt": b"2\n"}),
    ])

    with RepoSnapshot(repo, shas[-1]) as snap:
        result = snap.commits_by_path()

    assert list(result) == ["a.txt", "m.txt", "z.txt"]
    assert all(isinstance(value, frozenset) for value in result.values())


def test_commits_after_the_pin_are_ignored(git_repo_factory):
    repo, shas = git_repo_factory([
        (_when(10), {"x.txt": b"v1\n"}),
        (_when(5), {"x.txt": b"v2\n", "y.txt": b"y\n"}),
        (_when(0), {"x.txt": b"v3\n"}),
        (_when(-1), {"x.txt": b"v4\n", "z.txt": b"z\n"}),
        (_when(-2), {"z.txt": b"z2\n"}),
    ])

    with RepoSnapshot(repo, shas[2]) as snap:
        assert snap.commits_by_path() == {
            "x.txt": frozenset({shas[0], shas[1], shas[2]}),
            "y.txt": frozenset({shas[1]}),
        }
        assert [e.path for e in snap.entries()] == ["x.txt", "y.txt"]
        assert snap.read_bytes("x.txt") == b"v3\n"


def test_commits_by_path_follows_only_commits_reachable_from_the_pin_and_skips_merges(git_repo_factory, git_run):
    repo, shas = git_repo_factory([
        (_when(20), {"base.txt": b"b\n"}),
        (_when(10), {"main.txt": b"m\n"}),
    ])
    git_run(repo, "checkout", "-q", "-b", "side", shas[0])
    (repo / "side.txt").write_bytes(b"s\n")
    git_run(repo, "add", "-A")
    git_run(repo, "commit", "-q", "-m", "side", date=_when(15))
    side = git_run(repo, "rev-parse", "HEAD")
    git_run(repo, "checkout", "-q", "main")
    git_run(repo, "merge", "--no-ff", "--no-edit", "-q", "side", date=_when(5))
    merge = git_run(repo, "rev-parse", "HEAD")
    git_run(repo, "checkout", "-q", "-b", "other", shas[1])
    (repo / "other.txt").write_bytes(b"o\n")
    git_run(repo, "add", "-A")
    git_run(repo, "commit", "-q", "-m", "never merged", date=_when(3))

    with RepoSnapshot(repo, merge) as snap:
        result = snap.commits_by_path()

    assert result == {
        "base.txt": frozenset({shas[0]}),
        "main.txt": frozenset({shas[1]}),
        "side.txt": frozenset({side}),
    }
    assert merge not in set().union(*result.values())


def test_commits_by_path_lists_both_sides_of_a_rename(git_repo_factory):
    repo, shas = git_repo_factory([
        (_when(10), {"old.txt": b"the same content, long enough to be detected as a rename\n"}),
        (_when(5), {"old.txt": None, "new.txt": b"the same content, long enough to be detected as a rename\n"}),
    ])

    with RepoSnapshot(repo, shas[-1]) as snap:
        assert snap.commits_by_path() == {
            "old.txt": frozenset({shas[0], shas[1]}),
            "new.txt": frozenset({shas[1]}),
        }


def test_commits_by_path_skips_commits_without_changes(git_repo_factory):
    repo, shas = git_repo_factory([
        (_when(10), {"a.txt": b"1\n"}),
        (_when(5), {}),  # an empty commit
        (_when(1), {"b.txt": b"1\n"}),
    ])

    with RepoSnapshot(repo, shas[-1]) as snap:
        result = snap.commits_by_path()

    assert result == {"a.txt": frozenset({shas[0]}), "b.txt": frozenset({shas[2]})}


@pytest.mark.parametrize("window_days", [0, -1])
def test_commits_by_path_rejects_a_non_positive_window(git_repo_factory, window_days):
    repo, shas = git_repo_factory([(_when(1), {"a.txt": b"1\n"})])

    with RepoSnapshot(repo, shas[0]) as snap:
        with pytest.raises(ValueError, match="window_days"):
            snap.commits_by_path(window_days=window_days)


# ---------------------------------------------------------------------------
# RepoSnapshot - resolving the pin and failing cleanly
# ---------------------------------------------------------------------------


def test_short_pin_resolves_to_full_sha(git_repo_factory):
    repo, shas = git_repo_factory([(_when(2), {"a": b"1\n"}), (_when(1), {"a": b"2\n"})])

    with RepoSnapshot(repo, shas[0][:7]) as short, RepoSnapshot(repo, shas[0].upper()) as upper:
        assert short.commit == shas[0]
        assert upper.commit == shas[0]
        assert short.read_bytes("a") == b"1\n"


def test_unknown_commit_and_non_repo_raise_repo_error(tmp_path, git_repo_factory, git_run):
    repo, shas = git_repo_factory([(_when(1), {"a.txt": b"1\n"})])
    blob = git_run(repo, "rev-parse", f"{shas[0]}:a.txt")
    plain = tmp_path / "plain"
    plain.mkdir()
    inside_a_repo = repo / "not-a-checkout"
    inside_a_repo.mkdir()

    with pytest.raises(RepoError, match="not found"):
        RepoSnapshot(repo, FULL_SHA)
    with pytest.raises(RepoError, match="not found"):
        RepoSnapshot(repo, "abcdef0")
    with pytest.raises(RepoError):
        RepoSnapshot(repo, blob)  # an object that is not a commit
    with pytest.raises(RepoError):
        RepoSnapshot(plain, shas[0])
    with pytest.raises(RepoError):
        RepoSnapshot(inside_a_repo, shas[0])  # git must not climb into the repo that contains it
    with pytest.raises(RepoError, match="not a folder"):
        RepoSnapshot(tmp_path / "missing", shas[0])


@pytest.mark.parametrize("pin", ["", "main", "HEAD", "--help", "-1", "abc", "g" * 40, "a" * 65, f"{FULL_SHA}\n"])
def test_a_pin_that_is_not_a_hex_commit_id_is_a_repo_error(git_repo_factory, pin):
    repo, _ = git_repo_factory([(_when(1), {"a.txt": b"1\n"})])

    with pytest.raises(RepoError, match="hex"):
        RepoSnapshot(repo, pin)


def test_missing_git_executable_raises_repo_error(git_repo_factory, tmp_path, monkeypatch):
    repo, shas = git_repo_factory([(_when(1), {"a.txt": b"1\n"})])
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    with pytest.raises(RepoError, match="executable") as refused:
        RepoSnapshot(repo, shas[0])
    assert refused.value.kind == "git-missing"


# ---------------------------------------------------------------------------
# RepoError.kind (ruling R39): what a caller acts on, never read from the message
# ---------------------------------------------------------------------------


def test_repo_errors_carry_a_machine_readable_kind(tmp_path, git_repo_factory, git_run):
    repo, shas = git_repo_factory([(_when(2), {"a.txt": b"1\n"}), (_when(1), {"a.txt": b"2\n"})])
    plain = tmp_path / "plain"
    plain.mkdir()
    inside_a_repo = repo / "not-a-checkout"
    inside_a_repo.mkdir()
    shallow = tmp_path / "shallow-clone"
    git_run(repo, "clone", "-q", "--no-local", "--depth", "1", str(repo), str(shallow))

    def kind_of(checkout: Path, pin: str) -> str:
        with pytest.raises(RepoError) as refused:
            RepoSnapshot(checkout, pin)
        return refused.value.kind

    assert kind_of(tmp_path / "nowhere", shas[0]) == "missing"
    assert kind_of(plain, shas[0]) == "not-a-repo"
    assert kind_of(inside_a_repo, shas[0]) == "not-a-repo"  # git must not climb into the repo around it
    assert kind_of(repo, FULL_SHA) == "commit-missing"
    assert kind_of(repo, "abcdef0") == "commit-missing"
    assert kind_of(shallow, shas[0]) == "shallow"
    assert kind_of(repo, "main") == "other"  # not a hex commit id: nothing a clone would cure
    abbreviation = shas[0][:7]
    git_run(repo, "branch", abbreviation, shas[1])
    assert kind_of(repo, abbreviation) == "other"  # a ref shadows the pin


def test_repo_error_kind_defaults_to_other_and_is_validated():
    assert RepoError("something").kind == "other"
    assert RepoError("something", kind="shallow").kind == "shallow"
    assert str(RepoError("the text stays as it is", kind="missing")) == "the text stays as it is"
    with pytest.raises(ValueError, match="kind"):
        RepoError("something", kind="not-a-kind")


def test_every_raise_site_of_repo_error_names_its_kind():
    tree = ast.parse(Path(repos_module.__file__).read_text(encoding="utf-8"))
    raises = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and getattr(node.exc.func, "id", "") == "RepoError"
    ]
    assert raises  # the walk finds the sites it is meant to guard
    assert [node.lineno for node in raises if all(keyword.arg != "kind" for keyword in node.exc.keywords)] == []


# ---------------------------------------------------------------------------
# RepoSnapshot - hardening (ruling R28): shallow and partial clones, shadowed pins
# ---------------------------------------------------------------------------


def test_a_shallow_clone_is_refused(tmp_path, git_repo_factory, git_run):
    # A shallow boundary commit looks like a root commit that touches every file: it would
    # silently inflate every churn figure, so the repo is refused, naming the checkout.
    repo, shas = git_repo_factory([(_when(2), {"a.txt": b"1\n"}), (_when(1), {"a.txt": b"2\n"})])
    shallow = tmp_path / "shallow-clone"
    git_run(repo, "clone", "-q", "--no-local", "--depth", "1", str(repo), str(shallow))  # --no-local: a local clone ignores --depth
    assert git_run(shallow, "rev-parse", "--is-shallow-repository") == "true"  # the fixture is what it claims

    with pytest.raises(RepoError, match="shallow") as refused:
        RepoSnapshot(shallow, shas[-1])
    assert "full clone" in str(refused.value)
    assert str(shallow) in str(refused.value)
    with pytest.raises(RepoError, match="shallow"):
        RepoSnapshot(shallow, shas[0])  # even a pin the shallow clone lacks: the cause is the clone, not the pin
    with RepoSnapshot(repo, shas[-1]) as full:  # the full repo it came from is fine
        assert full.commit == shas[-1]


def test_the_isolated_env_forbids_lazy_fetch_whatever_the_caller_sets(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_NO_LAZY_FETCH", "0")

    assert _isolated_env(tmp_path)["GIT_NO_LAZY_FETCH"] == "1"


def test_a_partial_clone_never_fetches_a_missing_blob(tmp_path, git_repo_factory, git_run):
    # Reading must not write into the checkout (invariant 4): a blob the partial clone lacks is
    # reported missing, never fetched from the promisor remote.
    repo, shas = git_repo_factory([(_when(1), {"a.txt": b"1\n"})])
    git_run(repo, "config", "uploadpack.allowFilter", "true")
    git_run(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    partial = tmp_path / "partial-clone"
    git_run(repo, "clone", "-q", "--no-local", "--no-checkout", "--filter=blob:none", str(repo), str(partial))
    before = git_run(partial, "count-objects", "-v")

    with RepoSnapshot(partial, shas[0]) as snap:
        assert [entry.path for entry in snap.entries()] == ["a.txt"]  # trees come with a blob:none clone
        with pytest.raises(RepoError, match="missing"):
            snap.read_bytes("a.txt")

    assert git_run(partial, "count-objects", "-v") == before


def test_a_branch_named_like_the_abbreviated_pin_cannot_shadow_the_commit(git_repo_factory, git_run):
    repo, shas = git_repo_factory([(_when(2), {"a.txt": b"1\n"}), (_when(1), {"a.txt": b"2\n"})])
    abbreviation = shas[0][:7]
    git_run(repo, "branch", abbreviation, shas[1])  # a ref named like the abbreviation of ANOTHER commit

    with pytest.raises(RepoError, match="does not start with") as refused:
        RepoSnapshot(repo, abbreviation)
    assert abbreviation in str(refused.value)
    # The upper-case spelling is shadowed only if a ref of that exact name exists. On a case-insensitive filesystem
    # (NTFS, APFS) the loose ref file ``abc1234`` already answers to ``ABC1234``; on ext4 it does not, and git reads
    # ``ABC1234`` as an upper-case hex abbreviation of the commit itself. Create the ref explicitly, so that the shadow
    # exists on every filesystem (``-f``: on a case-insensitive one it is the same ref, moved to the same commit).
    git_run(repo, "branch", "-f", abbreviation.upper(), shas[1])
    with pytest.raises(RepoError, match="does not start with"):
        RepoSnapshot(repo, abbreviation.upper())
    with RepoSnapshot(repo, shas[0]) as full, RepoSnapshot(repo, shas[1][:8]) as other:
        assert full.commit == shas[0]  # a full id is never shadowed
        assert other.commit == shas[1]


def test_read_classified_gives_the_kind_and_the_bytes_with_one_blob_read(git_repo_factory, monkeypatch):
    repo, shas = git_repo_factory([
        (_when(1), {"t.txt": "caffè\r\n".encode("utf-8"), "l1.txt": b"caff\xe8", "b.bin": b"a\x00b"}),
    ])
    reads: list[str] = []
    original = RepoSnapshot._read_blob

    def counting(self, sha):
        reads.append(sha)
        return original(self, sha)

    monkeypatch.setattr(RepoSnapshot, "_read_blob", counting)

    with RepoSnapshot(repo, shas[0]) as snap:
        assert snap.read_classified("t.txt") == ("text", "caffè\r\n".encode("utf-8"))  # raw bytes: no normalization
        assert snap.read_classified("l1.txt") == ("non-utf8", b"caff\xe8")
        assert snap.read_classified("b.bin") == ("binary", b"a\x00b")
        with pytest.raises(KeyError):
            snap.read_classified("nope.txt")

    assert len(reads) == 3


# ---------------------------------------------------------------------------
# RepoSnapshot - isolation from the environment
# ---------------------------------------------------------------------------

_HOSTILE_CONFIG = "[core]\n\tautocrlf = true\n[diff]\n\trenames = copies\n"


def test_hostile_git_config_does_not_change_results(git_repo_factory, tmp_path, monkeypatch):
    content = b"line one, long enough to be seen as the same file\r\nline two\r\n"
    repo, shas = git_repo_factory([
        (_when(10), {"old.txt": content, "src/a.txt": b"a\n"}),
        (_when(5), {"old.txt": None, "new.txt": content}),
        (_when(1), {"src/a.txt": b"a2\n"}),
    ])

    def observe() -> tuple:
        with RepoSnapshot(repo, shas[-1]) as snap:
            entries = snap.entries()
            return entries, {e.path: snap.read_bytes(e.path) for e in entries}, snap.commits_by_path()

    baseline = observe()
    hostile = tmp_path / "hostile.gitconfig"
    hostile.write_text(_HOSTILE_CONFIG, encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(hostile))

    # Control: the hostile file is not a dud. A plain `git log` in the same process environment
    # reports the rename as a single path (diff.renames=copies); the snapshot must still see both.
    plain = subprocess.run(
        ["git", "log", "-1", "--name-only", "--format=", shas[1]], cwd=repo, capture_output=True, check=True
    ).stdout.decode()
    assert plain.split() == ["new.txt"]

    assert observe() == baseline
    assert baseline[1]["new.txt"] == content  # CRLF kept: no autocrlf on the way out
    assert baseline[2]["old.txt"] == frozenset({shas[0], shas[1]})


def test_an_inherited_git_dir_variable_is_ignored(git_repo_factory, tmp_path, monkeypatch):
    repo, shas = git_repo_factory([(_when(1), {"a.txt": b"1\n"})])
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nowhere"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path / "nowhere"))

    with RepoSnapshot(repo, shas[0]) as snap:
        assert snap.read_bytes("a.txt") == b"1\n"
        assert snap.commits_by_path() == {"a.txt": frozenset({shas[0]})}


# ---------------------------------------------------------------------------
# snapshot_for
# ---------------------------------------------------------------------------


def test_snapshot_for_opens_the_checkout_of_the_repo_id(tmp_path, git_repo_factory):
    repo, shas = git_repo_factory([(_when(1), {"a.txt": b"1\n"})])
    cfg = {"asis_checkouts_dir": str(repo.parent)}

    with snapshot_for(tmp_path / "project", repo.name, shas[0][:10], cfg) as snap:
        assert snap.checkout == repo
        assert snap.commit == shas[0]


def test_snapshot_for_reads_the_default_checkouts_dir_under_the_project(tmp_path, git_repo_factory):
    repo, shas = git_repo_factory([(_when(1), {"a.txt": b"1\n"})])
    project = tmp_path / "project"
    checkout = project / "as-is" / ".checkouts" / "ba-back-end"
    checkout.parent.mkdir(parents=True)
    repo.rename(checkout)

    with snapshot_for(project, "ba-back-end", shas[0], {}) as snap:
        assert snap.checkout == checkout
        assert snap.read_bytes("a.txt") == b"1\n"


@pytest.mark.parametrize("repo_id", ["", "..", "../escape", "a/b", "a\\b", "-x", ".hidden", "name\n"])
def test_snapshot_for_rejects_a_repo_id_that_is_not_a_plain_folder_name(tmp_path, repo_id):
    with pytest.raises(RepoError, match="repo id"):
        snapshot_for(tmp_path, repo_id, FULL_SHA, {})


# ---------------------------------------------------------------------------
# config - flat keys of .sdlc-local.json
# ---------------------------------------------------------------------------


def test_config_defaults_and_bad_values(tmp_path):
    assert read_sdlc_local(tmp_path) == {}
    assert criticality_weight({}) == Fraction(1, 2)
    assert usd_per_mtok({}) == (Fraction(3), Fraction(15))
    assert interaction_language({}) == "it"
    assert checkouts_dir(tmp_path, {}) == tmp_path / "as-is" / ".checkouts"

    assert criticality_weight({"asis_criticality_weight": "0.25"}) == Fraction(1, 4)
    assert criticality_weight({"asis_criticality_weight": "2"}) == Fraction(2)
    prices = usd_per_mtok({"asis_usd_per_mtok_in": "2.5", "asis_usd_per_mtok_out": "12"})
    assert prices == (Fraction(5, 2), Fraction(12))
    assert interaction_language({"interaction_language": "en"}) == "en"

    bad_numbers = ["abc", "", "-1", "+1", "1e3", ".5", "1.", "0,5", " 1", "1 ", "1\n", "١", "1.2.3"]
    for bad in bad_numbers:
        with pytest.raises(ValueError, match="asis_criticality_weight"):
            criticality_weight({"asis_criticality_weight": bad})
        with pytest.raises(ValueError, match="asis_usd_per_mtok_in"):
            usd_per_mtok({"asis_usd_per_mtok_in": bad})
        with pytest.raises(ValueError, match="asis_usd_per_mtok_out"):
            usd_per_mtok({"asis_usd_per_mtok_out": bad})
    with pytest.raises(ValueError, match="interaction_language"):
        interaction_language({"interaction_language": "  "})


def test_checkouts_dir_relative_to_project_root(tmp_path):
    assert checkouts_dir(tmp_path, {"asis_checkouts_dir": "work/clones"}) == tmp_path / "work" / "clones"
    absolute = tmp_path / "elsewhere" / "clones"
    assert checkouts_dir(tmp_path / "project", {"asis_checkouts_dir": str(absolute)}) == absolute
    with pytest.raises(ValueError, match="asis_checkouts_dir"):
        checkouts_dir(tmp_path, {"asis_checkouts_dir": ""})


def test_read_sdlc_local_keeps_only_string_values(tmp_path):
    document = {
        "project_repo": "specs",
        "asis_repos": "a,b",
        "asis_criticality_weight": "0.5",
        "retries": 3,
        "verbose": True,
        "nested": {"k": "v"},
        "missing": None,
        "list": ["x"],
    }
    (tmp_path / ".sdlc-local.json").write_text(json.dumps(document), encoding="utf-8")

    assert read_sdlc_local(tmp_path) == {
        "project_repo": "specs",
        "asis_repos": "a,b",
        "asis_criticality_weight": "0.5",
    }


def test_read_sdlc_local_explicit_path_replaces_the_default(tmp_path):
    (tmp_path / ".sdlc-local.json").write_text('{"k": "default"}', encoding="utf-8")
    other = tmp_path / "other.json"
    other.write_text('{"k": "explicit"}', encoding="utf-8")

    assert read_sdlc_local(tmp_path, other) == {"k": "explicit"}
    with pytest.raises(ValueError, match="not found"):
        read_sdlc_local(tmp_path, tmp_path / "absent.json")


def test_read_sdlc_local_tolerates_a_utf8_bom(tmp_path):
    (tmp_path / ".sdlc-local.json").write_bytes(b"\xef\xbb\xbf" + '{"interaction_language": "en"}'.encode("utf-8"))

    assert read_sdlc_local(tmp_path) == {"interaction_language": "en"}


@pytest.mark.parametrize(
    "raw",
    [b"[1, 2]", b'"text"', b"null", b"{not json", b"", b"\xff\xfe{}", b'{"k": "caff\xe8"}'],
)
def test_read_sdlc_local_rejects_what_is_not_a_json_object(tmp_path, raw):
    (tmp_path / ".sdlc-local.json").write_bytes(raw)

    with pytest.raises(ValueError, match=r"\.sdlc-local\.json"):
        read_sdlc_local(tmp_path)


def test_read_sdlc_local_unreadable_default_is_a_value_error(tmp_path):
    (tmp_path / ".sdlc-local.json").mkdir()

    with pytest.raises(ValueError, match=r"\.sdlc-local\.json"):
        read_sdlc_local(tmp_path)


def test_tree_entry_is_immutable():
    entry = TreeEntry(path="a", blob_sha="b" * 40, mode="100644")

    with pytest.raises(AttributeError):
        entry.path = "other"
