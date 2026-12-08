"""The D-11 EXPLAIN runner: plans for every compat N1QL statement, read-only.

D-11: a compat route may only run N1QL that plans on an index the host
already has; a plan that scans the primary index blocks the flip, and no
index is ever added for compat. ``scripts/check_n1ql_explain.sh`` (opserver)
runs this module inside ``ow_api`` on staging and production before each
read-batch flip::

    docker compose exec -T ow_api python -m openwellness_api.compat.shared.n1ql_explain

What it does:

- :func:`collect` imports every module under ``openwellness_api.compat``
  and takes each ``N1QL_*`` string assigned at that module's top level (a
  constant imported from another module counts once, where it is defined);
- :func:`substitute` fills the statement's ``{keyspace}`` token with the
  backticked bucket name, ``$limit``/``$offset``/``$skip`` with ``1`` and
  every other ``$name`` with ``"x"`` (dummy literals, never real ids);
- :func:`main` sends ``EXPLAIN <statement>`` for each, through the Couchbase
  cluster the API's lifespan opens, and prints the contract lines::

      EXPLAIN_RESULT <module>.<NAME> ok|primary <index names>
      EXPLAIN_COUNT <n>

  exiting 0, or 1 on a query error or a constant that is not a SELECT.

:func:`classify` reads the plan: ``primary`` when any operator is
``PrimaryScan``/``PrimaryScan3`` or any index named is ``#primary`` (a
span-bounded primary lookup is still a rewrite candidate; a KV get is the
fix D-11 names), ``ok`` otherwise.

Read-only by construction: every statement sent starts with ``EXPLAIN
SELECT``, which plans without executing; a constant whose statement is not
a SELECT is refused before anything is sent. Nothing here builds, drops or
alters an index.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import pkgutil
import re
import sys
from collections.abc import Iterable
from typing import Any, Final, TextIO

__all__ = ["PACKAGE", "classify", "collect", "main", "substitute"]

PACKAGE: Final = "openwellness_api.compat"
PREFIX: Final = "N1QL_"
KEYSPACE_TOKEN: Final = "{keyspace}"

_PARAM: Final = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_PAGING: Final = frozenset({"limit", "offset", "skip"})
_PRIMARY_OPERATORS: Final = frozenset({"PrimaryScan", "PrimaryScan3"})
_SELECT: Final = re.compile(r"^\s*SELECT\s", re.IGNORECASE)


def _modules(package: str) -> list[Any]:
    root = importlib.import_module(package)
    found = [root]
    path = getattr(root, "__path__", None)
    if path is not None:
        for info in pkgutil.walk_packages(path, root.__name__ + "."):
            found.append(importlib.import_module(info.name))
    return found


def _top_level_names(module: Any) -> set[str]:
    """Names a module assigns at its own top level (not imports)."""
    try:
        tree = ast.parse(inspect.getsource(module))
    except (OSError, TypeError):
        return set()
    names: set[str] = set()
    for node in tree.body:
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        names.update(t.id for t in targets if isinstance(t, ast.Name))
    return names


def collect(package: str = PACKAGE) -> list[tuple[str, str, str]]:
    """``(module, NAME, statement)`` for each ``N1QL_*`` str constant, sorted."""
    found: list[tuple[str, str, str]] = []
    for module in _modules(package):
        defined = _top_level_names(module)
        for name, value in vars(module).items():
            if name.startswith(PREFIX) and name in defined and isinstance(value, str):
                found.append((module.__name__, name, value))
    return sorted(found)


def substitute(statement: str, keyspace: str | None = None) -> str:
    """Dummy literals for the parameters, the bucket for ``{keyspace}``."""

    def literal(match: re.Match[str]) -> str:
        return "1" if match.group(1).lower() in _PAGING else '"x"'

    text = _PARAM.sub(literal, statement)
    if keyspace is not None:
        text = text.replace(KEYSPACE_TOKEN, f"`{keyspace}`")
    return text


def _walk(node: Any) -> Iterable[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def classify(explain: Any) -> tuple[str, list[str]]:
    """``(verdict, index names)`` for an EXPLAIN result (rows or one plan)."""
    operators: set[str] = set()
    indexes: set[str] = set()
    for node in _walk(explain):
        operator = node.get("#operator")
        if isinstance(operator, str):
            operators.add(operator)
        index = node.get("index")
        if isinstance(index, str):
            indexes.add(index)
    primary = bool(operators & _PRIMARY_OPERATORS) or any("#primary" in i for i in indexes)
    return ("primary" if primary else "ok", sorted(indexes))


def _open_cluster() -> tuple[Any, str, Any]:
    """The cluster and bucket name, opened as the API's lifespan opens them."""
    from dependency_injector import providers

    from ...config import AppConfig
    from ...container import ApplicationContainer

    container = ApplicationContainer()
    container.app_config.override(providers.Object(AppConfig()))
    repository = container.repositories.entity_repository()
    repository.initialize()
    return repository.cluster, repository.bucket_name, repository


def _rows(result: Any) -> list[Any]:
    rows = result.rows() if hasattr(result, "rows") else result
    return list(rows)


def main(
    *,
    package: str = PACKAGE,
    cluster: Any = None,
    keyspace: str | None = None,
    out: TextIO | None = None,
) -> int:
    out = out if out is not None else sys.stdout
    repository = None
    statements = collect(package)
    for module, name, statement in statements:
        if not _SELECT.match(statement):
            print(f"N1QL_EXPLAIN refused {module}.{name}: not a SELECT", file=sys.stderr)
            return 1
    try:
        if statements and cluster is None:
            cluster, keyspace, repository = _open_cluster()
        for module, name, statement in statements:
            try:
                plan = _rows(cluster.query("EXPLAIN " + substitute(statement, keyspace)))
            except Exception as exc:
                print(f"N1QL_EXPLAIN query error {module}.{name}: {type(exc).__name__}", file=sys.stderr)
                return 1
            verdict, indexes = classify(plan)
            print(" ".join(["EXPLAIN_RESULT", f"{module}.{name}", verdict, *indexes]), file=out)
        print(f"EXPLAIN_COUNT {len(statements)}", file=out)
        return 0
    finally:
        if repository is not None:
            try:
                repository.cleanup()
            except Exception:  # pragma: no cover - shutdown best-effort
                pass


if __name__ == "__main__":  # pragma: no cover - the operator's entry point
    sys.exit(main())
