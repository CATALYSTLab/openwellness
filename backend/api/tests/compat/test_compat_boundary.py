"""The compat boundary: each half is one directory delete (D-21, D-22).

* Pitfall 9 / D-21: nothing outside ``compat/`` imports compat except
  ``main.py``; ``compat/coachapp`` and ``compat/mobile`` never import each
  other, and ``compat/shared`` imports neither half.
* D-22: deleting either half from a copy of the source tree leaves
  ``create_app()`` importable and serving ``/healthz``.
* COMPAT-03 adjacency: a route both callers use lives in ``compat/shared``,
  never in both halves, so no (method, path) is registered twice.
* D-22: each package README carries its demolition trigger; this file's
  ``test_readme_triggers`` pins the text.
"""

from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import textwrap
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from openwellness_api.compat.coachapp import build_router as coachapp_router
from openwellness_api.compat.mobile import build_router as mobile_router
from openwellness_api.compat.shared import build_router as shared_router
from openwellness_api.main import create_app

SRC = Path(__file__).resolve().parents[2] / "src"
PACKAGE = SRC / "openwellness_api"
COMPAT = PACKAGE / "compat"
COMPAT_MODULE = "openwellness_api.compat"
HALVES = ("coachapp", "mobile")


def _module_parts(path: Path) -> list[str]:
    """``openwellness_api.x.y`` as parts, for a file under ``SRC``."""
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return parts


def _imported_modules(path: Path, source: str | None = None) -> set[str]:
    """Every module ``path`` imports, with relative imports resolved.

    ``from x import name`` also yields ``x.name``, since ``name`` may be a
    submodule (``from . import compat``). ``source`` overrides the file's
    text (for the resolver's own test).
    """
    text = path.read_text(encoding="utf-8") if source is None else source
    tree = ast.parse(text, filename=str(path))
    parts = _module_parts(path)
    package = parts if path.name == "__init__.py" else parts[:-1]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)]
                module = ".".join(base + (node.module.split(".") if node.module else []))
            else:
                module = node.module or ""
            found.add(module)
            found.update(f"{module}.{alias.name}" for alias in node.names)
    return found


def _imports_under(path: Path, prefix: str, source: str | None = None) -> list[str]:
    return sorted(
        module
        for module in _imported_modules(path, source)
        if module == prefix or module.startswith(prefix + ".")
    )


def _py_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import openwellness_api.compat.shared\n", "openwellness_api.compat.shared"),
        ("from openwellness_api.compat import coachapp\n", "openwellness_api.compat.coachapp"),
        ("from ..compat.coachapp import studies\n", "openwellness_api.compat.coachapp"),
        ("from .. import compat\n", "openwellness_api.compat"),
    ],
)
def test_resolver_sees_absolute_relative_and_submodule_imports(source: str, expected: str) -> None:
    """Guard against a vacuous boundary check: every import form is seen."""
    as_if = PACKAGE / "event_handlers" / "probe.py"
    assert expected in _imports_under(as_if, COMPAT_MODULE, source)
    assert _imports_under(as_if, COMPAT_MODULE, "from ..deps import principal\n") == []


def test_no_import_outside_compat() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _py_files(PACKAGE):
        rel = path.relative_to(PACKAGE)
        if rel.parts[0] == "compat" or rel == Path("main.py"):
            continue
        hits = _imports_under(path, COMPAT_MODULE)
        if hits:
            offenders[str(rel)] = hits
    assert offenders == {}


def test_halves_do_not_import_each_other() -> None:
    offenders: dict[str, list[str]] = {}
    for half in HALVES:
        others = [h for h in HALVES if h != half]
        for path in _py_files(COMPAT / half):
            for other in others:
                hits = _imports_under(path, f"{COMPAT_MODULE}.{other}")
                if hits:
                    offenders[str(path.relative_to(COMPAT))] = hits
    for path in _py_files(COMPAT / "shared"):
        for half in HALVES:
            hits = _imports_under(path, f"{COMPAT_MODULE}.{half}")
            if hits:
                offenders[str(path.relative_to(COMPAT))] = hits
    assert offenders == {}


_SURVIVOR = textwrap.dedent(
    """
    import sys
    import openwellness_api
    assert openwellness_api.__file__.startswith(sys.argv[1]), openwellness_api.__file__
    from openwellness_api.main import create_app
    app = create_app()
    paths = {getattr(r, "path", None) for r in app.routes}
    assert "/healthz" in paths, sorted(p for p in paths if p)
    print("\\n".join(sorted(p for p in paths if p)))
    """
)


def _survives_deleting(half: str, tmp_path: Path) -> set[str]:
    copy = tmp_path / "src"
    shutil.copytree(PACKAGE, copy / "openwellness_api", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.rmtree(copy / "openwellness_api" / "compat" / half)
    env = {
        **os.environ,
        "PYTHONPATH": str(copy) + os.pathsep + os.environ.get("PYTHONPATH", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.run(
        [sys.executable, "-c", _SURVIVOR, str(copy)],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    return set(proc.stdout.split())


def test_create_app_survives_deleting_mobile(tmp_path: Path) -> None:
    paths = _survives_deleting("mobile", tmp_path)
    # The coachapp half still serves.
    assert "/api/participants" in paths
    assert "/api/studies/{id}" in paths


def test_create_app_survives_deleting_coachapp(tmp_path: Path) -> None:
    paths = _survives_deleting("coachapp", tmp_path)
    assert "/api/participants" not in paths
    assert "/api/studies/{id}" not in paths
    # Permanent contracts are untouched.
    assert "/api/eventHandlers/post" in paths


def _route_keys(router_routes: Sequence[object]) -> list[tuple[str, str]]:
    return [
        (method, route.path)
        for route in router_routes
        if isinstance(route, APIRoute)
        for method in sorted(route.methods or ())
    ]


def test_no_route_registered_twice() -> None:
    package_keys = (
        _route_keys(shared_router().routes)
        + _route_keys(coachapp_router().routes)
        + _route_keys(mobile_router().routes)
    )
    duplicates = [key for key, n in Counter(package_keys).items() if n > 1]
    assert duplicates == []
    assert package_keys, "the compat packages register no routes"

    app_keys = Counter(_route_keys(list(create_app().routes)))
    assert [key for key in package_keys if app_keys[key] != 1] == []


README_TEST = "test_readme_triggers"


@pytest.mark.parametrize(
    ("package", "required"),
    [
        ("coachapp", ("FUT-02", "30 days of zero hits")),
        ("mobile", ("FUT-04", "90 days of zero hits")),
        ("shared", ("both halves",)),
    ],
)
def test_readme_triggers(package: str, required: tuple[str, ...]) -> None:
    readme = COMPAT / package / "README.md"
    assert readme.is_file(), readme
    text = readme.read_text(encoding="utf-8")
    for phrase in (*required, "stored logs", README_TEST):
        assert phrase in text, f"{package}/README.md lacks {phrase!r}"
