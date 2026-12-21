"""Local inventory of changed Python paths at two pinned Git commits."""

from __future__ import annotations

import ast
import json
import re
import warnings
from pathlib import Path
from typing import Any

from examples.change_review import (
    SOURCE_BYTES,
    SYMBOL_LIMIT,
    _public_definitions,
    git,
    validate_review_commits,
)

MAX_INVENTORY_PATHS = 64
MAX_LISTING_BYTES = 64 * 1024
MAX_PATH_LENGTH = 200
MAX_PATCH_BYTES = 4 * 1024
MAX_INSPECTION_BYTES = 32 * 1024
SCOPE = "top-level public function and class names; AST inspection only"

# Git producer references below use v2.53.0 (67ad42147a7acc2af6074753ebd03d904476118f).


def _side(repository: Path, commit: str, path: str, oid_width: int) -> dict[str, Any]:
    # builtin/ls-tree.c:205-234 emits mode, type, OID and padded size, then a tab.
    # The -z branch at :162-181 writes the raw path followed by NUL.
    entry = git(repository, "ls-tree", "--full-tree", "--long", "-z", commit, "--", path,
                max_stdout=1024)
    result: dict[str, Any] = {
        "status": "absent", "mode": None, "size_bytes": None, "reason": None,
        "symbol_count": None, "symbols": None, "symbols_partial": None,
    }
    if not entry:
        return result
    metadata, delimiter, name = entry.partition(b"\t")
    if not delimiter or name != path.encode("utf-8") + b"\0":
        raise ValueError("inventory_tree_invalid: unexpected exact tree entry")
    mode, kind, oid, size_raw = metadata.decode("ascii").split()
    result["mode"] = mode
    result["size_bytes"] = int(size_raw) if size_raw.isascii() and size_raw.isdigit() else None
    if mode not in {"100644", "100755"}:
        return {**result, "status": "skipped", "reason": "unsupported_mode"}
    size = result["size_bytes"]
    if (kind != "blob" or size is None
            or len(oid) != oid_width or re.fullmatch(r"[0-9a-f]+", oid) is None):
        raise ValueError("inventory_tree_invalid: expected ordinary blob metadata")
    if size > SOURCE_BYTES:
        return {**result, "status": "skipped", "reason": "source_bytes_exceeded"}
    # builtin/cat-file.c:217-241 calls stream_blob (:96-101) for a blob OID,
    # streaming the object to stdout without a header or terminator.
    raw = git(repository, "cat-file", "blob", oid, max_stdout=SOURCE_BYTES)
    if len(raw) != size:
        raise ValueError("inventory_blob_invalid: blob byte count contradicts the tree")
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {**result, "status": "unparsed", "reason": "invalid_utf8"}
    try:
        # Parser warnings can print source excerpts or turn into errors under -Werror.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            warnings.simplefilter("ignore", SyntaxWarning)
            names = sorted(_public_definitions(ast.parse(source)))
    except SyntaxError:
        return {**result, "status": "unparsed", "reason": "syntax_error"}
    except (ValueError, RecursionError):
        return {**result, "status": "unparsed", "reason": "parser_error"}
    return {
        **result,
        "status": "inspected" if raw else "empty",
        "symbol_count": len(names),
        "symbols": [name[:80] for name in names[:SYMBOL_LIMIT]],
        "symbols_partial": len(names) > SYMBOL_LIMIT or any(len(name) > 80 for name in names),
    }


def inventory(repository: Path, before_commit: str, after_commit: str) -> dict[str, Any]:
    oid_width = validate_review_commits(repository, before_commit, after_commit, max_stdout=128)
    # builtin/diff-tree.c:200-202 compares the two trees. diff.c:5809-5811
    # sets the -z terminator and :6427-6434 passes each --name-only path to
    # quote.c:345-353, whose NUL branch emits the raw path followed by NUL.
    listing = git(
        repository, "diff-tree", "--no-commit-id", "-r", "--name-only", "-z", "--no-renames",
        "--no-ext-diff", "--no-textconv", "--ignore-submodules=none", "--no-relative",
        before_commit, after_commit, "--", ":(top,glob)**/*.py",
        literal_paths=False, max_stdout=MAX_LISTING_BYTES,
    )
    if listing and not listing.endswith(b"\0"):
        raise ValueError("inventory_listing_invalid: changed paths were not NUL-terminated")
    paths = sorted({path.decode("utf-8") for path in listing.split(b"\0")[:-1]})
    if len(paths) > MAX_INVENTORY_PATHS:
        raise ValueError(
            f"inventory_path_count_exceeded: more than {MAX_INVENTORY_PATHS} changed Python paths"
        )
    for path in paths:
        if (not path.endswith(".py") or len(path) > MAX_PATH_LENGTH
                or any(part in {"", ".", ".."} for part in path.split("/"))):
            raise ValueError("inventory_path_invalid: expected a bounded relative Python path")
    files = []
    for path in paths:
        before = _side(repository, before_commit, path, oid_width)
        after = _side(repository, after_commit, path, oid_width)
        if before["status"] == after["status"] == "absent":
            raise ValueError("inventory_tree_invalid: changed path absent at both commits")
        change = "two_sided"
        if before["status"] == "absent":
            change = "added"
        elif after["status"] == "absent":
            change = "deleted"
        files.append({"path": path, "change": change, "before": before, "after": after})
    return {
        "schema_version": 1,
        "before_commit": before_commit,
        "after_commit": after_commit,
        "scope": SCOPE,
        "tests_executed": False,
        "rename_detection": False,
        "review_submitted": False,
        "files": files,
    }


