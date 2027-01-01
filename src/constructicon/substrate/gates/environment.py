"""The Python environment of one gate run: the caller's, with the merge as its project.

The working directory does not decide what Python imports. An editable install
links an environment to a developer's folder, so a check of the merge would test
that folder instead. Nothing here watches for that. The checks get a fresh virtual
environment that finds the caller's installed packages but follows none of its
links. In place of a link to a working copy of the merge's repository stands the
same folder of the merge. A child process, ``python -I`` and a type checker then
find the merge as well, because the environment names no other folder.

What the merge cannot replace is refused with a reason: project code that an
install copied or built, a link whose folder the merge does not have, and a
package that the merge's lock file does not name. A distribution's metadata, such
as its entry points, stays the caller's.

A landing needs this only when the merge cannot have a new environment (``renewed.py``).
"""

from __future__ import annotations

import ast
import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping
from configparser import ConfigParser
from configparser import Error as ConfigError
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

RULE = 5  # Part of the check-set hash. Raise it when a check would find something else.
LOCKS = ("uv.lock", "poetry.lock", "pdm.lock")
_CALLERS = ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "PYTHONPYCACHEPREFIX", "CONDA_PREFIX",
            "UV_PROJECT_ENVIRONMENT")  # A script of the merge can start uv, which would change it.
# The caller's variables that uv may see: how it reaches packages and Pythons. Any other can choose
# the project, the environment, the packages or the variables of the command.
_FOR_UV = re.compile(
    r"UV_(PYTHON(_\w+)?|(NO_)?MANAGED_PYTHON|CONFIG_FILE|EXCLUDE_NEWER\w*|FIND_LINKS|INSECURE_HOST|"
    r"OFFLINE|LINK_MODE|CONCURRENT_\w+|\w*(INDEX|MIRROR|ENDPOINT|HTTP|TLS|CERTS|TOKEN|KEYRING|"
    r"CREDENTIALS|CACHE|TIMEOUT)\w*)")

