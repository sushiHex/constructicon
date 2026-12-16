"""Derive one parentless, one-file review commit from a reviewed file's change."""

from __future__ import annotations

import hashlib
import re
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from constructicon.core.address import GitSha
from constructicon.core.envelope import GitRef
from constructicon.core.identity import Digest, digest
from examples.change_review import _committed_blob_size, git, validate_review_commits
from examples.change_review_patch import BlobOid

DERIVATION = "review-document/v1"
DOCUMENT_NAME = "review.txt"
DOCUMENT_MAX_BYTES = 64 * 1024  # equals claude_read_worker.READ_BYTES (asserted in tests)
_HEADER_SLACK = 4096  # diff headers (two <=200-byte paths, index, modes) stay below this
_IDENTITY = b"constructicon-review <review@constructicon.invalid> 0 +0000"
_MESSAGE = b"constructicon review document v1\n"
Mode = Literal["100644", "100755"]
_HUNK = re.compile(rb"@@ -[0-9]+(?:,[0-9]+)? \+[0-9]+(?:,[0-9]+)? @@(?= |$)")


class ReviewSubject(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    derivation: Literal[DERIVATION]
    before_ref: GitRef
    after_ref: GitRef
    before_blob: BlobOid
    after_blob: BlobOid
    before_mode: Mode
    after_mode: Mode
    document_bytes: Annotated[int, Field(gt=0, le=DOCUMENT_MAX_BYTES)]
    document_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    review_commit: GitSha
    review_tree: GitSha


def subject_digest(subject: ReviewSubject) -> Digest:
    """The value a later approval binds: every field, not only the commit id."""
    return digest("review-subject", 1, subject.model_dump(mode="json"))


def _object(kind: bytes, body: bytes) -> tuple[bytes, bytes]:
    raw = kind + b" " + str(len(body)).encode("ascii") + b"\0" + body
    return hashlib.sha1(raw).digest(), raw


def _objects(document: bytes) -> tuple[bytes, bytes, bytes]:
    blob, _ = _object(b"blob", document)
    tree_body = b"100644 " + DOCUMENT_NAME.encode("ascii") + b"\0" + blob
    tree, _ = _object(b"tree", tree_body)
    commit_body = (b"tree " + tree.hex().encode("ascii") + b"\nauthor " + _IDENTITY
                   + b"\ncommitter " + _IDENTITY + b"\n\n" + _MESSAGE)
    return document, tree_body, commit_body


def expected_review_objects(document: bytes) -> tuple[str, str]:
    """(tree id, commit id) in SHA-1 object format, computed without any git binary."""
    _, tree_body, commit_body = _objects(document)
    return _object(b"tree", tree_body)[0].hex(), _object(b"commit", commit_body)[0].hex()


def _entry(repository: Path, commit: str, path: str) -> tuple[Mode, str]:
    """Return (mode, blob id) of one regular committed file, or refuse by name."""
    try:
        if _committed_blob_size(repository, commit, path) is None:
            raise ValueError("absent side")
    except ValueError as error:
        if str(error).startswith("review_path_invalid"):
            raise
        raise ValueError(f"review_subject_invalid: {error}; both sides must be regular "
                         "committed files") from None
    entry = git(repository, "ls-tree", "--full-tree", "-z", commit, "--", path, max_stdout=512)
    mode, _, oid = entry.split(b"\t", 1)[0].decode("ascii").split(" ")
    return mode, oid  # type: ignore[return-value]  # mode checked by _committed_blob_size


def _text(label: str, data: bytes) -> None:
    if b"\0" in data:
        raise ValueError(f"review_document_encoding: {label} contains NUL")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"review_document_encoding: {label} is not UTF-8") from None
    if b"\r" in data:
        raise ValueError(f"review_document_line_ending: {label} contains CR")


def _bounded(repository: Path, *arguments: str, limit: int) -> bytes:
    try:
        return git(repository, *arguments, literal_paths=False, max_stdout=limit)
    except ValueError as error:
        if str(error).startswith("review_git_output_exceeded"):
            raise ValueError("review_document_too_large: a source read exceeds "
                             f"{DOCUMENT_MAX_BYTES} bytes") from None
        raise


def _hunk_headers(patch: bytes) -> bytes:
    """Cut hunk headers to their ranges: function context follows repo-local attributes/config."""
    lines = patch.split(b"\n")
    for index, line in enumerate(lines):
        if line.startswith(b"@@"):
            match = _HUNK.match(line)
            if match is None:
                raise ValueError("review_document_encoding: malformed hunk header")
            lines[index] = match.group(0)
    return b"\n".join(lines)


