"""Derive one parentless, one-file review commit from a reviewed file's two committed blobs."""

from __future__ import annotations

import hashlib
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
COMPACT_DERIVATION = "review-document/v2"
Framing = Literal["v1", "v2"]
DOCUMENT_NAME = "review.txt"
DOCUMENT_MAX_BYTES = 64 * 1024  # equals claude_read_worker.READ_BYTES (asserted in tests)
_IDENTITY = b"constructicon-review <review@constructicon.invalid> 0 +0000"
# Keep the commit envelope stable. The document carries its framing version.
_MESSAGE = b"constructicon review document v1\n"
Mode = Literal["100644", "100755"]


class ReviewSubject(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    derivation: Literal[DERIVATION, COMPACT_DERIVATION]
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
    """The value a later approval binds: every field of the revalidated subject."""
    canonical = ReviewSubject.model_validate(subject.model_dump(mode="json"))
    return digest("review-subject", 1, canonical.model_dump(mode="json"))


def _object(kind: bytes, body: bytes) -> bytes:
    return hashlib.sha1(kind + b" %d\0" % len(body) + body).digest()


def _objects(document: bytes) -> tuple[bytes, bytes, bytes]:
    tree_body = b"100644 " + DOCUMENT_NAME.encode("ascii") + b"\0" + _object(b"blob", document)
    commit_body = (b"tree " + _object(b"tree", tree_body).hex().encode("ascii") + b"\nauthor "
                   + _IDENTITY + b"\ncommitter " + _IDENTITY + b"\n\n" + _MESSAGE)
    return document, tree_body, commit_body


def _expected_ids(document: bytes) -> tuple[str, str, str]:
    """(blob, tree, commit) ids in SHA-1 object format, computed without any git binary."""
    return tuple(  # type: ignore[return-value]
        _object(kind, body).hex()
        for kind, body in zip((b"blob", b"tree", b"commit"), _objects(document), strict=True))


def expected_review_objects(document: bytes) -> tuple[str, str]:
    """(tree id, commit id) in SHA-1 object format, computed without any git binary."""
    return _expected_ids(document)[1:]  # type: ignore[return-value]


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
    # Git 67ad42147a7acc2af6074753ebd03d904476118f: builtin/ls-tree.c:199-200 prints
    # "%06o %s %s\t" (mode, type_name, oid); abbrev is 0 (:347), which gives the full
    # hex (object-name.c:862-863). With -z, :171-176 writes the name unquoted, then
    # NUL; --full-tree clears the prefix (:384-386), so relative_path returns the
    # path as is (path.c:955-956). Both accepted modes name a blob, so the widest
    # entry is "100644 blob " (12) + 64 hex (SHA-256) + TAB + path + NUL = 78 + path.
    bound = len("100644 blob ") + 64 + 1 + len(path.encode("utf-8")) + 1
    entry = git(repository, "ls-tree", "--full-tree", "-z", commit, "--", path, max_stdout=bound)
    mode, _, oid = entry.split(b"\t", 1)[0].decode("ascii").split(" ")
    return mode, oid  # type: ignore[return-value]  # mode checked by _committed_blob_size


def _blob(repository: Path, label: str, oid: str) -> bytes:
    """Read one committed blob by id, bounded, and require LF-only UTF-8 text."""
    # Git 67ad42147a7acc2af6074753ebd03d904476118f: builtin/cat-file.c:218-240
    # streams the raw blob bytes to stdout (stream_blob, :96-98), nothing added.
    try:
        data = git(repository, "cat-file", "blob", oid, max_stdout=DOCUMENT_MAX_BYTES)
    except ValueError as error:
        if str(error).startswith("review_git_output_exceeded"):
            raise ValueError(f"review_document_too_large: {label} exceeds "
                             f"{DOCUMENT_MAX_BYTES} bytes") from None
        raise
    if b"\0" in data:
        raise ValueError(f"review_document_encoding: {label} contains NUL")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"review_document_encoding: {label} is not UTF-8") from None
    if b"\r" in data:
        raise ValueError(f"review_document_line_ending: {label} contains CR")
    return data