# Runs in the caller's Python, which can be older than this one.
_DESCRIBE = """
import sys
sys.path[:] = filter(None, sys.path)  # The working directory is the merge.
import json, os, site, sysconfig
from importlib.metadata import distributions
sites = [p for p in site.getsitepackages() if os.path.isdir(p)]
scripts = [sysconfig.get_path("scripts")]
if site.ENABLE_USER_SITE and os.path.isdir(site.getusersitepackages()):
    sites.append(site.getusersitepackages())
    scripts.append(sysconfig.get_path("scripts", os.name + "_user"))
if os.name != "nt":
    scripts.append(os.path.dirname(sys.executable))
found = [{
    "site": place,
    "name": dist.metadata["Name"] or "",
    "version": dist.metadata["Version"] or "",
    "files": [str(file) for file in dist.files or ()],
    "requires": dist.requires or [],
    "origin": json.loads(dist.read_text("direct_url.json") or "{}"),
    "scripts": [entry.name for entry in dist.entry_points
                if entry.group in ("console_scripts", "gui_scripts")],
} for place in sites for dist in distributions(path=[place])]
print(json.dumps({"sites": sites, "found": found, "packages": sysconfig.get_path("purelib"),
                  "scripts": scripts, "python": sys.executable,
                  "version": sys.version.split()[0]}))
"""
# A Windows launcher names its own Python, so the gate runs its entry point instead.
_LAUNCH = """
import sys
sys.path[:] = filter(None, sys.path)  # A script does not import from where it starts.
from importlib.metadata import distributions
name = sys.argv[0] = sys.argv.pop(1)
for dist in distributions():
    for entry in dist.entry_points:
        if entry.name == name and entry.group in ("console_scripts", "gui_scripts"):
            sys.exit(entry.load()())
sys.exit(f"no console script {name!r}")
"""
# Notes each file of the merge that a Python of this environment runs, and of the installed
# packages that it finds in another folder. Of each test it notes what pytest or unittest says.
# Other programs and a Python with -S leave no note.
_NOTE = """
import os, sys
if {read_only!r}:
    sys.dont_write_bytecode = True  # No check may write into the merge that it tests.
FOLDERS, NOTES, seen, places = {folders!r}, {notes!r}, set(), {{}}
def note(name, what="ran", open=open):  # A test can replace open.
    if not name or name[0] == "<" or (name, what) in seen:
        return
    seen.add((name, what))
    try:
        if name not in places:
            folder, base = os.path.split(name)
            path = os.path.normcase(os.path.join(os.path.realpath(folder), base))
            # A link, and the file behind it.
            places[name] = path.startswith(FOLDERS) and (
                path, os.path.normcase(os.path.realpath(path)))
        if places[name]:
            with open(os.path.join(NOTES, str(os.getpid())), "a", encoding="utf-8") as out:
                out.write("".join(place + "\\0" + what + "\\0" for place in places[name]))
    except Exception:
        pass
def heard(event, args):
    if event == "exec":
        note(getattr(args[0], "co_filename", ""))
    elif event == "import":  # A module without Python code has only this.
        note(args[1])
        if args[0] in asked and not any(isinstance(finder, Then) for finder in sys.meta_path):
            sys.meta_path.insert(0, Then())

def file_of(node):
    return str(getattr(node, "path", None) or getattr(node, "fspath", ""))
def code_of(test):  # Another file can have the code of a test, as that of a class it is based on.
    while hasattr(test, "__wrapped__"):
        test = test.__wrapped__
    return (getattr(getattr(test, "__code__", None), "co_filename", ""),
            getattr(test, "__qualname__", ""))
def tell(word, test):
    for file, name in test[1] if word and test else ():
        note(file, word + " " + name + "[" + test[0])
class Tests:  # What one run of pytest says. A test can start another one.
    def __init__(self):
        self.items, self.tests = {{}}, {{}}
    def pytest_collectstart(self, collector):
        if file_of(collector).endswith(".py"):
            note(file_of(collector), "searched")
    def pytest_itemcollected(self, item):
        test, _, values = getattr(item, "nodeid", "").partition("::")[2].partition("[")
        self.items[id(item)] = values, {{
            (file_of(item), test.replace("::", ".")), code_of(getattr(item, "function", None))}}
    def pytest_collection_finish(self, session):  # A plugin can have changed their names.
        self.tests = {{item.nodeid: self.items.get(id(item)) for item in session.items}}
    def pytest_deselected(self, items):
        for item in items:
            tell("left", self.items.get(id(item)))
    def pytest_runtest_logreport(self, report):
        test = self.tests.get(getattr(report, "nodeid", None))  # Else another process has it.
        if test:  # One that is expected to fail counts as skipped.
            tell("failed" if report.failed else "left" if report.skipped else
                 "passed" if report.when == "call" else "", test)
def with_pytest(module):
    make = module.PytestPluginManager.__init__
    def __init__(self, *args, **named):
        make(self, *args, **named)
        self.register(Tests(), "constructicon-notes")
    module.PytestPluginManager.__init__ = __init__
def with_unittest(module):
    def listen(method, word):
        say = getattr(module.TestResult, method)
        def heard(self, test, *args, **named):
            kind, name = type(test), getattr(test, "_testMethodName", "")
            if isinstance(name, str) and name:
                tell(word, ("", {{
                    (getattr(sys.modules.get(kind.__module__), "__file__", ""),
                     kind.__qualname__ + "." + name), code_of(getattr(kind, name, None))}}))
            return say(self, test, *args, **named)
        heard.__wrapped__, heard.__name__, heard.__doc__ = say, method, say.__doc__
        setattr(module.TestResult, method, heard)
    for method, word in dict(addSuccess="passed", addFailure="failed", addError="failed",
                             addExpectedFailure="left", addSkip="left").items():
        listen(method, word)
class Then:  # When Python has loaded one of these modules, change it.
    def find_spec(self, name, path=None, target=None):
        change = asked.pop(name, None)
        if not change:
            return None
        sys.meta_path.remove(self)
        spec = sys.modules["_frozen_importlib"]._find_spec(name, path, target)
        if hasattr(getattr(spec, "loader", None), "exec_module"):
            load = spec.loader.exec_module
            def exec_module(module):
                load(module)
                change(module)
            spec.loader.exec_module = exec_module
        return spec
asked = {{"_pytest.config": with_pytest, "unittest.result": with_unittest}}
if hasattr(sys, "addaudithook"):  # From Python 3.8 on.
    sys.addaudithook(heard)
"""
_WINDOWS = os.name == "nt"
_PYTHON = re.compile(r"(?i)(python|pypy)[\d.]*[tw]?")