def _member(report: dict[str, Any], path: str) -> dict[str, Any]:
    item = next((row for row in report["files"] if row["path"] == path), None)
    if item is None:
        raise ValueError("inventory_diff_path: select an exact changed Python path")
    if any(item[side]["reason"] == "unsupported_mode" for side in ("before", "after")):
        raise ValueError("inventory_diff_mode: expected ordinary files or absence")
    return item


def local_diff(repository: Path, report: dict[str, Any], path: str) -> str:
    """Show one inventory member locally, outside the durable review protocol."""
    _member(report, path)
    patch = bounded_patch(repository, report["before_commit"], report["after_commit"], path)
    return render_local_patch(patch)


def bounded_patch(
    repository: Path, before_commit: str, after_commit: str, path: str, *, retained: bool = False,
) -> bytes:
    """Read one validated path at two validated commits."""
    return _diff(repository, before_commit, after_commit, path, stable=retained, context=False)


def inspect_patch(repository: Path, report: dict[str, Any], path: str) -> bytes:
    """Read a complete contextual diff for private inspection only."""
    item = _member(report, path)
    before, after = report["before_commit"], report["after_commit"]
    width = validate_review_commits(repository, before, after, max_stdout=128)
    for side, commit in (("before", before), ("after", after)):
        entry = _side(repository, commit, path, width)
        if entry["reason"] == "unsupported_mode":
            raise ValueError("inventory_diff_mode: expected ordinary files or absence")
        if entry != item[side]:
            raise ValueError("inventory_diff_mismatch: committed file differs from inventory")
    return _diff(repository, before, after, path, stable=True, context=True)


def _diff(
    repository: Path, before_commit: str, after_commit: str, path: str,
    *, stable: bool, context: bool,
) -> bytes:
    stable_options = (
        "--ignore-submodules=none", "--inter-hunk-context=0", "--diff-algorithm=myers",
        "--no-indent-heuristic", "--full-index", "--src-prefix=a/", "--dst-prefix=b/",
    ) if stable else ()
    patch = git(
        repository, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
        "--no-relative", "--no-color", "--unified=3" if context else "--unified=0",
        *stable_options,
        before_commit, after_commit, "--", ":(top,literal)" + path,
        literal_paths=False, max_stdout=MAX_INSPECTION_BYTES if context else MAX_PATCH_BYTES,
    )
    # Git v2.53.0 xdiff/xutils.c:391-398 starts two-way hunks with "@@ -".
    # diff.c:1701,1885,2414 handles that header. Color is disabled above.
    if b"\n@@ " not in patch or (stable and b"\0" in patch):
        raise ValueError("inventory_diff_unavailable: no text hunks")
    if stable:
        try:
            patch.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("inventory_diff_invalid_utf8: patch is not UTF-8") from error
    return patch


def render_local_patch(patch: bytes) -> str:
    lines = patch.decode("utf-8").split("\n")
    return "Local Git diff (untrusted, zero context)\n" + "".join(
        ascii(line) + "\n" for line in lines if line
    )


def render_inventory_text(report: dict[str, Any]) -> str:
    def data(value: Any) -> str:
        return json.dumps(value, ensure_ascii=True, sort_keys=True)

    lines = ["Changed Python path inventory"]
    lines.extend(f"{field}: {data(report[field])}" for field in (
        "before_commit", "after_commit", "scope", "tests_executed",
        "rename_detection", "review_submitted",
    ))
    for item in report["files"]:
        lines.append(f"{item['change']}: {data(item['path'])}")
        exclusions = []
        for side in ("before", "after"):
            evidence = item[side]
            if evidence["status"] == "absent":
                exclusions.append(f"{side}: absent")
            elif evidence["status"] == "skipped" or evidence["reason"] == "invalid_utf8":
                exclusions.append(f"{side}: {evidence['reason']}")
        coverage = ", ".join(exclusions)
        if coverage:
            lines.append(f"  two-sided batch input excluded: {coverage}")
            reasons = {item[side]["reason"] for side in ("before", "after")}
            if item["change"] == "added" and not reasons - {None, "syntax_error", "parser_error"}:
                lines.append("  submit --allow-added: local after-only review")
            if "unsupported_mode" not in reasons and item["change"] != "two_sided":
                lines.append(
                    "  --format text inventory --local-diff <path>: inspect locally "
                    "if a UTF-8 text patch fits 4 KiB"
                )
            elif "source_bytes_exceeded" in reasons and "unsupported_mode" not in reasons:
                lines.append(
                    "  submit --allow-local-patch: partial review if a UTF-8 text patch fits 4 KiB"
                )
        else:
            lines.append("  two-sided batch input: no source-side exclusion found")
        lines.extend(f"  {side}: {data(item[side])}" for side in ("before", "after"))
    return "\n".join(lines) + "\n"
