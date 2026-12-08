"""The D-11 EXPLAIN runner, against a fake cluster (no live Couchbase).

``python -m openwellness_api.compat.shared.n1ql_explain`` collects every
module-level ``N1QL_*`` string of ``openwellness_api.compat``, substitutes
dummy literals for its ``$parameters`` and its ``{keyspace}`` token, sends
``EXPLAIN <statement>`` and prints one ``EXPLAIN_RESULT`` line per statement
plus ``EXPLAIN_COUNT``, the contract ``scripts/check_n1ql_explain.sh``
(opserver, 11-06) parses. It never executes a statement and never creates an
index (D-11).
"""

from __future__ import annotations

import importlib
import io
import re
import sys
from pathlib import Path
from typing import Any

import pytest

RESULT_LINE = re.compile(r"^EXPLAIN_RESULT \S+ (ok|primary)( \S+)*$")

INDEX_PLAN: list[dict[str, Any]] = [
    {
        "plan": {
            "#operator": "Sequence",
            "~children": [
                {"#operator": "IndexScan3", "index": "idx_type", "keyspace": "spring"},
                {"#operator": "Fetch", "keyspace": "spring"},
            ],
        },
        "text": "SELECT ...",
    }
]
PRIMARY_PLAN: list[dict[str, Any]] = [
    {
        "plan": {
            "#operator": "Sequence",
            "~children": [{"#operator": "PrimaryScan3", "index": "#primary"}],
        }
    }
]
SPAN_PRIMARY_PLAN: list[dict[str, Any]] = [
    {"plan": {"#operator": "IndexScan3", "index": "#primary", "spans": [{"range": []}]}}
]


class FakeResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def rows(self) -> list[dict[str, Any]]:
        return self._rows


class FakeCluster:
    """``cluster.query(statement)`` returning canned EXPLAIN rows."""

    def __init__(self, plans: dict[str, list[dict[str, Any]]] | None = None, fail: bool = False):
        self.plans = plans or {}
        self.fail = fail
        self.sent: list[str] = []

    def query(self, statement: str, *args: Any, **kwargs: Any) -> FakeResult:
        self.sent.append(statement)
        if self.fail:
            raise RuntimeError("query service refused")
        for marker, plan in self.plans.items():
            if marker in statement:
                return FakeResult(plan)
        return FakeResult(INDEX_PLAN)