class Unprovable(Exception):
    """A check could run code of the merge's project that is not the merge's."""


class OtherPackages(Unprovable):
    """The installed packages are not those of the merge. The author of a branch can fix it."""


@dataclass(frozen=True)
class GateEnvironment:
    """How to start a check so that its Python finds the merge."""

    python: Path
    pythons: frozenset[Path]  # the folders of the caller's Python
    scripts: tuple[Path, ...]  # the folders of its programs
    launched: frozenset[str]
    is_ours: Callable[[Path], bool]
    # A new one (``renewed.py``) has none of the caller's packages, and names those it left out.
    made_by: str = ""
    packages: tuple[str, ...] = ()
    needs: Mapping[str, str] = field(default_factory=dict)  # How to install each, by its name.
    left_out: tuple[str, ...] = ()
    # The extras, groups and requirements files that it lacks, and the caller can have installed.
    more: tuple[tuple[str, str], ...] = ()
    unfit: frozenset[str] = frozenset()  # What lending changed against what the merge declares.

    def loaded(self) -> set[tuple[str, str]]:
        """The files that a Python of this environment ran, of the merge or of a package."""
        return noted(_notes(self.python))

    def start(self, argv: tuple[str, ...],
              caller: Mapping[str, str]) -> tuple[list[str], dict[str, str]]:
        """The same command and variables, without a path into the caller's environment."""
        env = _own_variables(caller, self.is_ours)
        path = [p for p in caller.get("PATH", "").split(os.pathsep) if p and not any(
            _only_python(old) and _same(p, old) for old in self.scripts)]
        env["PATH"] = os.pathsep.join((str(self.python.parent), *path))
        env["VIRTUAL_ENV"] = str(self.python.parent.parent)

        rest = [self._moved(part) for part in argv[1:]]
        program, name = Path(argv[0]), _name(argv[0])
        if not self._in_merge(argv[0]):
            if _WINDOWS and name.lower() == "py":
                raise Unprovable("py chooses a Python by itself. Use: python")
            if _PYTHON.fullmatch(name):
                return [str(self.python), *rest], env
            if name in self.launched and _WINDOWS and program.suffix.lower() in ("", ".exe"):
                return [str(self.python), "-c", _LAUNCH, name, *rest], env
            if name in self.launched and (made := self.python.parent / name).exists():
                return [str(made), *rest], env
        # Windows would look a bare name up on this process's PATH, not on the check's.
        first = self._moved(argv[0])
        first = shutil.which(first, path=env["PATH"]) or first
        if (script := _interpreter(Path(first))) is not None:
            return [str(self.python), *script[1:], first, *rest], env
        return [first, *rest], env

    def _in_merge(self, part: str) -> bool:
        return self.python.parents[2] in Path(part).parents

    def _moved(self, part: str) -> str:
        """The same program of this environment. The caller's own may not stay in a command."""
        folder, name = os.path.dirname(part), _name(part)
        if not folder or self._in_merge(part):
            return part
        if _PYTHON.fullmatch(name) and Path(part).is_file():
            if any(_same(folder, old) for old in (*self.pythons, *self.scripts)):
                return str(self.python)
            raise Unprovable(f"the command names a second Python, {part[:200]!r}")
        if any(_same(folder, old) for old in self.scripts):
            for file in (Path(part).name, Path(part).name + ".exe"):
                if (made := self.python.parent / file).exists():
                    return str(made)
        if (name in self.launched and any(_same(folder, old) for old in self.scripts)) or any(
                _is_environment(old.parent) and os.path.normcase(old) in os.path.normcase(part)
                for old in self.scripts):
            raise Unprovable(f"the command names the caller's environment in {part[:200]!r}. "
                             "Name the program alone, or use: python -m <module>")
        _refuse_working_copy(part, self.is_ours)
        return part


