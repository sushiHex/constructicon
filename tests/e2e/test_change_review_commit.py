from __future__ import annotations

import os
import shutil
import stat
import zlib
from pathlib import Path

import pytest
from examples import change_review_commit as rc
from examples.change_review import git

from constructicon.substrate.executors.claude_read_worker import READ_BYTES

BEFORE = b"def total(values):\n    return sum(values)\n"
AFTER = b"def total(values):\n    return sum(values, start=0)\n"


def _repo(root: Path, *trees: dict[str, tuple[str, bytes]]) -> tuple[Path, list[str]]:
    """One commit per tree; entries are path -> (mode, bytes), symlinks included."""
    root.mkdir(parents=True)
    git(root, "init", "--quiet", "--object-format=sha1")
    git(root, "config", "user.name", "Review fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    commits = []
    for number, tree in enumerate(trees):
        git(root, "read-tree", "--empty")
        for index, (path, (mode, body)) in enumerate(tree.items()):
            staged = root / f".stage-{number}-{index}"
            staged.write_bytes(body)
            blob = git(root, "hash-object", "-w", "--no-filters", str(staged)).decode().strip()
            staged.unlink()
            git(root, "update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}")
        git(root, "commit", "-q", "--allow-empty", "-m", f"c{number}")
        commits.append(git(root, "rev-parse", "HEAD").decode().strip())
    return root, commits


def _pair(root: Path, before: bytes, after: bytes, path: str = "calc.py",
          modes: tuple[str, str] = ("100644", "100644")) -> tuple[Path, str, str, str]:
    repository, (old, new) = _repo(root, {path: (modes[0], before)}, {path: (modes[1], after)})
    return repository, old, new, path


def _objects(scratch: Path) -> list[Path]:
    return [p for p in (scratch / "objects").rglob("*") if p.is_file() and len(p.parent.name) == 2]


def _plant(scratch: Path, oid: str, kind: bytes, body: bytes) -> None:
    """Replace the loose object stored under oid with another object's bytes."""
    target = scratch / "objects" / oid[:2] / oid[2:]
    os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
    target.write_bytes(zlib.compress(kind + b" %d\0" % len(body) + body))


def test_derivation_is_deterministic_and_carries_no_identifiers(tmp_path):
    repository, old, new, path = _pair(tmp_path / "src", BEFORE, AFTER)
    first = rc.derive_review_commit(repository, old, new, path, tmp_path / "s1")
    second = rc.derive_review_commit(repository, old, new, path, tmp_path / "s2")
    again = rc.derive_review_commit(repository, old, new, path, tmp_path / "s1")
    assert first == second == again
    document = rc.review_document(repository, old, new, path)
    assert (first.review_tree, first.review_commit) == rc.expected_review_objects(document)
    assert document == (b"constructicon review document v1\nbefore-bytes %d\nafter-bytes %d\n"
                        % (len(BEFORE), len(AFTER)) + BEFORE + AFTER)
    for secret in (path, first.before_blob, first.after_blob, old, new):
        assert secret.encode() not in document
    assert rc.verify_review_commit(first, tmp_path / "s1") == document
    raw = git(tmp_path / "s1", "cat-file", "commit", first.review_commit)
    assert b"parent" not in raw and raw.endswith(b"\n\nconstructicon review document v1\n")


def test_compact_framing_preserves_raw_blobs_and_verifies_by_version(tmp_path):
    separator = b"\n--- AFTER ---\n"
    before = "# café 😀".encode() + separator + b"return x + 10"
    after = b"0" + separator + "# λ".encode()
    args = _pair(tmp_path / "src", before, after)
    scratch = tmp_path / "scratch"
    v1 = rc.derive_review_commit(*args, scratch)
    v2 = rc.derive_review_commit(*args, scratch, framing="v2")
    document = rc.review_document(*args, framing="v2")
    header = b"review document/2\nbefore-bytes %d\nafter-bytes %d\n" % (len(before), len(after))
    assert document == header + before + separator + after
    assert v1.document_bytes == v2.document_bytes == len(document)
    assert v1.review_commit != v2.review_commit
    assert v1.document_sha256 != v2.document_sha256
    assert rc.subject_digest(v1) != rc.subject_digest(v2)
    assert v2.derivation == "review-document/v2"
    assert (v2.review_tree, v2.review_commit) == rc.expected_review_objects(document)
    assert rc.verify_review_commit(v1, scratch) == rc.review_document(*args, framing="v1")
    assert rc.verify_review_commit(v2, scratch) == document
    for version in ("review-document/v1", "review-document/v3"):
        with pytest.raises(ValueError, match=r"^review_subject_mismatch:"):
            rc.verify_review_commit(v2.model_copy(update={"derivation": version}), scratch)


def _sized(root: Path, total: int) -> tuple[Path, str, str, str]:
    """A change whose document is exactly total bytes (padding only on the after side)."""
    start = total - 100  # keep the header's digit counts equal to the final document's
    probe = rc.review_document(*_pair(root / "probe", b"x\n", b"y\n" + b"p" * start))
    return _pair(root / "sized", b"x\n", b"y\n" + b"p" * (start + total - len(probe)))


@pytest.mark.parametrize("framing", ["v1", "v2"])
def test_document_bound_is_inclusive_and_refusal_writes_nothing(tmp_path, framing):
    repository, old, new, path = _sized(tmp_path / "ok", rc.DOCUMENT_MAX_BYTES)
    ok_scratch = tmp_path / "s-ok"
    subject = rc.derive_review_commit(repository, old, new, path, ok_scratch, framing=framing)
    assert subject.document_bytes == rc.DOCUMENT_MAX_BYTES
    assert len(rc.verify_review_commit(subject, ok_scratch)) == rc.DOCUMENT_MAX_BYTES
    repository, old, new, path = _sized(tmp_path / "big", rc.DOCUMENT_MAX_BYTES + 1)
    scratch = tmp_path / "s-big"
    rc.derive_review_commit(*_pair(tmp_path / "seed", BEFORE, AFTER), scratch)
    present = set(_objects(scratch))
    with pytest.raises(ValueError, match=r"^review_document_too_large: 65537 bytes exceeds 65536$"):
        rc.derive_review_commit(repository, old, new, path, scratch, framing=framing)
    assert set(_objects(scratch)) == present




def test_both_blob_reads_are_bounded(tmp_path, monkeypatch):
    limits = []

    def recording_git(repository, *arguments, **options):
        if arguments[:2] == ("cat-file", "blob"):
            limits.append(options.get("max_stdout"))
        return git(repository, *arguments, **options)

    monkeypatch.setattr(rc, "git", recording_git)
    rc.review_document(*_pair(tmp_path / "ok", BEFORE, AFTER))
    assert len(limits) == 2
    assert all(limit is not None and limit <= rc.DOCUMENT_MAX_BYTES for limit in limits)
    big = b"p" * (rc.DOCUMENT_MAX_BYTES + 1) + b"\n"
    for label, before, after in (("big-before", big, b"y\n"), ("big-after", b"x\n", big)):
        with pytest.raises(ValueError, match=r"^review_document_too_large:"):
            rc.review_document(*_pair(tmp_path / label, before, after))


def _count(repository: Path) -> int:
    return len([p for p in (repository / ".git" / "objects").rglob("*") if p.is_file()])


def test_scratch_must_be_a_bare_repository_outside_the_source(tmp_path):
    args = _pair(tmp_path / "src", BEFORE, AFTER)
    repository = args[0]
    other, _ = _repo(tmp_path / "worktree", {"a.txt": ("100644", b"a\n")})
    present = _count(repository), _count(other)
    for scratch in (repository, repository / "scratch", repository / ".git", other):
        with pytest.raises(ValueError, match=r"^review_scratch_invalid:"):
            rc.derive_review_commit(*args, scratch)
    assert (_count(repository), _count(other)) == present
    assert not (repository / "scratch").exists()


@pytest.mark.parametrize(("before", "after", "modes", "name"), [
    (BEFORE, b"caf\xe9\n", None, "review_document_encoding"),
    (BEFORE, b"a\0b\n", None, "review_document_encoding"),
    (BEFORE, b"a\r\nb\n", None, "review_document_line_ending"),
    (b"keep\nold\r\n", b"keep\nnew\n", None, "review_document_line_ending"),
    (BEFORE, AFTER, ("120000", "100644"), "review_subject_invalid"),
    (BEFORE, AFTER, ("100644", "160000"), "review_subject_invalid"),
    (BEFORE, BEFORE, ("100644", "100755"), "review_subject_invalid"),
])
def test_named_refusals(tmp_path, before, after, modes, name):
    modes = modes or ("100644", "100644")
    if "160000" in modes:  # a gitlink names a commit, not a blob
        after = git(*_pair(tmp_path / "other", BEFORE, AFTER)[:1], "rev-parse", "HEAD").strip()
        repository, (old, new) = _repo(tmp_path / "src", {"calc.py": ("100644", before)}, {})
        git(repository, "update-index", "--add", "--cacheinfo",
            f"160000,{after.decode()},calc.py")
        git(repository, "commit", "-qm", "gitlink")
        new = git(repository, "rev-parse", "HEAD").decode().strip()
        args = (repository, old, new, "calc.py")
    else:
        args = _pair(tmp_path / "src", before, after, modes=modes)
    with pytest.raises(ValueError, match=rf"^{name}:"):
        rc.derive_review_commit(*args, tmp_path / "scratch")
    assert not (tmp_path / "scratch").exists()


def test_absent_before_side_refuses(tmp_path):
    repository, (old, new) = _repo(tmp_path / "src", {"other.py": ("100644", BEFORE)},
                                   {"calc.py": ("100644", AFTER)})
    with pytest.raises(ValueError, match=r"^review_subject_invalid:"):
        rc.review_document(repository, old, new, "calc.py")


def test_identical_documents_share_a_commit_but_not_a_subject(tmp_path):
    a = rc.derive_review_commit(*_pair(tmp_path / "a", BEFORE, AFTER), tmp_path / "s")
    b = rc.derive_review_commit(*_pair(tmp_path / "b", BEFORE, AFTER, path="lib/x.py",
                                       modes=("100755", "100755")), tmp_path / "s")
    assert a.review_commit == b.review_commit and a.document_sha256 == b.document_sha256
    assert rc.subject_digest(a) != rc.subject_digest(b)
    for subject, other in ((a, b), (b, a)):
        swapped = subject.model_copy(update={
            "before_ref": other.before_ref, "after_ref": other.after_ref,
            "before_blob": other.before_blob, "after_blob": other.after_blob})
        with pytest.raises(ValueError, match=r"^review_subject_mismatch:"):
            rc.verify_review_commit(swapped, tmp_path / "s")
    edits = {"before_blob": a.after_blob, "after_blob": a.before_blob, "before_mode": "100755",
             "after_mode": "100755", "document_sha256": "0" * 64, "document_bytes": 1,
             "review_commit": a.review_tree, "review_tree": a.review_commit,
             "after_ref": a.before_ref}
    for field, value in edits.items():
        edited = a.model_copy(update={field: value})
        assert rc.subject_digest(edited) != rc.subject_digest(a), field
        with pytest.raises(ValueError, match=r"^review_subject_mismatch:"):
            rc.verify_review_commit(edited, tmp_path / "s")
    floated = a.model_copy(update={"document_bytes": float(a.document_bytes)})
    assert floated == a and rc.subject_digest(floated) == rc.subject_digest(a)
    pathless = a.model_copy(update={"before_ref": a.before_ref.model_copy(update={"paths": ()}),
                                    "after_ref": a.after_ref.model_copy(update={"paths": ()})})
    with pytest.raises(ValueError, match=r"^review_subject_mismatch:"):
        rc.verify_review_commit(pathless, tmp_path / "s")


def test_sibling_objects_in_scratch_refuse(tmp_path):
    args = _pair(tmp_path / "src", BEFORE, AFTER)
    document = rc.review_document(*args)
    probe = rc.derive_review_commit(*args, tmp_path / "probe")
    tree_raw = git(tmp_path / "probe", "cat-file", "tree", probe.review_tree)
    commit_raw = git(tmp_path / "probe", "cat-file", "commit", probe.review_commit)
    entry = tree_raw.split(b"\0", 1)[1]
    siblings = {
        "second-file": ("tree", b"tree", tree_raw + b"100644 zz.txt\0" + entry),
        "mode-100755": ("tree", b"tree", tree_raw.replace(b"100644 ", b"100755 ", 1)),
        "message": ("commit", b"commit", commit_raw.replace(b"v1\n", b"v2\n")),
        "date": ("commit", b"commit", commit_raw.replace(b" 0 +0000", b" 1 +0000", 1)),
        "parent": ("commit", b"commit", commit_raw.replace(
            b"\nauthor", b"\nparent " + probe.review_commit.encode() + b"\nauthor", 1)),
    }
    for label, (which, kind, body) in siblings.items():
        scratch = tmp_path / label
        shutil.copytree(tmp_path / "probe", scratch)
        _plant(scratch, probe.review_tree if which == "tree" else probe.review_commit,
               kind, body)
        with pytest.raises(ValueError, match=r"^review_subject_mismatch:"):
            rc.verify_review_commit(probe, scratch)
    assert rc.verify_review_commit(probe, tmp_path / "probe") == document
    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "--quiet", "--bare", "--object-format=sha1")
    with pytest.raises(ValueError, match=r"^review_subject_mismatch:"):
        rc.verify_review_commit(probe, empty)




def test_long_multibyte_path_derives_and_verifies(tmp_path):
    # Built with update-index --cacheinfo (see _repo): the path never touches the filesystem.
    path = "/".join(["あ" * 48] * 4) + ".py"
    assert len(path) <= 200 < 512 < len(path.encode("utf-8"))
    args = _pair(tmp_path / "src", BEFORE, AFTER, path=path)
    subject = rc.derive_review_commit(*args, tmp_path / "s")
    assert subject.before_ref.paths == subject.after_ref.paths == (path,)
    assert rc.verify_review_commit(subject, tmp_path / "s") == rc.review_document(*args)


def test_document_bound_equals_the_read_worker_bound():
    assert rc.DOCUMENT_MAX_BYTES == READ_BYTES