@pytest.fixture
def fake_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A package ``fakecompat`` with N1QL constants in two modules."""
    root = tmp_path / "fakecompat"
    (root / "sub").mkdir(parents=True)
    (root / "__init__.py").write_text("")
    (root / "sub" / "__init__.py").write_text("")
    (root / "weights.py").write_text(
        "N1QL_WEIGHTS = (\n"
        "    'SELECT meta().id, * FROM {keyspace} WHERE type=\"Weight\" '\n"
        "    'AND owner=$owner AND createdAt >= $start LIMIT $limit OFFSET $offset'\n"
        ")\n"
        "N1QL_NOT_A_STRING = 3\n"
        "OTHER_SQL = 'SELECT 1'\n"
    )
    (root / "sub" / "posts.py").write_text(
        "from ..weights import N1QL_WEIGHTS\n"
        "N1QL_POSTS = 'SELECT * FROM {keyspace} WHERE type=\"Post\" AND owner=$owner'\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    yield "fakecompat"
    for name in [m for m in sys.modules if m == "fakecompat" or m.startswith("fakecompat.")]:
        del sys.modules[name]


@pytest.fixture
def empty_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    root = tmp_path / "emptycompat"
    root.mkdir()
    (root / "__init__.py").write_text("X = 'SELECT 1'\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield "emptycompat"
    sys.modules.pop("emptycompat", None)


def _runner() -> Any:
    return importlib.import_module("openwellness_api.compat.shared.n1ql_explain")


def test_collect_finds_module_level_n1ql_strings_once(fake_package: str) -> None:
    found = _runner().collect(fake_package)

    assert [(module, name) for module, name, _ in found] == [
        ("fakecompat.sub.posts", "N1QL_POSTS"),
        ("fakecompat.weights", "N1QL_WEIGHTS"),
    ]


def test_substitute_replaces_paging_params_with_1_and_others_with_x() -> None:
    statement = "SELECT * FROM {keyspace} WHERE owner=$owner AND s=$study LIMIT $limit OFFSET $offset SKIP $skip"

    assert _runner().substitute(statement, keyspace="spring") == (
        'SELECT * FROM `spring` WHERE owner="x" AND s="x" LIMIT 1 OFFSET 1 SKIP 1'
    )


def test_classify_reads_index_scans_and_primary_scans() -> None:
    runner = _runner()

    assert runner.classify(INDEX_PLAN) == ("ok", ["idx_type"])
    assert runner.classify(PRIMARY_PLAN) == ("primary", ["#primary"])
    assert runner.classify(SPAN_PRIMARY_PLAN) == ("primary", ["#primary"])
    assert runner.classify([{"plan": {"#operator": "PrimaryScan"}}]) == ("primary", [])


def test_main_prints_one_result_per_statement_and_the_count(fake_package: str) -> None:
    cluster = FakeCluster({'"Post"': PRIMARY_PLAN})
    out = io.StringIO()

    rc = _runner().main(package=fake_package, cluster=cluster, keyspace="spring", out=out)

    assert rc == 0
    lines = out.getvalue().splitlines()
    assert lines == [
        "EXPLAIN_RESULT fakecompat.sub.posts.N1QL_POSTS primary #primary",
        "EXPLAIN_RESULT fakecompat.weights.N1QL_WEIGHTS ok idx_type",
        "EXPLAIN_COUNT 2",
    ]
    for line in lines[:-1]:
        assert RESULT_LINE.match(line), line


def test_every_statement_sent_is_an_explain_with_dummy_literals(fake_package: str) -> None:
    cluster = FakeCluster()

    _runner().main(package=fake_package, cluster=cluster, keyspace="spring", out=io.StringIO())

    assert cluster.sent, "nothing was sent"
    for statement in cluster.sent:
        assert statement.startswith("EXPLAIN SELECT ")
        assert "$" not in statement
        assert "{keyspace}" not in statement
    weights = next(s for s in cluster.sent if "Weight" in s)
    assert 'owner="x"' in weights
    assert "LIMIT 1 OFFSET 1" in weights
    assert "FROM `spring`" in weights


def test_no_n1ql_constants_prints_a_zero_count(empty_package: str) -> None:
    cluster = FakeCluster()
    out = io.StringIO()

    rc = _runner().main(package=empty_package, cluster=cluster, keyspace="spring", out=out)

    assert rc == 0
    assert out.getvalue().splitlines() == ["EXPLAIN_COUNT 0"]
    assert cluster.sent == []


def test_a_query_error_exits_1(fake_package: str) -> None:
    rc = _runner().main(
        package=fake_package, cluster=FakeCluster(fail=True), keyspace="spring", out=io.StringIO()
    )

    assert rc == 1


def test_a_constant_that_is_not_a_select_is_refused_unsent(
    fake_package: str, tmp_path: Path
) -> None:
    (tmp_path / "fakecompat" / "bad.py").write_text(
        "N1QL_DROP = 'CREATE PRIMARY INDEX ON {keyspace}'\n"
    )
    cluster = FakeCluster()

    rc = _runner().main(package=fake_package, cluster=cluster, keyspace="spring", out=io.StringIO())

    assert rc == 1
    assert not any("CREATE" in s for s in cluster.sent)


def test_the_compat_package_constants_all_explain(monkeypatch: pytest.MonkeyPatch) -> None:
    # The real package: every constant collects and renders without a $ or
    # {keyspace} left, whatever their number.
    runner = _runner()
    cluster = FakeCluster()
    out = io.StringIO()

    rc = runner.main(cluster=cluster, keyspace="spring", out=out)

    assert rc == 0
    lines = out.getvalue().splitlines()
    assert lines[-1] == f"EXPLAIN_COUNT {len(runner.collect())}"
    assert len(cluster.sent) == len(runner.collect())