def noted(notes: Path) -> set[tuple[str, str]]:
    """The files that a Python ran, each with what is said of it."""
    return {pair for file in (notes.iterdir() if notes.is_dir() else ())
            for words in [file.read_text("utf-8").split("\0")]
            for pair in zip(words[::2], words[1::2], strict=False)}


def of_merge(ran: Iterable[tuple[str, str]], merge: Path) -> frozenset[tuple[str, str]]:
    """What is said of the files of the merge, as Git names them."""
    root = os.path.join(os.path.normcase(os.path.realpath(merge)), "")
    return frozenset((Path(os.path.relpath(file, root)).as_posix(), what)
                     for file, what in ran if file.startswith(root))


def python_of(argv: tuple[str, ...]) -> Path | None:
    """The caller's Python that this command would use; None when there is none."""
    first = shutil.which(argv[0]) or argv[0]
    for part in (first, *argv[1:]):
        if os.path.dirname(part):
            program = Path(os.path.abspath(part))
            if _is_environment(program.parent.parent):
                return program.parent / ("python.exe" if _WINDOWS else "python")
            if _PYTHON.fullmatch(_name(part)) and program.is_file():
                return program
    script = _interpreter(Path(first))
    found = shutil.which(script[0]) if script else None
    found = found or shutil.which("python") or shutil.which("python3")
    return Path(found) if found else None


def _own_variables(caller: Mapping[str, str], is_ours: Callable[[Path], bool]) -> dict[str, str]:
    """The caller's variables without those that name a Python or its packages."""
    try:  # The words that pytest adds to its command, split as pytest does it.
        words = shlex.split(caller.get("PYTEST_ADDOPTS", ""))
    except ValueError:  # Then pytest does not start either.
        words = []
    for word in words:
        _refuse_working_copy(word, is_ours, "PYTEST_ADDOPTS")
    env = {k: v for k, v in caller.items() if k not in _CALLERS}
    # A relative entry names a folder of the merge, because checks start there.
    if own := [p for p in caller.get("PYTHONPATH", "").split(os.pathsep)
               if p and not Path(p).is_absolute()]:
        env["PYTHONPATH"] = os.pathsep.join(own)
    return env


def by_uv(argv: tuple[str, ...]) -> bool:
    """Whether this starts with ``uv run``. A relative path names a file of the merge instead."""
    return argv[1:2] == ("run",) and Path(argv[0]).stem.lower() == "uv" and (
        not os.path.dirname(argv[0]) or os.path.isabs(argv[0]))


