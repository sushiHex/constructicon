"""The Python environment of a landing: the developer's, made again from what the merge declares.

As in a new clone, a package that the merge does not declare is not there, so a merge that forgot
one fails. uv makes the environment beside the checkout. The developer's own says how the project
is installed, and nothing else: which Python, which projects of the repository, and which extras,
groups and requirements files. One of these counts when uv would add nothing to install it there,
as the branch or its target declares it, and one of its packages has no other reason to be there.
Without such an environment it is as in a new clone that wants to run the tests.

This can be wrong, and then ``runner.py`` compares. When a merge fails, and the commit before it
does too, a run of that one with the developer's packages tells what it ``used`` of them. The merge
gets the fewest of these that the commit before needs. When a merge passes, but the developer can
have installed ``more`` than this, it has to pass with that too: a test can skip itself where a
package is not there. What was chosen, and what only the developer has, is in the answer of each
landing.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

from constructicon.substrate.gates.environment import (
    _PYTHON,
    _WINDOWS,
    LOCKS,
    GateEnvironment,
    Unprovable,
    _describe,
    _is_environment,
    _is_mine,
    _name,
    _normal,
    _projects,
    _repository,
    _take_notes,
    _working_copies,
    for_uv,
    note_in,
    of_merge,
)

# Every Python that the command starts runs this first, also one of another environment, whose
# install can link to the developer's folder. It puts the same folder of the merge there. Only
# "python -I", "python -E" and a child without this process's variables do not see it.
_START = '''
import os, sys
MERGE, ROOTS, HERE = {merge!r}, {roots!r}, os.path.dirname(os.path.abspath(__file__))
try:  # The compiled copy of this file. Only those of the merge are as in a clone.
    os.remove(__spec__.cached)
    os.rmdir(os.path.dirname(__spec__.cached))
except (OSError, TypeError):  # There is none, or another Python uses the folder.
    pass
def real(place):
    return os.path.normcase(os.path.realpath(place))
def copy_of(place):
    """The working copy that has this folder, unless an environment in it has the folder."""
    while not os.path.exists(os.path.join(place, ".git")):
        place, below = os.path.dirname(place), place
        if place == below or os.path.exists(os.path.join(below, "pyvenv.cfg")):
            return None
    return place
def ours(copy, known={{}}):
    if copy not in known:
        import subprocess
        known[copy] = any(subprocess.call(
            ["git", "-C", copy, "cat-file", "-e", root], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) != 1 for root in ROOTS)
    return known[copy]
def moved(place):
    copy = copy_of(os.path.realpath(place)) if os.path.isabs(place) else None
    if copy is None or real(copy) == real(MERGE) or not ours(copy):
        return place
    return os.path.normpath(os.path.join(MERGE, os.path.relpath(os.path.realpath(place), copy)))
if "_constructicon_notes" not in sys.modules:  # An environment of the gate has its own.
    # Not as a module, because coverage counts each file that is not of a package.
    with open(os.path.join(HERE, "_constructicon_start.py"), encoding="utf-8") as file:
        exec(compile(file.read(), "<constructicon>", "exec"), {{"__name__": "constructicon"}})
sys.path[:] = [moved(place) for place in sys.path if real(place) != real(HERE)]
for name, module in list(sys.modules.items()):
    if name.startswith("__editable__"):
        links = getattr(module, "MAPPING", {{}})
        links.update([(package, moved(place)) for package, place in links.items()])
# There can be another one, of the computer or of the environment.
this = sys.modules.pop("sitecustomize")
try:
    import sitecustomize
except ImportError:
    sys.modules["sitecustomize"] = this
'''
# Documentation requirements can also enable tests. Leave out examples and benchmarks.
_FILE = re.compile(r"(?i)(?!(.*/)?(examples?|samples?|benchmarks?)/)"
                   r"(.*/)?([^/]*requirements[^/]*|requirements/[^/]+)\.txt")
# Not an address, an option or a comment.
_NEED = re.compile(r"\s*([A-Za-z0-9][\w.-]*)\s*(\[[^]]*\])?(?![\w.+-]*:)")
_EXTRA = re.compile(r"\bextra\s*==\s*['\"]([\w.-]+)['\"]")
_TESTS = re.compile(r"(?i)(^|[^a-z])(tests?|testing|dev)([^a-z]|$)")
_OWN = ("-r", "pyproject.toml")
_USUAL = _OWN, ("-r", "requirements.txt")  # What a user of the project gets.
# As uv takes it: an extra, a group or a file, by its option and name. Then what it asks for.
Place = tuple[str, str]
Places = dict[Place, set[str]]
Needs = dict[str, str]  # How to install each package, by its name.


@dataclass(frozen=True)
class Which:
    """What a new environment gets besides what the merge declares and the developer installed."""

    more: tuple[Place, ...] = ()
    # Packages in the developer's version. Before each is what a new environment of the commit
    # before the merge has instead. When that of the merge has another one, the merge says which.
    yours: tuple[tuple[str, str, str], ...] = ()
    # What they change in the commit before against what that declares. When they change more in
    # the merge, it does not get them. None is for that commit itself: it gets them all.
    unfit: frozenset[str] | None = None


class NoInstall(Unprovable):
    """What the merge declares cannot be installed. The author of a branch can repair it."""


def maker(argv: tuple[str, ...], python: Path | None, merge: Path, *,
          declares: bool = False) -> str:
    """The uv that can make a new environment for this command, or nothing. A path to a program
    outside the merge names an environment. uv does not read other lock files, and has no
    packages of conda."""
    files = {file.name for file in merge.iterdir()}
    if (os.path.dirname(argv[0]) and merge not in Path(argv[0]).parents) or (
            "uv.lock" not in files and files & {*LOCKS}) or (
            python and any((place / "conda-meta").exists() for place in python.parents[:2])):
        return ""
    if not declares and not files & {"pyproject.toml", "requirements.txt", "setup.py"}:
        return ""  # Nothing says what a new clone needs.
    return shutil.which("uv") or os.environ.get("UV", "")  # Where uvx names its own.


def make(uv: str, argv: tuple[str, ...], python: Path | None, merge: Path, folder: Path, *,
         shares_history: Callable[[Path], bool], older: Sequence[Callable[[str], str]],
         which: Which) -> GateEnvironment:
    """Make the environment in ``folder``, with ``which.more`` if the merge has it. Each of
    ``older`` reads a file of the branch or of its target, because the developer installed one of
    those."""
    is_ours = _working_copies(merge, shares_history)
    env = for_uv(("uv",), os.environ, merge, shares_history=shares_history)
    theirs: dict[str, Any] = _describe(python, merge) if python else {
        "found": [], "scripts": [], "python": ""}
    found, declared = theirs["found"], _projects(merge)
    mine = [dist for dist in found if _is_mine(dist, declared, merge, is_ours)]
    projects = {place: editable for dist in mine
                for place, editable in [_place(dist, declared, merge)] if place}
    made = folder / ("Scripts/python.exe" if _WINDOWS else "bin/python")
    ran: list[str] = []

    def run(*words: str, **more: str) -> None:
        shown = [word.replace(f"{merge}{os.sep}", "").replace(str(merge), ".") for word in words
                 if word not in ("-q", "--python", theirs["python"], str(made))]
        ran.append(f"uv {' '.join(shown)}")
        _must([uv, *words], merge, {**env, **more})

    def install(*words: str) -> None:
        run("pip", "install", "-q", "--python", str(made), *words)

    files = sorted(name for file in merge.rglob("*.txt")
                   if _FILE.fullmatch(name := file.relative_to(merge).as_posix()))
    now, asked = _places(files, merge), Places()
    # Every way in which the developer can have installed a place: where, and what uv calls it.
    ways: dict[Place, list[tuple[Path, tuple[str, ...]]]] = {}
    has = {_normal(dist["name"]) for dist in found}
    possible = set[Place]()  # All that these ask for is there, in whatever version.

    def way(at: Path, place: Place, names: set[str], *words: str) -> None:
        asked.setdefault(place, set()).update(names)
        ways.setdefault(place, []).append((at, words))
        if names and _bare(names) <= has:
            possible.add(place)

    was = folder.with_name(f"{folder.name}-was")
    for at in (merge, *_earlier(["pyproject.toml", *files], merge, older, was)):
        declared_places = now if at == merge else _places(files, at)
        for place, names in declared_places.items():
            way(at, place, names, *(_OWN if place[0] == "--extra" else ()), *place)
    for place, needs in _extras(mine).items():  # Also those of a setup.py.
        was.mkdir(exist_ok=True)
        (was / f"{place[1]}.extra").write_text("\n".join(needs), "utf-8")
        way(was, place, _names(needs), "-r", f"{place[1]}.extra")

    own = {_normal(dist["name"]) for dist in mine}

    def complete(place: Place) -> bool:
        """Whether uv would change nothing but the projects, which are in another folder here."""
        # With a project in a requirements file, uv can need what builds it.
        return any(changes is not None and own >= changes
                   for offline in (["--offline"], *[[]] * (place in possible))
                   for at, words in ways[place]
                   for changes in [_changes([uv, "pip", "install", *offline, "--python",
                                             str(python), *words], at, env)])

    with ThreadPoolExecutor(4) as pool:
        full = {place for place, fits in zip(ways, pool.map(
            complete, ways), strict=True) if fits} if python else set()
    chosen_python = bool(python) and _is_environment(Path(theirs["python"]).parent.parent)
    new_clone = not projects and not (chosen_python and any(asked[place] for place in full))
    if new_clone and ((merge / "setup.py").is_file() or "build-system" in _toml(merge)):
        projects[merge] = True
    usual = [place for place in _USUAL if place in now and (place in full or not projects)]
    # What another package needs here. Only uv knows which conditions hold, as for Windows.
    shown = _run([uv, "pip", "show", "--offline", "--python", str(python), *sorted(has - own)],
                 merge, env).stdout if python and has - own else ""
    needed = {_normal(name) for line in re.findall(r"(?m)^Requires:(.*)$", shown)
              for name in re.findall(r"[\w.-]+", line)}
    other = {name for name in _names(
        line for dist in found if dist not in mine for line in dist["requires"]
        if not _EXTRA.search(line)) if _bare([name]) <= needed}.union(
            *(asked[place] for place in usual))
    # The branch adds such a place for a package that its target does not name anywhere. Then that
    # is why the developer has it, also when another package needs it.
    target = _places(files, was / "0") if (was / "0").is_dir() else now
    added = {place for place in now if place not in target and _bare(now[place]).isdisjoint(
        _bare(set().union(*target.values())))}
    extra = [] if new_clone else [
        place for place in ways if place in full and place not in _USUAL and (
            place in added or asked[place] - other)]
    for gone in _no_longer_needed(mine, declared, merge, (*extra, *which.more)):
        del projects[gone]
    typed, programs = _programs(argv, found)

    def chosen(offered: Places) -> list[Place]:
        """What to install for the tests, with one place that has each program."""
        places = [place for place in extra if place in offered]
        wants = [*programs, *["pytest"] * new_clone]
        for program in dict.fromkeys((*wants, _normal(typed))):  # The developer may not have it.
            if not any(_has(offered.get(place, ()), program) for place in (*usual, *places)):
                places += _having(program, offered, named=new_clone and program in wants)
        return [*dict.fromkeys((*places, *(
            place for place in which.more if place in offered)))]

    if not chosen_python:  # As "python -m venv" does it, unless the project needs a newer one.
        env.setdefault("UV_PYTHON_PREFERENCE", "system")
    # The merge can ask for a newer one than the developer has here.
    least = re.search(r">=\s*(\d+)\.(\d+)", str(
        _toml(merge).get("project", {}).get("requires-python", "")))
    old = least and python and [*map(int, theirs["version"].split(".")[:2])] < [
        *map(int, least.groups())]
    pin = () if old or (merge / ".python-version").is_file() else (
        "--python", theirs["python"]) if chosen_python or (
            python and re.search(r"\d\.\d", _name(argv[0]))) else ()
    synced: list[str] = []
    if (merge / "uv.lock").is_file():
        # One that nothing needed when it was installed is there because all of them are.
        alone = {_normal(dist["name"]) for dist in mine
                 if _place(dist, declared, merge)[0] != merge} - _bare(_names(
                     line for dist in found for line in dist["requires"]))
        members = _members((merge / "uv.lock").read_text("utf-8", "replace"))
        every = bool(alone) and any(all_of and all_of.keys() <= own for all_of in (
            members, *(_members(read("uv.lock")) for read in older)))
        for at in map(merge.joinpath, members.values() if every else ()):
            now.update((place, names | now.get(place, set())) for place, names in _places(
                [], at).items() if place[0] == "--extra")
        places = chosen(now)
        synced = ["sync", *(word for place in places if place[0] != "-r" for word in place),
                  *["--all-packages"] * every]
        _sync(merge, lambda: run(*synced, "-q", *pin, UV_PROJECT_ENVIRONMENT=str(folder)))
        if words := [word for place in places if place[0] == "-r" for word in place]:
            install(*words)
    else:
        # As "python -m venv" makes it, unless the developer's was made without pip.
        run("venv", "-q", *["--seed"] * (not chosen_python or "pip" in has), *pin, str(folder))
        ran.clear()  # Every way has this step.
        words = [word for place in usual if place != _OWN or merge not in projects
                 for word in place]
        for project, editable in projects.items():
            words += ["-e", str(project)] if editable else [str(project)]
        if words:
            install(*words)
        if projects:  # Only a build can tell the extras of a setup.py.
            now.update((place, _names(needs)) for place, needs in _extras(
                dist for dist in _describe(made, merge)["found"]
                if "dir_info" in dist["origin"]).items())
        if places := chosen(now):
            extras = ",".join(name for option, name in places if option == "--extra")
            if projects:  # uv only warns when one of the projects has no such extra.
                words = [f"{word}[{extras}]" if extras and Path(word) in projects else word
                         for word in words]
            elif extras and _OWN[1] not in words:
                words += _OWN
            ran.clear()
            words += [word for place in places if not projects or place[0] != "--extra"
                      for word in place]
            install(*words)
    after = _describe(made, merge)
    ever = set[str]().union(*asked.values(), *now.values())
    for program, version in programs.items():
        # Nobody declares it, so each developer installs it by hand.
        if not _has(ever, program) and (version or program == typed) and all(
                _normal(dist["name"]) != program for dist in after["found"]):
            install(f"{program}=={version}" if version else program)
    after = _describe(made, merge)
    now_has = {name: _need(name, dist) for dist in after["found"]
               for name in [_normal(dist["name"])]}
    unfit = set[str]()
    if yours := [need for name, was, need in which.yours if now_has.get(name, "") == was]:
        install(*yours)
        after = _describe(made, merge)
        # Would uv undo some of that to install once more what the merge declares?
        lent = {name for dist in after["found"] for name in [_normal(dist["name"])]
                if now_has.get(name) != _need(name, dist)}
        for again in (synced and [*synced, "--inexact"], words and ["pip", "install", *words]):
            changes = _changes([uv, *again, "--python", str(made)], merge, {
                **env, "UV_PROJECT_ENVIRONMENT": str(folder)}) if again else set[str]()
            if changes is None:
                raise Unprovable("uv does not tell if your packages fit what the merge declares")
            unfit |= changes & lent
        if which.unfit is not None and (wrong := unfit - which.unfit):
            # It can also be something that they need. Then none of them stays.
            out = [each for each in which.yours if each[0] in wrong] or [*which.yours]
            # What these brought has to go too, so a new environment never gets them.
            new = make(uv, argv, python, merge, folder.with_name(f"{folder.name}n"), older=older,
                       shares_history=shares_history, which=replace(which, yours=tuple(
                           each for each in which.yours if each not in out)))
            return replace(new, unfit=new.unfit | wrong, made_by=(
                f"{new.made_by}, without {', '.join(need for *_, need in out)}, which does not "
                "fit what the merge declares"))
    _take_notes(made, after["packages"], merge, read_only=False)
    has = {*declared, "pip", "setuptools", "wheel", *(
        _normal(dist["name"]) for dist in after["found"])}
    # Without either, these are the packages of the operating system.
    left = [dist for dist in found if (chosen_python or mine)
            and _normal(dist["name"]) not in has]
    needed = _bare(_names(line for dist in left for line in dist["requires"]))
    return GateEnvironment(
        made, frozenset({made.parent, *([python.parent] if python else [])}),
        tuple(dict.fromkeys(map(Path, theirs["scripts"]))), frozenset(), is_ours,
        made_by=f"{' && '.join(ran) or 'uv venv'}, with Python {after['version']}", needs=now_has,
        packages=tuple(sorted(f"{dist['name']} {dist['version']}" for dist in after["found"])),
        left_out=tuple(sorted(f"{dist['name']} {dist['version']}" for dist in left
                              if _normal(dist["name"]) not in needed)),
        more=tuple(place for place in now if place in possible and place != _OWN
                   and place not in places and not _bare(now[place]) <= has),
        unfit=frozenset(unfit))


def used(python: Path, made: GateEnvironment, merge: Path,
         ) -> tuple[Needs, Needs]:
    """What a run with the developer's packages used of them: those that the files which ran name
    in an import, and all that it loaded."""
    declared, loaded = _projects(merge), {file for file, _ in made.loaded()}
    found = {_normal(dist["name"]): dist for dist in _describe(python, merge)["found"]
             if not _is_mine(dist, declared, merge, made.is_ours)}
    named = set[str]()
    for name in {file for file, _ in of_merge(made.loaded(), merge)}:
        try:
            nodes = [*ast.walk(ast.parse((merge / name).read_bytes()))]
        except (OSError, SyntaxError, ValueError):  # It is no Python file, or for another one.
            continue
        for node in nodes:
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [
                node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else []
            named.update(name.partition(".")[0] for name in names)

    return {name: _need(name, dist) for name, dist in found.items() if named & {
        Path(file).parts[0].partition(".")[0] for file in dist["files"]}}, {
            name: _need(name, dist) for name, dist in found.items() if not loaded.isdisjoint(
                os.path.normcase(os.path.join(os.path.realpath(dist["site"]), file))
                for file in dist["files"])}


def path_of(merge: Path, path: str, shares_history: Callable[[Path], bool]) -> str:
    """PATH with the merge's own folder for each of a working copy of the same repository."""
    places = path.split(os.pathsep)
    for at, place in enumerate(places):
        # Many tools are clones too, some without their history. Only one that could be a working
        # copy is asked.
        if place and (top := _repository(Path(place))) and (
                own := merge / os.path.relpath(place, top)).is_dir() and shares_history(top):
            places[at] = str(own)
    return os.pathsep.join(places)


