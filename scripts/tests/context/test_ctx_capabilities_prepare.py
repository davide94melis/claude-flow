"""`capabilities-prepare` on the demo (Task 6 of plan 04d), in process.

`built6` is the copy of `post_phase3_project` after `capabilities-build`: read-only. Tests that run `prepare` or assert
the absence of a file work on a fresh copy.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from phase6_helpers import MAP, built_copy, copy_project, map_rows
from sdlc_asis import bridge_capabilities as bc
from sdlc_asis import egress
from sdlc_asis.egress import EGRESS_LOG
from sdlc_asis.scan import ScanEnvironmentError
from sdlc_asis.slices import slice_id

AT = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def built6(post_phase3_project, tmp_path_factory):
    return built_copy(post_phase3_project, tmp_path_factory.mktemp("built6"))


@pytest.fixture(scope="module")
def prepared(built6, tmp_path_factory):
    """(root, args, egress-log lines added): one prepare on a copy of the built project."""
    root = copy_project(built6, tmp_path_factory.mktemp("prepared"))
    before = (root / EGRESS_LOG).read_text("utf-8").splitlines()
    path = bc.prepare(root, now=lambda: AT)
    after = (root / EGRESS_LOG).read_text("utf-8").splitlines()
    return root, json.loads(path.read_text("utf-8")), after[len(before):]


def _l1(root: Path) -> list[str]:
    return sorted({r["capability"] for r in map_rows(root) if r["level"] == "1"})


def test_prepare_writes_args_with_trees_and_absolute_payload_paths(prepared):
    root, args, _added = prepared
    assert args["model"] is None and args["language"] and args["prompt_version"] == bc.PROMPT_VERSION
    assert args["capability_map_sha256"]
    assert args["trees"], args["skipped"]
    for tree in args["trees"]:
        assert tree["tree"] in _l1(root)
        payload = Path(tree["payload_path"])
        assert payload.is_absolute() and payload.is_file()
        assert payload.name == bc.payload_file_name(tree["tree"])
        assert payload.parent.name == "capabilities" and payload.parent.parent.name == ".work"
    assert set(args["estimates"]) == {t["tree"] for t in args["trees"]}
    for item in args["estimates"].values():
        assert item["agents"] == 1 and item["tokens_with_agent_context"] >= item["tokens_in"] + item["tokens_out"]
    assert {s["reason"] for s in args["skipped"]} <= {
        "not a level-1 capability of the map",
        "no file of a selected slice in a granted and pinned repo",
        "nothing to name and no declared claim to judge",
    }


def test_payload_holds_only_files_of_selected_slices_and_the_outline(prepared):
    root, args, _added = prepared
    selection = set(json.loads((root / "as-is/slice-selection.json").read_text("utf-8"))["slices"])
    purchased = {
        f"@{r['repo']}/{r['path']}"
        for r in (json.loads(line) for line in (root / "as-is/inventory.jsonl").read_text("utf-8").splitlines() if line)
        if r["role"] == "code" and r["content"] == "text" and slice_id(r["repo"], r["module"]) in selection
    }
    assert purchased
    for tree in args["trees"]:
        assert set(tree["sources"]) <= purchased
        for cap in tree["capabilities"]:
            assert set(cap["sources"]) <= purchased
    for tree in args["trees"]:
        text = Path(tree["payload_path"]).read_text("utf-8")
        assert text.startswith(f"=== {MAP}#{tree['tree']} ===")
        # the outline may name every unit of the tree; the code blocks are the purchased files only
        blocks = [line for line in text.splitlines() if line.startswith("=== ")]
        assert blocks == [f"=== {MAP}#{tree['tree']} ==="] + [f"=== {s} ===" for s in tree["sources"]]
        assert not any("NotificationService.java" in b for b in blocks) and "NotificationService.java" not in str(tree["sources"])
        assert f"capability tree {tree['tree']}" in text
        for source in tree["sources"]:
            assert source.startswith("@of-legacy/") and "/common/" not in source
            assert f"=== {source} ===" in text
        assert not any(s.startswith("as-is/") for s in tree["sources"])


def test_every_capability_to_name_has_its_own_sources(prepared):
    root, args, _added = prepared
    rows = map_rows(root)
    l1_of_l2 = {r["member"]: r["capability"] for r in rows if r["level"] == "1"}
    l2_of_l3 = {r["member"]: r["capability"] for r in rows if r["level"] == "2"}
    seen_to_name = 0
    for tree in args["trees"]:
        caps = {c["id"]: c for c in tree["capabilities"]}
        assert tree["tree"] in caps and caps[tree["tree"]]["parent"] is None
        for cap in caps.values():
            assert set(cap["sources"]) <= set(tree["sources"])
            assert isinstance(cap["to_name"], bool)
            if cap["to_name"]:
                seen_to_name += 1
                assert cap["sources"], cap
            if cap["level"] == 3:
                assert l2_of_l3[cap["id"]] == cap["parent"]
            if cap["level"] == 2:
                assert l1_of_l2[cap["id"]] == tree["tree"] == cap["parent"]
    assert seen_to_name > 0


def test_declared_claims_with_capabilities_are_offered_with_labels(prepared):
    _root, args, _added = prepared
    by_id = {d["id"]: d for d in args["declared"]}
    assert set(by_id) == {"AS-RISK-001", "AS-HIST-001"}  # AS-ARCH-001 has no capabilities
    for item in by_id.values():
        assert item["labels"] == ["esportazione-fatture"] and item["trees"]
        assert {t["tree"] for t in args["trees"]} >= set(item["trees"])


def test_prepare_logs_every_payload_without_content(prepared):
    _root, args, added = prepared
    lines = [json.loads(line) for line in added]
    assert len(lines) == len(args["trees"]) + 1
    assert sum(1 for line in lines if line["prompt"] == bc.DECLARED_PROMPT) == 1
    raw = "\n".join(added)
    for item in args["declared"]:
        assert item["statement"] not in raw


def test_prepare_skips_unknown_trees_with_a_reason(built6, tmp_path):
    root = copy_project(built6, tmp_path)
    l2 = next(r["capability"] for r in map_rows(root) if r["level"] == "2")
    args = json.loads(bc.prepare(root, trees=["CAP-L1-99", l2], now=lambda: AT).read_text("utf-8"))
    assert args["trees"] == []
    assert args["skipped"] == [
        {"tree": "CAP-L1-99", "reason": "not a level-1 capability of the map"},
        {"tree": l2, "reason": "not a level-1 capability of the map"},
    ]


def test_prepare_without_map_is_an_environment_error(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path)
    with pytest.raises(ScanEnvironmentError):
        bc.prepare(root, now=lambda: AT)
    assert not (root / "as-is/.work/capabilities").exists()


def test_a_blocked_payload_writes_nothing(built6, tmp_path, monkeypatch):
    root = copy_project(built6, tmp_path)

    def blocked(*_args, **_kwargs):
        raise egress.EgressBlocked({"EMAIL": 1})

    monkeypatch.setattr(bc, "build_payload", blocked)
    with pytest.raises(egress.EgressBlocked):
        bc.prepare(root, now=lambda: AT)
    work = root / "as-is/.work/capabilities"
    assert not (work / "args.json").exists()
    assert not work.exists() or not list(work.glob("*.payload.md"))


def test_summary_counts_one_agent_per_tree(prepared):
    _root, args, _added = prepared
    lines = bc.summary_lines(args)
    assert lines[0].startswith(f"estimate: {len(args['trees'])} tree(s), ")
    assert lines[1].startswith("with agent context: about ")
    total = sum(i["tokens_with_agent_context"] for i in args["estimates"].values())
    assert f"{total:,}" in lines[1]
    assert lines[2:] == [f"skipped {s['tree']}: {s['reason']}" for s in args["skipped"]]


def test_guarded_declared_copy_redacts_like_the_phase_3_original(tmp_path):
    """The copy in bridge_capabilities must redact exactly as bridge._guarded_declared; only the logged prompt differs."""
    from sdlc_asis import bridge

    declared = [
        {"id": "AS-X-001", "statement": "Contact mario.rossi@example.com about the export", "slices": [], "labels": ["a"]},
        {"id": "AS-X-002", "statement": "Mail anna.bianchi@example.org and mario.rossi@example.com", "labels": ["b"]},
    ]
    out = {}
    for name, func in (("phase3", bridge._guarded_declared), ("phase6", bc._guarded_declared)):
        root = tmp_path / name
        (root / "as-is").mkdir(parents=True)
        out[name] = [d["statement"] for d in func(root, declared, lambda: AT)]
        out[name + "-log"] = json.loads((root / EGRESS_LOG).read_text("utf-8").splitlines()[-1])
    assert out["phase3"] == out["phase6"]
    assert "example.com" not in "".join(out["phase6"])
    assert out["phase3-log"]["prompt"] == "backend-rules:declared"
    assert out["phase6-log"]["prompt"] == bc.DECLARED_PROMPT


# -- final wave


def _git(repo: Path, *args: str) -> str:
    import subprocess

    done = subprocess.run(
        ["git", "-c", "user.email=t@example.org", "-c", "user.name=t", "-c", "core.autocrlf=false", *args],
        cwd=repo, capture_output=True, check=True,
    )
    return done.stdout.decode("utf-8").strip()


def test_a_personal_datum_in_a_purchased_file_never_reaches_the_payload(built6, tmp_path):
    """Invariant 3 end to end: a new commit in the copy of the code repo with an e-mail address in a selected file, the
    pin of the copy moved to it, then ``prepare``: the address is in no payload and no ``args.json``, and the egress
    log records an EMAIL redaction."""
    root = copy_project(built6, tmp_path)
    repo = root.parent / "of-legacy"
    target = repo / "be/src/main/java/it/demo/of/ordini/OrderValidator.java"
    old_pin = _git(repo, "rev-parse", "HEAD")
    target.write_bytes(target.read_bytes() + b"\n// contact: mario.rossi@example.com\n")
    _git(repo, "add", "--", target.relative_to(repo).as_posix())
    _git(repo, "commit", "-q", "-m", "contact line", "--", target.relative_to(repo).as_posix())
    new_pin = _git(repo, "rev-parse", "HEAD")
    assert new_pin != old_pin
    for rel in ("as-is/discovery/landscape.yaml", "as-is/manifest.json"):
        path = root / rel
        path.write_bytes(path.read_bytes().replace(old_pin.encode(), new_pin.encode()))
    before = (root / EGRESS_LOG).read_text("utf-8").splitlines()
    bc.prepare(root, now=lambda: AT)
    work = root / "as-is/.work/capabilities"
    payloads = list(work.glob("*.payload.md"))
    assert payloads and any("OrderValidator.java" in p.read_text("utf-8") for p in payloads)
    for path in [*payloads, work / "args.json"]:
        assert "mario.rossi@example.com" not in path.read_text("utf-8"), path.name
    added = [json.loads(line) for line in (root / EGRESS_LOG).read_text("utf-8").splitlines()[len(before):]]
    assert sum(line["redactions"].get("EMAIL", 0) for line in added if line["prompt"] == bc.PROMPT_NAME) >= 1