def for_uv(argv: tuple[str, ...], caller: Mapping[str, str], merge: Path, *,
           shares_history: Callable[[Path], bool]) -> dict[str, str]:
    """The variables for ``uv run``, which finds the merge's project where it starts and makes
    an environment there. None names an environment of the caller, or another project."""
    is_ours = _working_copies(merge, shares_history)
    for part in argv[1:]:
        _refuse_working_copy(part, is_ours)
    env = {k: v for k, v in _own_variables(caller, is_ours).items() if k != "VIRTUAL_ENV" and (
        not k.startswith("UV_") or _FOR_UV.fullmatch(k))}
    # From an environment on PATH uv would start a program that the merge does not install.
    active = {Path(caller[name]) for name in ("VIRTUAL_ENV", "CONDA_PREFIX") if caller.get(name)}
    for name in ("PATH", "UV_PYTHON"):
        kept = [p for p in env.pop(name, "").split(os.pathsep) if p and not any(
            folder in active or os.path.exists(folder / mark)
            for folder in (Path(p), *Path(p).parents) for mark in ("pyvenv.cfg", "conda-meta"))]
        if kept:
            env[name] = os.pathsep.join(kept)
    return env


def _working_copies(merge: Path, shares_history: Callable[[Path], bool]) -> Callable[[Path], bool]:
    """Whether a folder is in a working copy of the merge's repository. The merge may not be."""
    known = functools.cache(shares_history)

    def is_ours(place: Path) -> bool:
        top = _repository(place)
        return top is not None and known(top)

    if is_ours(merge.parent):
        raise Unprovable(f"the workspace folder {merge.parent} is inside a working copy, where "
                         "a tool can find configuration that is not the merge's")
    return is_ours


def _refuse_working_copy(part: str, is_ours: Callable[[Path], bool],
                         source: str = "the command") -> None:
    for at in range(part.count("=") + 1):  # As in --rootdir=<folder>, which can have one too.
        place = Path(part.split("=", at)[-1])
        if place.is_absolute() and is_ours(place):
            raise Unprovable(f"{source} names a working copy in {part[:200]!r}. Write the path "
                             "from the top of the repository, and the merge's own is used")


def build(python: Path, merge: Path, folder: Path, *,
          shares_history: Callable[[Path], bool], read_only: bool = True) -> GateEnvironment:
    """Make the environment in ``folder``. The callback knows the merge's repository."""
    is_ours = _working_copies(merge, shares_history)
    # Where a check starts can decide which Python a version manager gives it.
    described = _describe(python, merge)
    sites = [Path(site) for site in described["sites"]]
    found, declared = described["found"], _projects(merge)
    mine = [dist for dist in found if _is_mine(dist, declared, merge, is_ours)]
    ours, others = _links(found, mine, sites, merge, is_ours)
    # Outside an environment, the packages of the whole computer are there as well.
    if _is_environment(Path(described["python"]).parent.parent) and (
            other := _unlocked([dist for dist in found if dist not in mine], merge)):
        raise OtherPackages(
            f"installed here, but not in the lock file of the merge: {', '.join(other[:9])}"
            f"{' and more' if other[9:] else ''}\nThe check could pass because of them.")

    # ponytail: one virtual environment per interpreter and gate run, about a second.
    _run([described["python"], "-m", "venv", "--without-pip", str(folder)], _clean(),
         folder.parent)
    made = folder / ("Scripts/python.exe" if _WINDOWS else "bin/python")
    _take_notes(made, _describe(made, folder.parent)["packages"], merge, *ours, *sites, *others,
                read_only=read_only)
    environment = GateEnvironment(
        made, frozenset({python.parent, Path(described["python"]).parent}),
        tuple(dict.fromkeys(map(Path, described["scripts"]))),
        frozenset(name for dist in described["found"] for name in dist["scripts"]), is_ours)
    _copy_programs(environment)
    return environment


def _clean() -> dict[str, str]:
    return {k: v for k, v in os.environ.items()
            if not k.startswith("PYTHON") or k in ("PYTHONUSERBASE", "PYTHONNOUSERSITE")}


def _describe(python: Path, folder: Path) -> dict[str, Any]:
    """What is installed for a Python that starts in this folder."""
    described: dict[str, Any] = json.loads(_run([str(python), "-c", _DESCRIBE], _clean(), folder))
    return described