def watch(merge: Path, folder: Path, roots: list[str], env: dict[str, str]) -> None:
    """Let no Python that a check starts import a working copy of the same repository. The first
    commits tell whose it is. Each notes what it runs of the merge, also one that uv chose."""
    if not folder.exists():
        folder.mkdir()
        note_in(folder / "_constructicon_start.py", folder / "notes", merge, read_only=False)
    (folder / "sitecustomize.py").write_text(
        _START.format(merge=os.path.abspath(merge), roots=roots), "utf-8")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(folder), env.get("PYTHONPATH"))))


def _run(argv: list[str], at: Path, env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=at, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace", check=False)


def _changes(argv: list[str], at: Path, env: Mapping[str, str]) -> set[str] | None:
    """What uv would install, replace or remove, or None when it does not tell."""
    done = _run([*argv, "--dry-run", "--color", "never"], at, env)
    names = {_normal(name) for name in re.findall(r"(?m)^ [-+~] ([\w.-]+)", done.stderr)}
    return None if done.returncode or not (
        names or "Would make no changes" in done.stderr) else names


def _must(argv: list[str], merge: Path, env: Mapping[str, str]) -> None:
    # uv exits with 1 when it has an answer, and with 2 when it has none, as without a network.
    done = _run(argv, merge, env)
    if done.returncode == 2:  # On Windows, a virus scanner can hold a new program for a moment.
        time.sleep(1)
        done = _run(argv, merge, env)
    if done.returncode:
        said = (done.stderr or done.stdout).strip()[-3000:]
        if done.returncode == 1 and "network was disabled" not in said:
            raise NoInstall(said)
        raise Unprovable(f"uv cannot make the environment of the merge:\n{said}")


def _sync(merge: Path, sync: Callable[[], None]) -> None:
    """Install from the lock file. uv repairs one that does not fit the merge. That is a fault of
    the merge only when other packages are in it then."""
    lock = merge / "uv.lock"
    was = lock.read_bytes()

    def packages() -> list[tuple[str, ...]]:
        found = []
        for package in _toml(merge, "uv.lock").get("package", []):
            source = package.get("source", {})
            own = {"virtual", "editable", "directory"} & source.keys()
            found.append((package["name"], "" if own else str(package.get("version")),
                          "" if "registry" in source else str(source)))
        return sorted(found)

    before = packages()
    sync()
    after = packages()
    lock.write_bytes(was)
    if before != after:
        raise NoInstall("The uv.lock of the merge does not fit its pyproject.toml. Run uv lock in "
                        "the branch, and commit the file.")


def _toml(folder: Path, name: str = "pyproject.toml") -> dict[str, Any]:
    try:
        return tomllib.loads((folder / name).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _members(lock: str) -> dict[str, str]:
    """The projects of a workspace that this uv.lock installs, and their folders."""
    try:
        packages = tomllib.loads(lock).get("package", ())
    except ValueError:
        return {}
    return {_normal(package["name"]): package["source"]["editable"] for package in packages
            if "editable" in package.get("source", ())}


def _earlier(names: list[str], merge: Path, older: Iterable[Callable[[str], str]],
             place: Path) -> Iterable[Path]:
    """Folders with these files as they were before, where that is not as in the merge."""
    seen = [{name: (merge / name).read_text("utf-8", "replace") if (merge / name).is_file() else ""
             for name in names}]
    for number, read in enumerate(older):
        if (texts := {name: read(name) for name in names}) not in seen:
            seen.append(texts)
            for name in filter(texts.get, texts):
                (place / str(number) / name).parent.mkdir(parents=True, exist_ok=True)
                (place / str(number) / name).write_text(texts[name], "utf-8")
            yield place / str(number)


def _names(lines: Iterable[Any]) -> set[str]:
    """What these lines ask for. A package with an extra is more than the package."""
    return {_normal(need[1]) + (need[2] or "") for line in lines
            if isinstance(line, str) and (need := _NEED.match(line))}


def _need(name: str, dist: dict[str, Any]) -> str:
    """What installs the same again, or what is there now if it came from a folder."""
    url, vcs = dist["origin"].get("url"), dist["origin"].get("vcs_info")
    if vcs:
        url = f"{vcs['vcs']}+{url}@{vcs['commit_id']}"
    if inner := dist["origin"].get("subdirectory"):
        url = f"{url}#subdirectory={inner}"
    return f"{name} @ {url}" if url else f"{name}=={dist['version']}"


def _bare(names: Iterable[str]) -> set[str]:
    return {name.partition("[")[0] for name in names}


def _has(names: Iterable[str], program: str) -> bool:
    return program in _bare(names)


def _places(files: list[str], folder: Path) -> Places:
    """What the files of one version of the project declare."""
    data = _toml(folder)
    project = data.get("project", {})
    places = {_OWN: _names(project.get("dependencies", ()))} if project else {}
    for name, lines in project.get("optional-dependencies", {}).items():
        places["--extra", _normal(name)] = _names(lines)
    for name, lines in data.get("dependency-groups", {}).items():
        places["--group", _normal(name)] = _names(lines)
    for name in files:
        if (folder / name).is_file():
            text = (folder / name).read_text("utf-8", "replace").replace("\0", "")
            # One that only names another file, or an address, is like no other place.
            places["-r", name] = _names(lines := text.splitlines()) or {
                name for line in lines if line.strip() and not line.lstrip().startswith("#")}
    return places


def _extras(found: Iterable[dict[str, Any]]) -> dict[Place, list[str]]:
    """What each extra of these installed projects asks for."""
    extras: dict[Place, list[str]] = {}
    for dist in found:
        for line in dist["requires"]:
            for name in _EXTRA.findall(line):
                extras.setdefault(("--extra", _normal(name)), []).append(
                    _EXTRA.sub("python_version >= '0'", line))
    return extras


def _having(program: str, places: Places, named: bool) -> list[Place]:
    """One place that has the program, or for a new clone those that are named after tests."""
    for option in ("--group", "--extra", "-r"):
        if found := [place for place, names in places.items()
                     if place[0] == option and _has(names, program)]:
            return [min(found, key=lambda place: (
                not _TESTS.search(place[1]), len(places[place])))]
    return [place for place in places if named and place not in _USUAL and _TESTS.search(place[1])]


def _programs(argv: tuple[str, ...], found: list[dict[str, Any]]) -> tuple[str, dict[str, str]]:
    """The program that was typed, and what the developer has of the distributions that the command
    can need: that of the program, and pytest, which a script or "make" can start."""
    name = _name(argv[0])
    if _PYTHON.fullmatch(name):
        name = argv[argv.index("-m") + 1] if "-m" in argv[:-1] else ""
    programs = {_normal(dist["name"]): dist["version"] for dist in found
                if _normal(dist["name"]) == "pytest" or (name and (
                    "dir_info" not in dist["origin"]) and (name in dist["scripts"] or any(
                    Path(file).as_posix() in (f"{name}.py", f"{name}/__init__.py")
                    for file in dist["files"])))}
    return name, {"pytest": "", **programs} if name == "pytest" else programs


def _place(dist: dict[str, Any], declared: dict[str, list[Path]],
           merge: Path) -> tuple[Path | None, bool]:
    """The folder of the merge with the project of this distribution, and if it is a link."""
    local = dist["origin"].get("dir_info")
    if local is not None:
        folder = Path(os.path.realpath(url2pathname(urlsplit(dist["origin"]["url"]).path)))
        top = _repository(folder)
        place = Path(os.path.normpath(merge / os.path.relpath(folder, top))) if top else merge
        if any((place / name).is_file() for name in ("pyproject.toml", "setup.py")):
            return place, bool(local.get("editable"))
    places = declared.get(_normal(dist["name"]), [])  # The merge can have it elsewhere.
    return (merge if merge in places else places[0] if places else None), True


def _no_longer_needed(mine: list[dict[str, Any]], declared: dict[str, list[Path]], merge: Path,
                      extra: tuple[Place, ...]) -> set[Path]:
    """The projects that came only with another one, and that no other one in the merge needs now.
    A new install does not have them."""
    names, needed = dict[Path, str](), dict[Path, set[str]]()  # When they were installed.
    for dist in mine:
        if place := _place(dist, declared, merge)[0]:
            names[place] = _normal(dist["name"])
            needed[place] = _bare(_names(
                line for line in dist["requires"] if not (asked := _EXTRA.findall(line)) or any(
                    ("--extra", _normal(name)) in extra for name in asked)))

    def needs(place: Path) -> set[str]:
        project = _toml(place).get("project", {})
        if not project or {"dependencies", "optional-dependencies"} & {*project.get("dynamic", ())}:
            return needed[place]  # Only a build can tell.
        places = _places([], place)
        return _bare(set[str]().union(*(places.get(one, ()) for one in (_OWN, *extra))))

    left = {*names}
    came = {place for place in left if place != merge and any(
        names[place] in needed[other] for other in left - {place})}
    while gone := {place for place in came & left if not any(
            names[place] in needs(other) for other in left - {place})}:
        left -= gone
    return {*names} - left