def _derive(
    repository: Path, before_commit: str, after_commit: str, path: str, *, framing: Framing,
) -> tuple[ReviewSubject, bytes]:
    if framing not in ("v1", "v2"):
        raise ValueError("review_document_framing: unsupported version")
    validate_review_commits(repository, before_commit, after_commit)
    before_mode, before_blob = _entry(repository, before_commit, path)
    after_mode, after_blob = _entry(repository, after_commit, path)
    if before_blob == after_blob:
        raise ValueError("review_subject_invalid: identical blobs have no change to review")
    before = _blob(repository, "before", before_blob)
    after = _blob(repository, "after", after_blob)
    if framing == "v2":
        # The separator is outside the counts. Source can contain the same bytes.
        document = (b"review document/2\nbefore-bytes %d\nafter-bytes %d\n"
                    % (len(before), len(after)) + before + b"\n--- AFTER ---\n" + after)
    else:
        document = (b"constructicon review document v1\nbefore-bytes %d\nafter-bytes %d\n"
                    % (len(before), len(after)) + before + after)
    if len(document) > DOCUMENT_MAX_BYTES:
        raise ValueError(f"review_document_too_large: {len(document)} bytes exceeds "
                         f"{DOCUMENT_MAX_BYTES}")
    tree, commit = expected_review_objects(document)
    locator = str(repository.resolve())
    return ReviewSubject(
        derivation=COMPACT_DERIVATION if framing == "v2" else DERIVATION,
        before_ref=GitRef(repository=locator, commit=GitSha(before_commit), paths=(path,)),
        after_ref=GitRef(repository=locator, commit=GitSha(after_commit), paths=(path,)),
        before_blob=GitSha(before_blob), after_blob=GitSha(after_blob),
        before_mode=before_mode, after_mode=after_mode,
        document_bytes=len(document), document_sha256=hashlib.sha256(document).hexdigest(),
        review_commit=GitSha(commit), review_tree=GitSha(tree),
    ), document


def review_document(
    repository: Path, before_commit: str, after_commit: str, path: str, *,
    framing: Framing = "v1",
) -> bytes:
    return _derive(repository, before_commit, after_commit, path, framing=framing)[1]


def _scratch(repository: Path, scratch: Path) -> None:
    """Accept only an absent path or a bare SHA-1 repository outside the source."""
    source, target = repository.resolve(), scratch.resolve()
    if target == source or source in target.parents:
        raise ValueError("review_scratch_invalid: scratch must lie outside the source repository")
    if not scratch.exists():
        scratch.mkdir(parents=True)
        git(scratch, "init", "--quiet", "--bare", "--object-format=sha1")
    try:
        # Git 67ad42147a7acc2af6074753ebd03d904476118f: builtin/rev-parse.c:1067-1069
        # prints "true" or "false" followed by LF for --is-bare-repository.
        bare = git(scratch, "rev-parse", "--is-bare-repository", max_stdout=16) == b"true\n"
        width = validate_review_commits(scratch, max_stdout=16)
    except ValueError:
        bare, width = False, 0
    if not bare or width != 40:
        raise ValueError("review_scratch_invalid: scratch must be a bare SHA-1 repository")


def derive_review_commit(
    repository: Path, before_commit: str, after_commit: str, path: str, scratch: Path, *,
    framing: Framing = "v1",
) -> ReviewSubject:
    """Write the three objects into scratch with git and require git's ids to match."""
    subject, document = _derive(repository, before_commit, after_commit, path, framing=framing)
    _scratch(repository, scratch)
    write_review_objects(scratch, document)
    return subject


def write_review_objects(scratch: Path, document: bytes) -> None:
    """Materialize the expected objects in a prepared bare SHA-1 repository."""
    ids = []
    # Git 67ad42147a7acc2af6074753ebd03d904476118f: builtin/hash-object.c:34 prints
    # the full hex object id followed by LF.
    with tempfile.TemporaryDirectory() as staging:
        for kind, body in zip(("blob", "tree", "commit"), _objects(document), strict=True):
            source = Path(staging) / kind
            source.write_bytes(body)
            ids.append(git(scratch, "hash-object", "-w", "--no-filters", "-t", kind,
                           str(source), max_stdout=41).decode("ascii").strip())
    if tuple(ids) != _expected_ids(document):
        raise ValueError("review_subject_mismatch: git object ids differ from the derivation")


def verify_review_commit(subject: ReviewSubject, scratch: Path) -> bytes:
    """Recompute from the immutable inputs, check the scratch commit, return the document."""
    before, after = subject.before_ref, subject.after_ref
    try:
        if (len(before.paths) != 1 or before.paths != after.paths
                or before.repository != after.repository):
            raise ValueError("refs must name one shared path in one repository")
        if subject.derivation == DERIVATION:
            framing: Framing = "v1"
        elif subject.derivation == COMPACT_DERIVATION:
            framing = "v2"
        else:
            raise ValueError("unsupported derivation")
        observed, document = _derive(Path(before.repository), before.commit, after.commit,
                                     before.paths[0], framing=framing)
        if observed != subject:
            raise ValueError("recomputed subject differs")
        verify_review_objects(scratch, document)
    except ValueError as error:
        raise ValueError(f"review_subject_mismatch: {error}") from None
    return document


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
    # builtin/cat-file.c:218-240 streams the raw blob bytes (stream_blob, :96-98).
    if git(scratch, "cat-file", "blob", f"{commit}:{DOCUMENT_NAME}",
           max_stdout=DOCUMENT_MAX_BYTES) != document:
        raise ValueError("blob differs")
