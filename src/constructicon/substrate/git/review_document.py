"""Rebuild the deterministic Git authority for one approved review document."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.git.review_process import git

DOCUMENT_NAME = "review.txt"
DOCUMENT_MAX_BYTES = 64 * 1024  # equals claude_read_worker.READ_BYTES (asserted in tests)
_IDENTITY = b"constructicon-review <review@constructicon.invalid> 0 +0000"
# Keep the commit envelope stable. The document carries its framing version.
_MESSAGE = b"constructicon review document v1\n"


def _object(kind: bytes, body: bytes) -> bytes:
    return hashlib.sha1(kind + b" %d\0" % len(body) + body).digest()


def _objects(document: bytes) -> tuple[bytes, bytes, bytes]:
    tree_body = b"100644 " + DOCUMENT_NAME.encode("ascii") + b"\0" + _object(b"blob", document)
    commit_body = (b"tree " + _object(b"tree", tree_body).hex().encode("ascii") + b"\nauthor "
                   + _IDENTITY + b"\ncommitter " + _IDENTITY + b"\n\n" + _MESSAGE)
    return document, tree_body, commit_body


def _expected_ids(document: bytes) -> tuple[str, str, str]:
    """(blob, tree, commit) ids in SHA-1 object format, computed without any git binary."""
    blob, tree, commit = _objects(document)
    return (_object(b"blob", blob).hex(), _object(b"tree", tree).hex(),
            _object(b"commit", commit).hex())


def expected_review_objects(document: bytes) -> tuple[str, str]:
    """(tree id, commit id) in SHA-1 object format, computed without any git binary."""
    _, tree, commit = _expected_ids(document)
    return tree, commit


def write_review_objects(scratch: Path, document: bytes) -> None:
    """Materialize the expected objects in a prepared bare SHA-1 repository."""
    if len(document) > DOCUMENT_MAX_BYTES:
        raise ValueError("review_document_too_large: Git object exceeds the document bound")
    ids = []
    # Git 67ad42147a7acc2af6074753ebd03d904476118f: builtin/hash-object.c:34 prints
    # the full hex object id followed by LF.
    for kind, body in zip(("blob", "tree", "commit"), _objects(document), strict=True):
        ids.append(git(scratch, "hash-object", "-w", "--no-filters", "-t", kind, "--stdin",
                       max_stdout=41, input_data=body, fsync=True))
    expected = [(oid + "\n").encode("ascii") for oid in _expected_ids(document)]
    if ids != expected:
        raise ValueError("review_subject_mismatch: git object ids differ from the derivation")


def read_review_document(scratch: Path, commit: str) -> bytes:
    """Read only the review file at an exact commit in the authority."""
    if re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise ValueError("review_commit_invalid: supply a full lowercase SHA-1 commit")
    # Git 67ad42147a7acc2af6074753ebd03d904476118f: builtin/cat-file.c:218-240
    # streams the raw blob bytes (stream_blob, :96-98).
    return git(scratch, "cat-file", "blob", f"{commit}:{DOCUMENT_NAME}",
               max_stdout=DOCUMENT_MAX_BYTES)


def verify_review_objects(scratch: Path, document: bytes) -> None:
    """Verify the expected objects in a prepared bare SHA-1 repository."""
    commit_body = _objects(document)[2]
    blob, _, commit = _expected_ids(document)
    # Git 67ad42147a7acc2af6074753ebd03d904476118f: builtin/cat-file.c:137 prints
    # the type name (object.c:30, "commit") followed by LF for -t; with a type
    # argument :249-250 reads the object and :266 writes its raw body unchanged.
    if (git(scratch, "cat-file", "-t", commit, max_stdout=16) != b"commit\n"
            or git(scratch, "cat-file", "commit", commit,
                   max_stdout=len(commit_body)) != commit_body):
        raise ValueError("commit object differs")
    # builtin/ls-tree.c:199-200 prints "%06o %s %s\t" (mode, type name from
    # object.c:32, full hex oid because abbrev is 0: :347, object-name.c:862-863);
    # with -z, :171-176 writes the name unquoted, then NUL.
    listing = git(scratch, "ls-tree", "-z", commit, max_stdout=512)
    if listing != f"100644 blob {blob}\t{DOCUMENT_NAME}\0".encode("ascii"):
        raise ValueError("tree differs")
    if read_review_document(scratch, commit) != document:
        raise ValueError("blob differs")


def prepare_document(
    document: bytes, parent: Path, *, size: int, sha256: str, commit: str,
    window_id: str | None = None,
) -> SourceReviewCustody:
    """Rebuild and register a fresh authority from the approved bytes and pins."""
    if type(document) is not bytes or type(size) is not int or not 0 < size <= DOCUMENT_MAX_BYTES:
        raise ValueError("review_subject_mismatch: document size outside the approved bound")
    if len(document) != size or hashlib.sha256(document).hexdigest() != sha256:
        raise ValueError("review_subject_mismatch: document length or SHA-256 differs")
    if expected_review_objects(document)[1] != commit:
        raise ValueError("review_subject_mismatch: review commit differs")
    window = SourceReviewCustody.create(parent, window_id=window_id)
    window.authority.mkdir(mode=0o700)
    git(window.authority, "init", "--quiet", "--bare", "--template=", "--object-format=sha1",
        max_stdout=0)
    write_review_objects(window.authority, document)
    verify_review_objects(window.authority, document)
    git(window.authority, "update-ref", "refs/heads/review", commit, "0" * 40,
        max_stdout=0, fsync=True)
    window.bind_authority()
    return window
