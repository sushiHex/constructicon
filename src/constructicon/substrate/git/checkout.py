"""A real checkout of one commit, for checks that run as CI runs them for a pull request.

Git writes the files there as it does everywhere, and the history and the tags are there.
Nothing in it leads back to the authority: the fetch copies every object, and leaves no
remote and no path. A check may write in it, also in its Git data, so nobody asks that
data anything afterwards. When the checks have ended, every file of the commit must be as
it was, and a new file may stay only when a ``.gitignore`` of the commit names it, or when
uv, which started the check, makes it in every clone. The cache of Python counts for nothing,
because Python writes it in every clone. What a check changed and then put back is not seen.
The read-only copy of ``GitAuthority`` is for gates that may not give this away.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from constructicon.core.address import GitSha
from constructicon.core.errors import ContractViolation
from constructicon.substrate.git.authority import _PINNED_ENV, GitAuthority, ReadSnapshot

TAGS = "%(objectname) %(refname)"  # The format of one line in a list of tags.
# What uv makes in every clone, and the folders of a build by setuptools or pdm.
_BY_UV = re.compile(r"(.*/)?(uv\.lock$|(\.venv|\.uv[-_]cache|"
                    r"\.pdm-build|[^/]+\.egg-info|build/(lib|temp)(\.[^/]*)?)/)")
_BY_PYTHON = re.compile(r"(.*/)?__pycache__/")  # Also a committed one is old in every clone.
# What the usual tools leave and nobody commits. The others put their own .gitignore there.
_LEFT = "__pycache__/\n*.pyc\n*.egg-info/\n.coverage\n.hypothesis/\nuv.lock\n"


def short_name(ref: str) -> str:
    """A branch as people type it: main, or origin/main for one of a remote."""
    return re.sub("^refs/(heads|remotes)/", "", ref)


@dataclass(frozen=True)
class Checkout(ReadSnapshot):
    """The folder with one commit, and what its files were before any check."""

    authority: GitAuthority = field(repr=False, compare=False)
    files: dict[str, tuple[str, str | None]] = field(repr=False, compare=False)
    any_case: str = field(repr=False, compare=False)  # As Git found this file system.

    def changed(self, by_uv: bool = False) -> set[str]:
        """The files that differ now, and the new ones that the commit does not ignore."""
        place = Path(self.path)
        now = _names(place)
        new = now.keys() - self.files.keys()
        if by_uv:
            new = {name for name in new if not _BY_UV.match(name)}
        return {name for name in {
            name for name, was in self.files.items()
            if name not in now or (now[name], _content(place / name)) != was
        } | (new - self._ignored(new)) if not _BY_PYTHON.match(name)}

    def tree(self) -> GitSha:
        """The tree of a commit of all files as they are now, for the authority. The Git data of
        the checkout is not asked. The authority's has attributes for exports, which would keep
        the line ends that Git writes in a checkout. So this uses new Git data."""
        place, now = Path(self.path), _names(Path(self.path))
        with tempfile.TemporaryDirectory(dir=place.parent) as own:
            git = functools.partial(
                _git, self.authority, place, GIT_DIR=os.path.abspath(own),
                GIT_WORK_TREE=os.path.abspath(place),
                GIT_OBJECT_DIRECTORY=os.path.abspath(Path(self.authority.repository_id, "objects")))
            git("init", "-q", "--template=",
                f"--object-format={self.authority.environment.object_format}")
            git("config", "core.longpaths", "true")
            Path(own, "left").write_text(_LEFT)
            git("config", "core.excludesFile", os.path.abspath(Path(own, "left")))
            git("read-tree", self.commit)
            # Git would convert the line ends of these too, where the commit has others than its
            # attributes ask for.
            git("update-index", "--assume-unchanged", "-z", "--stdin", given=b"".join(
                os.fsencode(name) + b"\0" for name, (kind, content) in self.files.items()
                if now.get(name) == kind and _content(place / name) == content))
            git("add", "-A")
            return GitSha(git("write-tree").decode().strip())

    def _ignored(self, names: set[str]) -> set[str]:
        """Those that a ``.gitignore`` of the commit names. No setting of the computer counts,
        and Git is asked in a folder that has no other files. Else one that a check wrote could
        speak for or against a new file."""
        with tempfile.TemporaryDirectory(dir=Path(self.path).parent) as rules:
            for name, (kind, _) in self.files.items():
                if name.rpartition("/")[2] == ".gitignore" and kind != "120000":
                    (Path(rules, name).parent).mkdir(parents=True, exist_ok=True)
                    with contextlib.suppress(OSError):  # Then it is a change by itself.
                        shutil.copyfile(Path(self.path, name), Path(rules, name))
            for name in names:  # Only a folder can fit a pattern that ends in a slash.
                with contextlib.suppress(OSError):  # One that is gone or closed is none.
                    if stat.S_ISDIR(Path(self.path, name).lstat().st_mode):
                        Path(rules, name).mkdir(parents=True, exist_ok=True)
            said = _git(
                self.authority, Path(self.authority.repository_id),
                "-c", "core.excludesFile=", "-c", f"core.ignoreCase={self.any_case}",
                "--work-tree", os.path.abspath(rules),
                "check-ignore", "--no-index", "-v", "-z", "--stdin", codes=(0, 1),
                given=b"".join(b"./" + os.fsencode(name) + b"\0" for name in names)).split(b"\0")
        # Each match has its source, line, pattern and name.
        return {os.fsdecode(name).removeprefix("./")
                for source, pattern, name in zip(said[::4], said[2::4], said[3::4], strict=False)
                if os.fsdecode(source) in self.files and not pattern.startswith(b"!")}


def check_out(authority: GitAuthority, commit: GitSha, target: str, base: GitSha,
              tags: str) -> Checkout:
    """Check out ``commit``, detached, with the ref ``target`` at ``base`` and exactly these tags.

    So ``git diff main...HEAD`` shows what a merge brings to main. The tags come as
    ``git for-each-ref --format=TAGS`` lists them. ``discard_snapshot`` of the authority
    removes the checkout.
    """
    slot, claim = authority._claim_slot()
    place = slot / commit[:16]
    empty = ReadSnapshot(
        repository=authority.repository_id, commit=commit, _path=str(place), claim=claim)
    try:
        place.mkdir(parents=True)
        _git(authority, place, "init", "-q", "--template=",  # One could have attributes too.
             f"--object-format={authority.environment.object_format}")
        for folder in ("hooks", "info"):  # A clone has them, and a command may write there.
            (place / ".git" / folder).mkdir()
        (place / ".git/info/exclude").touch()
        _git(authority, place, "config", "core.longpaths", "true")  # Windows stops at 260.
        wanted = [commit, *(line.partition(" ")[0] for line in tags.split("\n") if line)]
        _git(authority, place, "fetch", "-q", "--no-tags", "--no-write-fetch-head", "--stdin",
             os.path.abspath(authority.repository_id), given="\n".join(wanted).encode())
        # As a clone keeps them. One file for each tag is slow, and Windows and macOS cannot
        # have two whose names differ only in case.
        (place / ".git/packed-refs").write_bytes(tags.encode())
        if _git(authority, place, "for-each-ref", f"--format={TAGS}") != tags.encode():
            raise ContractViolation("Git does not find the tags in the checkout as they were given")
        _git(authority, place, "update-ref", target, base)
        _git(authority, place, "checkout", "-q", "--detach", commit)
        # Git's own word for what is in the files. But a file system can lose one of two names.
        kinds, listed = _names(place), {}
        for line in _git(authority, place, "ls-tree", "-r", "-z", "--full-tree", commit).split(
                b"\0")[:-1]:
            about, _, name = line.partition(b"\t")
            listed[os.fsdecode(name)] = about.split()[0].decode()
        if "160000" in listed.values():
            raise ContractViolation("submodules are not supported")
        if kinds != listed and (os.name != "nt" or kinds.keys() != listed.keys()):
            wrong = sorted({name for name, _ in kinds.items() ^ listed.items()})[:5]
            raise ContractViolation(f"this file system cannot hold the commit: {wrong}")
        files = {name: (kind, _content(place / name)) for name, kind in kinds.items()}
        if hidden := sorted(name for name, (_, content) in files.items() if content is None)[:5]:
            raise ContractViolation(f"these files of the checkout cannot be read: {hidden}")
        any_case = _git(authority, place, "config", "--get", "core.ignoreCase", codes=(0, 1))
        return Checkout(
            repository=empty.repository, commit=commit, _path=empty.path, claim=claim,
            authority=authority, any_case=any_case.decode().strip() or "false",
            files=files)
    except BaseException:
        authority.discard_snapshot(empty)
        raise


def _names(place: Path) -> dict[str, str]:
    """Each file by its name and type, as Git has them, without the Git data. A folder that
    cannot be read is there too, because nobody knows what is in it."""
    found: dict[str, str] = {}

    def unreadable(error: OSError) -> None:
        found[Path(error.filename).relative_to(place).as_posix()] = "unreadable"

    for folder, folders, files in os.walk(place, onerror=unreadable):
        if Path(folder) == place:  # A check may delete it, or put a file there.
            folders[:], files = ([name for name in names if name != ".git"]
                                 for names in (folders, files))
        for file in (Path(folder, name) for name in (*folders, *files)):
            try:
                mode = file.lstat().st_mode
            except OSError:
                kind = "unreadable"
            else:
                kind = ("120000" if stat.S_ISLNK(mode) else "" if not stat.S_ISREG(mode) else
                        "100755" if os.name != "nt" and mode & stat.S_IXUSR else "100644")
            if kind:  # Git sees no empty folder, and no socket.
                found[file.relative_to(place).as_posix()] = kind
    return found


def _content(file: Path) -> str | None:
    try:
        return os.readlink(file) if file.is_symlink() else hashlib.sha256(
            file.read_bytes()).hexdigest()
    except OSError:
        return None


def _git(authority: GitAuthority, folder: Path, *argv: str, given: bytes = b"",
         codes: tuple[int, ...] = (0,), **more: str) -> bytes:
    """What Git printed. No setting or attribute of the user or the computer counts. A large
    history may take its time."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(
        [authority.git_executable, "-c", "core.attributesFile=", *argv], cwd=folder, input=given,
        env={**env, **_PINNED_ENV, "GIT_ATTR_NOSYSTEM": "1",
             "GIT_DEFAULT_REF_FORMAT": "files", **more},  # The only one that has packed-refs.
        capture_output=True, check=False, timeout=3600)
    if done.returncode not in codes:
        said = done.stderr.decode("utf-8", "replace").strip()[-500:]
        raise ContractViolation(f"git {argv[0]} for the checkout failed: {said}")
    return done.stdout
