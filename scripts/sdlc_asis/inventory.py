"""Phase-1 inventory: every file of the perimeter at the pinned commit (plan decisions DP10, DP11).

One row per file of the tree: language, role, module, lines of code, a decision-point indicator
and the churn of the last 90 days. ``inventory.jsonl`` is the PHOTOGRAPH of the perimeter at the
commit pins, rewritten whole by every scan; the denominator of every coverage figure.

A file that cannot be read as text is inventoried all the same: ``content`` says why
(``non-utf8``, ``binary``, ``link``, ``submodule``), ``loc`` and ``complexity`` are ``None``, and
a later extractor that skips the file must say so. A silent drop would be a coverage loss.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .lexing import mask
from .repos import RepoSnapshot, TreeEntry
from .spans import normalize_text

INVENTORY_PATH = "as-is/inventory.jsonl"
EXTRACTOR = "inventory"
EXTRACTOR_VERSION = "1.0"

_EXTENSION_LANGUAGES = {
    ".java": "java", ".jsp": "jsp", ".js": "javascript", ".ts": "typescript",
    ".sql": "sql", ".pks": "sql", ".pkb": "sql", ".pls": "sql",
    ".sh": "shell", ".properties": "properties", ".xml": "xml", ".yml": "yaml", ".yaml": "yaml",
    ".json": "json", ".html": "html", ".css": "css", ".md": "markdown", ".txt": "text",
    ".py": "python", ".cs": "csharp", ".cbl": "cobol", ".cob": "cobol", ".cpy": "copybook",
}
_NAME_LANGUAGES = {"crontab": "crontab", "Makefile": "make", "Dockerfile": "docker"}

_DATA_SEGMENTS = frozenset({
    "seed", "seeds", "fixture", "fixtures", "testdata", "test-data", "sample-data", "samples", "data", "exchange",
})
_DATA_EXTENSIONS = frozenset({".csv", ".tsv", ".dat", ".dump"})
_BUILD_NAMES = frozenset({"pom.xml", "build.gradle", "package.json", "Makefile"})
_CONFIG_LANGUAGES = frozenset({"properties", "yaml", "xml", "crontab"})
_CONFIG_EXTENSIONS = frozenset({".ini", ".conf", ".env"})
_DOC_LANGUAGES = frozenset({"markdown", "text"})
_CONTENT_ROLES = frozenset({"binary", "link", "submodule"})
# Programming languages: a directory called `data` or `samples` never turns their files into data.
_PROGRAMMING_LANGUAGES = frozenset({
    "java", "javascript", "typescript", "jsp", "csharp", "python", "cobol", "copybook", "shell",
})

# `package a.b.c;` at the start of a line, read on the masked text so that a comment or a text
# block that quotes one is not mistaken for the declaration.
_PACKAGE_RE = re.compile(
    r"^[ \t]*package[ \t\r\n]+([A-Za-z_$][\w$]*(?:[ \t\r\n]*\.[ \t\r\n]*[A-Za-z_$][\w$]*)*)[ \t\r\n]*;",
    re.MULTILINE,
)
_WHITESPACE = re.compile(r"\s+")

_C_LIKE_DECISIONS = re.compile(r"\b(?:if|for|while|case|catch)\b|&&|\|\|")
_SQL_DECISIONS = re.compile(r"\b(?:IF|ELSIF|LOOP|WHEN|EXCEPTION)\b", re.IGNORECASE)
_SHELL_DECISIONS = re.compile(r"\b(?:if|elif|for|while|case)\b|&&|\|\|")
_DECISIONS = {
    **dict.fromkeys(("java", "javascript", "jsp", "typescript", "csharp"), _C_LIKE_DECISIONS),
    "sql": _SQL_DECISIONS,
    "shell": _SHELL_DECISIONS,
}


def _basename(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def _extension(name: str) -> str:
    """Lower-cased extension of a file name, dot included (``.env`` is an extension); ``""`` if none."""
    dot = name.rfind(".")
    return name[dot:].lower() if dot >= 0 else ""


def language_of(path: str) -> str | None:
    """Language of a file, from its name (``crontab``, ``Makefile``, ``Dockerfile``) or its extension; else ``None``.

    The extension is compared in lower case. Unknown extensions (``.png``, ``.ini``, no extension)
    have no language.
    """
    name = _basename(path)
    return _NAME_LANGUAGES.get(name) or _EXTENSION_LANGUAGES.get(_extension(name))


def _in_data_directory(path: str) -> bool:
    return any(part.lower() in _DATA_SEGMENTS for part in path.split("/"))


def role_of(path: str, language: str | None, content: str) -> str:
    """Role of a file: ``code | config | data | build | doc | binary | link | submodule``.

    The first rule that applies wins:

    1. ``content`` is ``binary``, ``link`` or ``submodule`` (``text`` and ``non-utf8`` go on);
    2. ``data``: a directory or file name among ``seed``, ``seeds``, ``fixture``, ``fixtures``,
       ``testdata``, ``test-data``, ``sample-data``, ``samples``, ``data``, ``exchange`` (lower-cased
       before the comparison, whole names only), or the extension ``.csv``, ``.tsv``, ``.dat``,
       ``.dump``. The NAME rule does not apply to a file in a programming language (``java``,
       ``javascript``, ``typescript``, ``jsp``, ``csharp``, ``python``, ``cobol``, ``copybook``,
       ``shell``): a Java package ``com.x.data`` is code, wherever it lives. It still applies to every
       other file, ``.sql`` included (``db/seed/a.sql`` is data); the extension rule applies to all;
    3. ``build``: ``pom.xml``, ``build.gradle``, ``*.gradle``, ``package.json``, ``Makefile``;
    4. ``config``: language ``properties``, ``yaml``, ``xml`` or ``crontab``, or extension ``.ini``,
       ``.conf``, ``.env``;
    5. ``doc``: language ``markdown`` or ``text``;
    6. ``code``: any other recognised language;
    7. ``doc``: everything else.
    """
    if content in _CONTENT_ROLES:
        return content
    name = _basename(path)
    extension = _extension(name)
    if extension in _DATA_EXTENSIONS or (language not in _PROGRAMMING_LANGUAGES and _in_data_directory(path)):
        return "data"
    if name in _BUILD_NAMES or extension == ".gradle":
        return "build"
    if language in _CONFIG_LANGUAGES or extension in _CONFIG_EXTENSIONS:
        return "config"
    if language in _DOC_LANGUAGES:
        return "doc"
    return "code" if language is not None else "doc"


def _directory_module(path: str) -> str:
    directories = path.split("/")[:-1]
    return "/".join(directories[:2]) if directories else "."


def _module(path: str, masked_java: str | None) -> str:
    """The package declared in ``masked_java`` (masked Java text), else the directory module of ``path``."""
    found = _PACKAGE_RE.search(masked_java) if masked_java is not None else None
    return _WHITESPACE.sub("", found.group(1)) if found is not None else _directory_module(path)


def module_of(path: str, text: str | None) -> str:
    """Module of a file, the unit of a slice (DP11): the Java package, else the directory.

    For a ``.java`` file whose ``text`` declares a ``package``, the package (``it.x``). For every
    other file, and for a Java file without a package declaration or without ``text``: the first two
    directory segments of ``path`` (``fe/webapp``), the only one (``batch``), or ``.`` at the root.
    For non-Java files the directory is an approximation, and says so.
    """
    is_java = text is not None and _extension(_basename(path)) == ".java"
    return _module(path, mask(text, "java") if is_java else None)


def complexity(masked: str, language: str | None) -> int | None:
    """Count of decision-point tokens in ``masked`` text (comments and literals already blanked).

    An INDICATOR to rank files against each other, NOT McCabe's cyclomatic complexity: it counts
    keywords and operators, it knows nothing of the control-flow graph. ``java``, ``javascript``,
    ``jsp``, ``typescript`` and ``csharp``: ``if for while case catch && ||``. ``sql``, any case:
    ``IF ELSIF LOOP WHEN EXCEPTION`` (the ``IF`` of ``END IF`` and the ``LOOP`` of ``END LOOP`` count
    too). ``shell``: ``if elif for while case && ||``. Any other language: ``None``.

    The text is expected masked (``lexing.mask``), so that a keyword in a comment or a literal does
    not count; ``inventory_rows`` does so.
    """
    pattern = _DECISIONS.get(language) if language is not None else None
    return len(pattern.findall(masked)) if pattern is not None else None


def _lines_of_code(text: str) -> int:
    """Lines that are not blank (empty or whitespace only), counted on the LF-split text as the spans are."""
    return sum(1 for line in text.split("\n") if line.strip())


def _non_utf8_java(path: str, content: str, raw: bytes | None) -> str | None:
    """Masked text of a ``.java`` file that is not valid UTF-8, to read its package from; else ``None``.

    The ``package`` line is ASCII and ISO-8859-1 decodes any byte, so a legacy Java file stays in
    its package (its slice) although its comments are not UTF-8.
    """
    if content == "non-utf8" and raw is not None and _extension(_basename(path)) == ".java":
        return mask(raw.decode("latin-1"), "java")
    return None


def _row(snapshot: RepoSnapshot, repo_id: str, entry: TreeEntry, churn: dict[str, int]) -> dict:
    content, raw = snapshot.read_classified(entry.path)
    text = normalize_text(raw) if content == "text" and raw is not None else None
    language = language_of(entry.path)
    masked = mask(text, language) if text is not None else None
    masked_java = masked if language == "java" and masked is not None else _non_utf8_java(entry.path, content, raw)
    return {
        "repo": repo_id,
        "path": entry.path,
        "module": _module(entry.path, masked_java),
        "language": language,
        "role": role_of(entry.path, language, content),
        "content": content,
        "blob_sha": entry.blob_sha,
        "loc": _lines_of_code(text) if text is not None else None,
        "complexity": complexity(masked, language) if masked is not None else None,
        "churn_90d": churn.get(entry.path, 0),
    }


def inventory_rows(snapshot: RepoSnapshot, repo_id: str, churn: dict[str, int]) -> list[dict]:
    """One row per file of the tree at the pinned commit, ordered by path.

    Keys, in this order: ``repo, path, module, language, role, content, blob_sha, loc, complexity,
    churn_90d``. ``content`` is ``text``, ``non-utf8``, ``binary``, ``link`` or ``submodule``;
    ``loc`` (lines that are not blank, on the LF-normalized text) is ``None`` unless the content is
    ``text``, and so is ``complexity``, computed on the masked text. ``blob_sha`` is the git blob
    (the gitlink commit for a submodule). ``churn`` maps a path to its commit count of the window;
    a file it does not list has 0.

    Raises:
        RepoError: git fails, or a path name is not valid UTF-8.
    """
    rows = [_row(snapshot, repo_id, entry, churn) for entry in snapshot.entries()]
    return sorted(rows, key=lambda row: row["path"])


def write_inventory(project_root: Path, rows: list[dict]) -> str:
    """Write ``as-is/inventory.jsonl`` (one JSON line per file, LF, rows ordered by repo then path) and return its sha256.

    The whole file is rewritten: the inventory is a photograph, not a log (DP10). The same rows
    give the same bytes, whatever order they come in.
    """
    ordered = sorted(rows, key=lambda row: (row["repo"], row["path"]))
    payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in ordered).encode("utf-8")
    target = Path(project_root) / INVENTORY_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()