def note_in(module: Path, notes: Path, *folders: Path, read_only: bool) -> None:
    """Write a module. A Python that imports it notes what it runs of these folders."""
    notes.mkdir()
    module.write_text(_NOTE.format(
        read_only=read_only,
        folders=tuple(os.path.join(os.path.normcase(os.path.realpath(folder)), "")
                      for folder in folders), notes=str(notes)), "utf-8")


def _take_notes(made: Path, packages: str, merge: Path, *folders: Path, read_only: bool) -> None:
    """Let a new Python note what it runs of the merge, and find these folders."""
    note_in(Path(packages, "_constructicon_notes.py"), _notes(made), merge, *folders,
            read_only=read_only)
    # The first line also holds in a child whose variables were cleared.
    lines = ["import _constructicon_notes", *map(str, folders)]
    Path(packages, "merge.pth").write_text("\n".join(dict.fromkeys(lines)) + "\n", "utf-8")


def _links(found: list[dict[str, Any]], mine: list[dict[str, Any]], sites: list[Path],
           merge: Path, is_ours: Callable[[Path], bool]) -> tuple[list[Path], list[Path]]:
    """The merge's folders and the other folders that the environment must name."""
    owned = {Path(dist["site"], file) for dist in mine for file in dist["files"]}
    ours: list[Path] = []
    others: list[Path] = []
    linking: set[Path] = set()
    installed = {Path(os.path.realpath(site)) for site in sites}
    for file, folder in (link for site in sites for link in _linked_folders(site)):
        # A package can name a folder of its own. With uv that is inside the checkout too.
        if installed & {folder, *folder.parents} or (file not in owned and not is_ours(folder)):
            others.append(folder)
            continue
        linking.add(file)
        top = _repository(folder)
        if top is None:
            raise Unprovable(f"{file.name} links to {folder}, which is in no Git repository, so "
                             "nothing shows which folder of the merge replaces it")
        place = merge / os.path.relpath(folder, top)
        if not place.is_dir():
            raise Unprovable(f"{file.name} links to {folder}, but the merge does not have that "
                             "folder. Reinstall the project")
        # A symbolic link itself stays importable, even when the merge deletes its target.
        if file.is_symlink() and not (place / file.name).exists():
            raise Unprovable(f"{file} links to code that the merge does not have there. Reinstall "
                             "the project")
        ours.append(place)
    for dist in found:
        files = [Path(dist["site"], file) for file in dist["files"]]
        if linking.isdisjoint(files):
            # The top project of a workspace can be a name without any code.
            if dist in mine and not (files and all(
                    Path(file).parts[0].endswith("-info") for file in dist["files"])):
                raise Unprovable(f"{dist['name']} is not linked to a folder, so a check could test "
                                 "an installed copy. Use: python -m pip install -e <its folder>")
        elif built := next((file for file in files if linking.isdisjoint((
                file, file.parent.parent / f"{file.name.split('.')[0]}.py"  # pip compiles a hook.
                )) and file.suffix in (".py", ".pyc", ".pyi", ".pyd", ".so")
                and ".." not in file.parts), None):
            raise Unprovable(f"the install of {dist['name']} built {built.name}, which is not a "
                             "file of the merge")
    return ours, others


def _unlocked(found: list[dict[str, Any]], merge: Path) -> list[str]:
    """What is installed, although no lock file of the merge names it in that version.

    A package that the merge dropped or changed can make a check pass here, and then every
    new install of the merge fails. Without a lock file nothing shows it.
    """
    locked: dict[str, dict[tuple[tuple[str, ...], ...], str]] = {}
    for file in (merge / name for name in LOCKS if (merge / name).is_file()):
        try:
            packages = tomllib.loads(file.read_text("utf-8")).get("package", ())
        except ValueError as exc:
            raise Unprovable(f"the {file.name} of the merge cannot be read: {exc}") from exc
        for package in packages:
            locked.setdefault(_normal(package["name"]), {})[
                _release(package.get("version", ""))] = str(package)
    other = []
    for dist in found:
        versions = locked.get(_normal(dist["name"]), {})
        local = versions and "dir_info" in dist["origin"]  # A folder can have any version.
        commit = dist["origin"].get("vcs_info", {}).get("commit_id", "")
        entry = versions.get(_release(dist["version"]))
        if not local and (entry is None or commit not in entry):
            other.append(f"{dist['name']} {dist['version']}")
    installers = ("pip ", "setuptools ", "wheel ")  # A new environment can have these.
    return sorted(name for name in other if not name.startswith(installers)) if locked else []


