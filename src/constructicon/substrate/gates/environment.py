"""The Python environment of one gate run: the caller's, with the merge as its project.

The working directory does not decide what Python imports. An editable install
links an environment to a developer's folder, so a check of the merge would test
that folder instead. Nothing here watches for that. The checks get a fresh virtual
environment that finds the caller's installed packages but follows none of its
links. In place of a link to a working copy of the merge's repository stands the
same folder of the merge. A child process, ``python -I`` and a type checker then
find the merge as well, because the environment names no other folder.

What the merge cannot replace is refused with a reason: project code that an
install copied or built, and a link whose folder the merge does not have. A
distribution's metadata, such as its entry points, stays the caller's.
"""

from __future__ import annotations

import ast
import functools
import json
import os
import re
import shutil
import subprocess
import tomllib
from collections.abc import Callable, Iterator, Mapping
from configparser import ConfigParser
from configparser import Error as ConfigError
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

RULE = 1  # Part of the check-set hash. Raise it when a check would import differently.

# Runs in the caller's Python, which can be older than this one.
_DESCRIBE = """
import json, os, site, sysconfig
from importlib.metadata import distributions
sites = [p for p in site.getsitepackages() if os.path.isdir(p)]
if site.ENABLE_USER_SITE and os.path.isdir(site.getusersitepackages()):
    sites.append(site.getusersitepackages())
found = [{
    "site": place,
    "name": dist.metadata["Name"] or "",
    "files": [str(file) for file in dist.files or ()],
    "origin": json.loads(dist.read_text("direct_url.json") or "{}"),
    "scripts": [entry.name for entry in dist.entry_points
                if entry.group in ("console_scripts", "gui_scripts")],
} for place in sites for dist in distributions(path=[place])]
print(json.dumps({"sites": sites, "found": found, "packages": sysconfig.get_path("purelib"),
                  "scripts": sysconfig.get_path("scripts")}))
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
_WINDOWS = os.name == "nt"
_PYTHON = re.compile(r"(python|pypy)[\d.]*[tw]?")


class Unprovable(Exception):
    """A check could run code of the merge's project that is not the merge's."""


@dataclass(frozen=True)
class GateEnvironment:
    """How to start a check so that its Python finds the merge."""

    python: Path
    caller: Path  # the caller's scripts folder
    launched: frozenset[str]

    def start(self, argv: tuple[str, ...],
              caller: Mapping[str, str]) -> tuple[list[str], dict[str, str]]:
        """The same command and variables, without a path into the caller's environment."""
        env = {k: v for k, v in caller.items() if k not in (
            "PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "PYTHONPYCACHEPREFIX", "CONDA_PREFIX")}
        path = [p for p in caller.get("PATH", "").split(os.pathsep)
                if p and not (_is_environment(self.caller.parent) and _same(p, self.caller))]
        env["PATH"] = os.pathsep.join((str(self.python.parent), *path))
        env["VIRTUAL_ENV"] = str(self.python.parent.parent)
        # A relative entry names a folder of the merge, because checks start there.
        if own := [p for p in caller.get("PYTHONPATH", "").split(os.pathsep)
                   if p and not Path(p).is_absolute()]:
            env["PYTHONPATH"] = os.pathsep.join(own)

        rest = [self._moved(part) for part in argv[1:]]
        program = Path(argv[0])
        if _WINDOWS and program.stem in self.launched and (
                program.name == argv[0] or _same(program.parent, self.caller)):
            return [str(self.python), "-c", _LAUNCH, program.stem, *rest], env
        moved = [self._moved(argv[0]), *rest]
        # Windows would look a bare name up on this process's PATH, not on the check's.
        moved[0] = shutil.which(moved[0], path=env["PATH"]) or moved[0]
        return moved, env

    def _moved(self, part: str) -> str:
        """The same program of this environment. The caller's own may not stay in a command."""
        if os.path.dirname(part) and _same(os.path.dirname(part), self.caller):
            for name in (Path(part).name, Path(part).name + ".exe"):
                if (made := self.python.parent / name).exists():
                    return str(made)
            kept = _is_environment(self.caller.parent) or Path(part).stem in self.launched
        else:
            kept = _is_environment(self.caller.parent) and (
                os.path.normcase(self.caller) in os.path.normcase(part))
        if kept:
            raise Unprovable(f"the command names the caller's environment in {part[:200]!r}. "
                             "Name the program alone, or use: python -m <module>")
        return part


def python_of(argv: tuple[str, ...]) -> Path | None:
    """The caller's Python that this command would use; None when there is none."""
    for part in (shutil.which(argv[0]) or argv[0], *argv[1:]):
        if os.path.dirname(part):
            program = Path(os.path.abspath(part))
            if _is_environment(program.parent.parent):
                return program.parent / ("python.exe" if _WINDOWS else "python")
            if _PYTHON.fullmatch(program.stem if _WINDOWS else program.name) and program.is_file():
                return program
    found = shutil.which("python") or shutil.which("python3")
    return Path(found) if found else None


def build(python: Path, merge: Path, folder: Path, *,
          shares_history: Callable[[Path], bool]) -> GateEnvironment:
    """Make the environment in ``folder``. The callback knows the merge's repository."""
    known = functools.cache(shares_history)

    def is_ours(place: Path) -> bool:
        top = _repository(place)
        return top is not None and known(top)

    if is_ours(merge.parent):
        raise Unprovable(f"the workspace folder {merge.parent} is inside a working copy, where "
                         "a tool can find configuration that is not the merge's")
    clean = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    described = json.loads(_run([str(python), "-c", _DESCRIBE], clean, folder.parent))
    sites = [Path(site) for site in described["sites"]]
    ours, others = _links(described["found"], sites, merge, is_ours)

    # ponytail: one virtual environment per interpreter and gate run, about a second.
    _run([str(python), "-m", "venv", "--without-pip", str(folder)], clean, folder.parent)
    made = folder / ("Scripts/python.exe" if _WINDOWS else "bin/python")
    target = json.loads(_run([str(made), "-c", _DESCRIBE], clean, folder.parent))["packages"]
    # The first line also holds in a child whose variables were cleared: no check may
    # write bytecode into the merge that it tests.
    lines = ["import sys; sys.dont_write_bytecode = True", *map(str, (*ours, *sites, *others))]
    Path(target, "merge.pth").write_text("\n".join(dict.fromkeys(lines)) + "\n", "utf-8")
    environment = GateEnvironment(made, Path(described["scripts"]), frozenset(
        name for dist in described["found"] for name in dist["scripts"]))
    _copy_programs(environment)
    return environment


def _links(found: list[dict[str, Any]], sites: list[Path], merge: Path,
           is_ours: Callable[[Path], bool]) -> tuple[list[Path], list[Path]]:
    """The merge's folders and the other folders that the environment must name."""
    declared = _projects(merge)
    mine = [dist for dist in found if _is_mine(dist, declared, merge, is_ours)]
    owned = {Path(dist["site"], file) for dist in mine for file in dist["files"]}
    ours: list[Path] = []
    others: list[Path] = []
    linking: set[Path] = set()
    for file, folder in (link for site in sites for link in _linked_folders(site)):
        if file not in owned and not is_ours(folder):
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
        ours.append(place)
    for dist in found:
        files = [Path(dist["site"], file) for file in dist["files"]]
        if linking.isdisjoint(files):
            if dist in mine:
                raise Unprovable(f"{dist['name']} is not linked to a folder, so a check could test "
                                 "an installed copy. Use: python -m pip install -e <its folder>")
        elif built := next((file for file in files if file not in linking and file.suffix in (
                ".py", ".pyc", ".pyi", ".pyd", ".so") and ".." not in file.parts), None):
            raise Unprovable(f"the install of {dist['name']} built {built.name}, which is not a "
                             "file of the merge")
    return ours, others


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
    old, new = environment.caller, environment.python.parent
    whole = _is_environment(old.parent)
    for source in old.iterdir() if old.is_dir() else ():
        made, launched = new / source.name, source.stem in environment.launched
        if (made.exists() or not source.is_file() or not (whole or launched)
                or (_WINDOWS and launched) or re.match("(de)?activate", source.name)):
            continue
        with source.open("rb") as stream:
            script = stream.read(2) == b"#!"
        if not script:
            if _WINDOWS:
                shutil.copy2(source, made)
            else:
                made.symlink_to(source)
            continue
        first, _, rest = source.read_bytes().partition(b"\n")
        if b"python" in first or b"pypy" in first:  # Longer than the kernel allows, maybe.
            first = (b"#!/bin/sh\n'''exec' \"" + os.fsencode(environment.python)
                     + b"\" \"$0\" \"$@\"\n' '''")
        made.write_bytes(first + b"\n" + rest.replace(
            os.fsencode(old / "python"), os.fsencode(new / "python")))
        shutil.copymode(source, made)


def _run(argv: list[str], env: dict[str, str], cwd: Path) -> str:
    """The last line that a helper process printed."""
    done = subprocess.run(argv, env=env, cwd=cwd, capture_output=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, check=False, timeout=120)
    if done.returncode:
        raise Unprovable(f"{argv[0]} {argv[1]} could not describe or make an environment: "
                         f"{(done.stderr or done.stdout).strip()[-500:]}")
    return (done.stdout.strip().splitlines() or [""])[-1]


def _repository(folder: Path) -> Path | None:
    return next((top for top in (folder, *folder.parents) if (top / ".git").exists()), None)


def _is_environment(prefix: Path) -> bool:
    return (prefix / "pyvenv.cfg").is_file()


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _same(one: Path | str, other: Path) -> bool:
    return os.path.normcase(os.path.abspath(one)) == os.path.normcase(os.path.abspath(other))