def _derive(
    repository: Path, before_commit: str, after_commit: str, path: str,
) -> tuple[ReviewSubject, bytes]:
    validate_review_commits(repository, before_commit, after_commit)
    before_mode, before_blob = _entry(repository, before_commit, path)
    after_mode, after_blob = _entry(repository, after_commit, path)
    if before_blob == after_blob:
        raise ValueError("review_subject_invalid: identical blobs have no change to review")
    after = _bounded(repository, "cat-file", "blob", after_blob, limit=DOCUMENT_MAX_BYTES)
    # Same stable option set as bounded_patch(..., retained=True); its 4 KiB cap is too small.
    raw = _bounded(
        repository, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-relative",
        "--no-color", "--unified=0", "--ignore-submodules=none", "--inter-hunk-context=0",
        "--diff-algorithm=myers", "--no-indent-heuristic", "--full-index", "--src-prefix=a/",
        "--dst-prefix=b/", before_commit, after_commit, "--", ":(top,literal)" + path,
        limit=DOCUMENT_MAX_BYTES + _HEADER_SLACK,
    )
    _text("after", after)
    start = raw.find(b"\n@@ ")
    if start < 0:  # Git reports a binary (NUL or non-text) side without hunks.
        raise ValueError("review_document_encoding: patch has no text hunks")
    patch = _hunk_headers(raw[start + 1:])  # drops paths, blob ids, and mode lines
    _text("patch", patch)
    document = (b"constructicon review document v1\npatch-bytes %d\nafter-bytes %d\n"
                % (len(patch), len(after)) + patch + after)
    if len(document) > DOCUMENT_MAX_BYTES:
        raise ValueError(f"review_document_too_large: {len(document)} bytes exceeds "
                         f"{DOCUMENT_MAX_BYTES}")
    tree, commit = expected_review_objects(document)
    locator = str(repository.resolve())
    return ReviewSubject(
        derivation=DERIVATION,
        before_ref=GitRef(repository=locator, commit=GitSha(before_commit), paths=(path,)),
        after_ref=GitRef(repository=locator, commit=GitSha(after_commit), paths=(path,)),
        before_blob=GitSha(before_blob), after_blob=GitSha(after_blob),
        before_mode=before_mode, after_mode=after_mode,
        document_bytes=len(document), document_sha256=hashlib.sha256(document).hexdigest(),
        review_commit=GitSha(commit), review_tree=GitSha(tree),
    ), document


def review_document(repository: Path, before_commit: str, after_commit: str, path: str) -> bytes:
    return _derive(repository, before_commit, after_commit, path)[1]


def derive_review_commit(
    repository: Path, before_commit: str, after_commit: str, path: str, scratch: Path,
) -> ReviewSubject:
    """Write the three objects into scratch with git and require git's ids to match."""
    subject, document = _derive(repository, before_commit, after_commit, path)
    if not scratch.exists():
        scratch.mkdir(parents=True)
        git(scratch, "init", "--quiet", "--bare", "--object-format=sha1")
    if validate_review_commits(scratch) != 40:
        raise ValueError("review_scratch_invalid: scratch must use SHA-1 objects")
    ids = []
    with tempfile.TemporaryDirectory() as staging:
        for kind, body in zip(("blob", "tree", "commit"), _objects(document), strict=True):
            source = Path(staging) / kind
            source.write_bytes(body)
            ids.append(git(scratch, "hash-object", "-w", "--no-filters", "-t", kind,
                           str(source), max_stdout=41).decode("ascii").strip())
    if (ids[1], ids[2]) != (subject.review_tree, subject.review_commit):
        raise ValueError("review_subject_mismatch: git object ids differ from the derivation")
    return subject


def verify_review_commit(subject: ReviewSubject, scratch: Path) -> bytes:
    """Recompute from the immutable inputs, check the scratch commit, return the document."""
    before, after = subject.before_ref, subject.after_ref
    try:
        if before.repository != after.repository or before.paths != after.paths:
            raise ValueError("refs name different sources")
        observed, document = _derive(Path(before.repository), before.commit, after.commit,
                                     before.paths[0])
        if observed != subject:
            raise ValueError("recomputed subject differs")
        commit_body = _objects(document)[2]
        commit = subject.review_commit
        if (git(scratch, "cat-file", "-t", commit, max_stdout=16) != b"commit\n"
                or git(scratch, "cat-file", "commit", commit,
                       max_stdout=len(commit_body)) != commit_body):
            raise ValueError("commit object differs")
        listing = git(scratch, "ls-tree", "-z", commit, max_stdout=512)
        blob = hashlib.sha1(b"blob %d\0" % len(document) + document).hexdigest()
        if listing != f"100644 blob {blob}\t{DOCUMENT_NAME}\0".encode("ascii"):
            raise ValueError("tree differs")
        if git(scratch, "cat-file", "blob", f"{commit}:{DOCUMENT_NAME}",
               max_stdout=DOCUMENT_MAX_BYTES) != document:
            raise ValueError("blob differs")
    except ValueError as error:
        raise ValueError(f"review_subject_mismatch: {error}") from None
    return document