def _release(version: str) -> tuple[tuple[str, ...], ...]:
    """What distinguishes a version (PEP 440). One tool writes 1.0-1, another 1.0.0.post1."""
    version = re.sub(r"(?<=\d)-(?=\d)", ".post", version.lower().removeprefix("v"))
    numbers = re.sub("[a-z+].*", "", version)
    same = {"alpha": "a", "beta": "b", "c": "rc", "pre": "rc", "preview": "rc", "r": "post",
            "rev": "post"}
    spelled = []
    for part in (numbers, version[len(numbers):]):
        words = [str(int(word)) if word.isdigit() else same.get(word, word)
                 for word in re.findall(r"\d+|[a-z]+|[!+]", part)]
        while words[-1:] == ["0"]:  # 1.0 is 1.0.0, and 1.0a is 1.0a0.
            words.pop()
        spelled.append(tuple(words))
    return tuple(spelled)


def _is_mine(dist: dict[str, Any], declared: dict[str, list[Path]], merge: Path,
             is_ours: Callable[[Path], bool]) -> bool:
    """Whether a distribution was made from a project of the merge."""
    folders = declared.get(_normal(dist["name"]), [])
    local = dist["origin"].get("dir_info")
    if local is not None and ((folders and local.get("editable")) or is_ours(
            Path(url2pathname(urlsplit(dist["origin"]["url"]).path)))):
        return True
    # A nested project file can be a test's fixture that borrows the name of an installed
    # package, so it counts only when the merge has code of that package beside it.
    code = [file for file in dist["files"] if file.endswith(".py")]
    return merge in folders or any(
        (folder / place / file).is_file()
        for folder in folders for place in ("", "src") for file in code)


def _linked_folders(site: Path) -> Iterator[tuple[Path, Path]]:
    """Each file by which a site folder names a module folder elsewhere, and that folder."""
    for entry in sorted(site.iterdir()):
        real = Path(os.path.realpath(entry))
        if entry.suffix == ".pth":
            for line in entry.read_text("utf-8-sig", errors="replace").splitlines():
                if line.strip() and not line.startswith(("#", "import ", "import\t")):
                    folder = Path(os.path.realpath(site / line.strip()))
                    if folder.is_dir():
                        yield entry, folder
        elif entry.name.startswith("__editable__") and entry.suffix == ".py":
            for name, place in _mapping(entry).items():
                folder, parts = Path(place), name.split(".")
                if list(folder.parts[-len(parts):]) != parts:
                    raise Unprovable(f"{entry.name} maps the package {name} to {folder}. The gate "
                                     "supports only a folder with the package's own name")
                yield entry, folder.parents[len(parts) - 1]
        elif real.parent != Path(os.path.realpath(site)) and _repository(real.parent):
            yield entry, real.parent  # a symbolic link or junction


def _mapping(finder: Path) -> dict[str, str]:
    """The packages that a setuptools import hook serves, read without running it."""
    for node in ast.parse(finder.read_text("utf-8")).body:
        if isinstance(node, ast.AnnAssign) and node.value is not None and (
                isinstance(node.target, ast.Name) and node.target.id == "MAPPING"):
            return dict(ast.literal_eval(node.value))
    return {}


def _projects(merge: Path) -> dict[str, list[Path]]:
    """The folders in which the merge declares each project name."""
    declared: dict[str, list[Path]] = {}
    for file in merge.rglob("*"):
        names: list[str] = []
        try:
            if file.name == "pyproject.toml":
                data = tomllib.loads(file.read_text("utf-8"))
                names = [data.get("project", {}).get("name", ""),
                         data.get("tool", {}).get("poetry", {}).get("name", "")]
            elif file.name == "setup.cfg":
                parser = ConfigParser(interpolation=None)
                parser.read_string(file.read_text("utf-8"))
                names = [parser.get("metadata", "name", fallback="")]
            elif file.name == "setup.py":
                names = re.findall(r"(?i)\bname\s*=\s*['\"]([\w.-]+)", file.read_text("utf-8"))
        except (OSError, ValueError, ConfigError, AttributeError):
            continue  # no build tool could install it
        for name in filter(None, names):
            declared.setdefault(_normal(str(name)), []).append(file.parent)
    return declared


def _copy_programs(environment: GateEnvironment) -> None:
    """Offer the caller's programs beside the new Python, but none that names the old one.

    From a system folder come only the console scripts, because it stays on PATH.
    """
    new = environment.python.parent
    for old in environment.scripts:
        whole = _only_python(old)
        for source in old.iterdir() if old.is_dir() else ():
            made, launched = new / source.name, source.stem in environment.launched
            if (made.exists() or not source.is_file() or not (whole or launched)
                    or (_WINDOWS and launched) or _PYTHON.fullmatch(_name(source.name))
                    or re.match("(de)?activate", source.name)):
                continue
            with source.open("rb") as stream:
                text = stream.read() if stream.read(2) == b"#!" else None
            if text is None:
                if _WINDOWS:
                    shutil.copy2(source, made)
                else:
                    made.symlink_to(source)
                continue
            first, _, rest = text.partition(b"\n")
            if script := _interpreter(source):  # Longer than the kernel allows, maybe.
                command = " ".join((f'"{environment.python}"', *script[1:], '"$0" "$@"'))
                first = os.fsencode(f"/bin/sh\n'''exec' {command}\n' '''")
            names = b"" if whole else b"python"
            made.write_bytes(b"#!" + first + b"\n" + rest.replace(
                os.fsencode(old / "x")[:-1] + names, os.fsencode(new / "x")[:-1] + names))
            shutil.copymode(source, made)


def _interpreter(script: Path) -> list[str] | None:
    """The Python that the first line of a script names, and its options."""
    if _WINDOWS or not script.is_file():
        return None
    with script.open("rb") as stream:
        line = stream.readline(4096) if stream.read(2) == b"#!" else b""
    words = os.fsdecode(line).split()
    return next((words[at:] for at, word in enumerate(words)
                 if _PYTHON.fullmatch(os.path.basename(word))), None)


def _run(argv: list[str], env: dict[str, str], cwd: Path) -> str:
    """The last line that a helper process printed."""
    done = subprocess.run(argv, env=env, cwd=cwd, capture_output=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, check=False, timeout=120)
    if done.returncode:
        raise Unprovable(f"{argv[0]} {argv[1]} could not describe or make an environment: "
                         f"{(done.stderr or done.stdout).strip()[-500:]}")
    return (done.stdout.strip().splitlines() or [""])[-1]


def _notes(python: Path) -> Path:
    return python.parents[1] / "notes"


def _repository(folder: Path) -> Path | None:
    return next((top for top in (folder, *folder.parents) if (top / ".git").exists()), None)


def _is_environment(prefix: Path) -> bool:
    return (prefix / "pyvenv.cfg").is_file()


def _only_python(scripts: Path) -> bool:
    """Whether a folder has nothing but the programs of one Python."""
    return _WINDOWS or _is_environment(scripts.parent)


def _name(program: str) -> str:
    return Path(program).stem if _WINDOWS else Path(program).name


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _same(one: Path | str, other: Path) -> bool:
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))
