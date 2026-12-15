"""``GET /api/summary``: frame's weekly summary of one participant (R2, 11-08).

Frame: ``api/server/api/summary.js`` (frame ``api`` @ ``59dc146``).

Route (98-115): ``auth.scope: 'admin'``; ``validate.query: {owner:
Joi.string().required(), start: Joi.number().required()}``; ``pre:
[requireAdminGroup('root')]``. hapi order: scope, query (production 400),
group.

Handler (116-130): ``start = Moment.unix(start).startOf('day')`` in the
process's local time zone (frame and ``ow_api`` take ``TZ`` from the same
``.env``), then for seven days ``summaryWithParams(owner, start.unix(),
Moment(start).endOf('day').unix())`` and ``start.add(1, 'days')``, all
awaited with ``Promise.all``: any rejection is hapi's 500.

``summaryWithParams`` (133-173), per day window ``[s, e]``:

1. ``PhysicalActivity.fetch``: view ``physicalActivity/
   byOwnerAndDateOfActivityAndCreatedAt``, keys ``[owner, s, 0]`` to
   ``[owner, e, 99999999999]`` end inclusive; ``manualMinutes += value.mvpa``.
   frame also reads each row's full document for ``met`` (errors swallowed),
   which the summary never uses, so it is not read here; its assignment
   ``value.met = ...`` throws on a value that is not an object (a 500).
2. ``FitbitRecord.fetchSummariesInRange``: view ``fitbitRecord/
   summariesByOwnerAndFitbitDateAndCreatedAt``, ``group_level(2)``, keys
   ``[owner, <local date of s>, 0]`` to ``[owner, <local date of e>,
   99999999999]``; ``fitbitMinutes += mvpa`` when defined.
3. ``UserFood.fetch``: view ``userFood/byOwnerAndDateEatenAndCreatedAt``,
   keys ``[owner, s, 0]`` to ``[owner, e, 9999999999999]``; ``calories +=
   value.calories``, ``fats += value.fat``.
4. ``Participant.fetchWeightByDay`` (``models/mongoose/participant.js``
   269-308, a static: it reads Couchbase, not Mongo): ``Weight.fetch``
   (``N1QL_WEIGHTS``) and ``FitbitWeight.fetch`` (``N1QL_FITBIT_WEIGHTS``),
   concatenated, sorted by date then ``createdAt``, the latest ``createdAt``
   kept per date. A manual weight's date is the UTC date of ``createdAt +
   createdAtTzOffset`` (``Weight.ymd``), with ``weightType 'Manual'``; a
   Fitbit weight keeps its ``date``, converts ``weight`` with ``kg * 2.2046``
   and has ``weightType 'Aria'``. The day uses it only when there is exactly
   one date.

The day is ``{activity: fitbitMinutes + manualMinutes, calories, fat, date:
s, weight, weightType}`` under JavaScript's ``+`` (:func:`js_add`): a
missing value makes ``NaN`` (written ``null``), a string concatenates.

N1QL: frame builds both weight statements by concatenating ``owner`` and the
bounds into the text. FINDING (D-03): ``owner`` comes from the query string,
so a root admin can inject N1QL. Here the values are named parameters
(``$owner``, ``$start``...): for every owner without a ``"`` or ``\\`` the
rows are the same; an injecting owner reads nothing instead of whatever
frame's rewritten statement does. The statements are the module's
``N1QL_*`` constants, which the D-11 EXPLAIN gate plans (``{keyspace}`` is
the bucket ``deps.bucket`` opened, the keyspace frame names as its Sync
Gateway database). frame's ``meta().id NOT LIKE "_sync:rev%"`` is applied to
the rows, not in the statements (:mod:`..shared.sync_rev`). Not reproduced: a Moment that is invalid (a ``start``
outside JavaScript's date range) answers 500 here, and a zone whose clocks
skip midnight is read with ``zoneinfo``'s fold rule, not Moment's.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Annotated, Any, Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from couchbase.options import QueryOptions, ViewOptions
from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ...event_handlers.hapi import internal, js_string
from ..shared.deps import CompatDeps, get_compat_deps
from ..shared.errors import log_compat_error
from ..shared.frame_session import FrameCredentials, frame_scope, require_admin_group
from ..shared.joi import MISSING, j_number, j_string, query_dependency
from ..shared.js_json import JsJSONResponse
from ..shared.sync_rev import without_rev_copies

PATH: Final = "/api/summary"

QUERY: Final = {"owner": j_string().required(), "start": j_number().required()}

PA_VIEW: Final = ("physicalActivity", "byOwnerAndDateOfActivityAndCreatedAt")
FITBIT_VIEW: Final = ("fitbitRecord", "summariesByOwnerAndFitbitDateAndCreatedAt")
FOOD_VIEW: Final = ("userFood", "byOwnerAndDateEatenAndCreatedAt")

# models/couchbase/weight.js Weight.fetch, parameterized. frame's id filter is
# applied to the rows of both statements (..shared.sync_rev).
N1QL_WEIGHTS: Final = (
    'SELECT meta().id, * FROM {keyspace} WHERE type="Weight" AND owner=$owner'
    " AND createdAt >= $start AND createdAt <= $end ORDER BY createdAt"
)
# models/couchbase/fitbit-weight.js FitbitWeight.fetch, parameterized.
N1QL_FITBIT_WEIGHTS: Final = (
    'SELECT meta().id, * FROM {keyspace} WHERE type="FitbitWeight" AND owner=$owner'
    " AND fitbitDate >= $startDate AND fitbitDate <= $endDate ORDER BY fitbitDate, createdAt"
)

_KG_TO_POUNDS: Final = 2.2046


class _Step(Exception):
    """A failed read, carrying the step name for the compat_error line."""

    def __init__(self, step: str, exc: BaseException) -> None:
        super().__init__(step)
        self.step = step
        self.exc = exc


# --------------------------------------------------------------------------- #
# JavaScript values
# --------------------------------------------------------------------------- #


def _js_to_string(value: Any) -> str:
    if value is MISSING:
        return "undefined"
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return "NaN"
        if isinstance(value, float) and math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return js_string(value)
    if isinstance(value, list):
        return ",".join("" if v is None or v is MISSING else _js_to_string(v) for v in value)
    return "[object Object]"


def _js_to_number(value: Any) -> int | float:
    if value is MISSING:
        return math.nan
    if value is None or value is False:
        return 0
    if value is True:
        return 1
    if isinstance(value, (int, float)):
        return value
    text = _js_to_string(value).strip()
    if text == "":
        return 0
    if text in ("Infinity", "+Infinity"):
        return math.inf
    if text == "-Infinity":
        return -math.inf
    if text.lower().startswith(("0x", "0o", "0b")):
        try:
            return int(text, 0)
        except ValueError:
            return math.nan
    # Python's float() also reads "inf", "nan" and "1_0"; Number() does not.
    if "_" in text or any(c.isalpha() and c not in "eE" for c in text):
        return math.nan
    try:
        return float(text)
    except ValueError:
        return math.nan


def js_add(left: Any, right: Any) -> Any:
    """JavaScript's ``left + right`` for JSON values (``MISSING`` = undefined)."""
    lprim = _js_to_string(left) if isinstance(left, (dict, list)) else left
    rprim = _js_to_string(right) if isinstance(right, (dict, list)) else right
    if isinstance(lprim, str) or isinstance(rprim, str):
        return _js_to_string(lprim) + _js_to_string(rprim)
    return _js_to_number(lprim) + _js_to_number(rprim)


def _prop(value: Any, key: str) -> Any:
    """``value[key]``: ``TypeError`` on null, ``undefined`` when absent."""
    if value is None:
        raise TypeError(f"Cannot read properties of null (reading '{key}')")
    if isinstance(value, dict):
        return value.get(key, MISSING)
    return MISSING


# --------------------------------------------------------------------------- #
# Moment in the process's zone
# --------------------------------------------------------------------------- #


def frame_zone() -> tzinfo:
    """The zone Moment uses: ``TZ`` when it names a zone, else the system's.

    Node falls back to UTC for a ``TZ`` it cannot read; so does this.
    """
    name = os.environ.get("TZ", "").lstrip(":")
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            return UTC
    local = datetime.now().astimezone().tzinfo
    return local if local is not None else UTC


def _unix(moment: datetime) -> int:
    """``moment.unix()``: whole seconds, floored."""
    return math.floor(moment.timestamp())


def week_windows(start: int | float, zone: tzinfo) -> list[tuple[int, int, str, str]]:
    """``(s, e, local date of s, local date of e)`` for the seven days."""
    ms = math.trunc(start * 1000)
    first = datetime.fromtimestamp(ms / 1000, zone).date()
    windows: list[tuple[int, int, str, str]] = []
    for offset in range(7):
        day: date = first + timedelta(days=offset)
        begin = datetime.combine(day, time(0, 0), zone)
        end = datetime.combine(day, time(23, 59, 59, 999000), zone)
        s, e = _unix(begin), _unix(end)
        windows.append((s, e, _local_date(s, zone), _local_date(e, zone)))
    return windows


def _local_date(unix: int, zone: tzinfo) -> str:
    """``moment.unix(t).format('YYYY-MM-DD')``."""
    return datetime.fromtimestamp(unix, zone).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- #
# Reads
# --------------------------------------------------------------------------- #


def _view(bucket: Any, view: tuple[str, str], options: ViewOptions) -> list[Any]:
    step = "/".join(view)
    try:
        return list(bucket.view_query(view[0], view[1], options).rows())
    except Exception as exc:
        raise _Step(step, exc) from exc


def _n1ql(cluster: Any, name: str, statement: str, keyspace: str, params: dict[str, Any]) -> list[Any]:
    text = statement.replace("{keyspace}", f"`{keyspace}`")
    try:
        result = cluster.query(text, QueryOptions(named_parameters=params))
        return list(result.rows())
    except Exception as exc:
        raise _Step(name, exc) from exc


def _ymd(doc: dict[str, Any]) -> Any:
    """``Weight.ymd``: the UTC date of ``createdAt + createdAtTzOffset``."""
    created, offset = doc.get("createdAt"), doc.get("createdAtTzOffset")
    if not _is_js_number(created) or not _is_js_number(offset):
        return MISSING
    ms = math.trunc((created + offset) * 1000)
    return (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=ms)).strftime("%Y-%m-%d")


def _is_js_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _weights(cluster: Any, keyspace: str, owner: str, window: tuple[int, int, str, str]) -> list[dict[str, Any]]:
    s, e, s_date, e_date = window
    manual: list[dict[str, Any]] = []
    manual_params = {"owner": owner, "start": s, "end": e}
    for row in without_rev_copies(_n1ql(cluster, "N1QL_WEIGHTS", N1QL_WEIGHTS, keyspace, manual_params)):
        inner = row.get(keyspace) if isinstance(row, dict) else None
        if inner:
            obj = dict(inner)
            if "id" in row:
                obj["id"] = row["id"]
            obj["date"] = _ymd(obj)
            obj["weightType"] = "Manual"
        else:
            obj = dict(row)
        manual.append(obj)
    fitbit: list[dict[str, Any]] = []
    params = {"owner": owner, "startDate": s_date, "endDate": e_date}
    for row in without_rev_copies(_n1ql(cluster, "N1QL_FITBIT_WEIGHTS", N1QL_FITBIT_WEIGHTS, keyspace, params)):
        data = dict(row.get(keyspace) or row)
        if "id" in row:
            data["id"] = row["id"]
        weight = data.get("weight", MISSING)
        data["weight"] = _js_to_number(weight) * _KG_TO_POUNDS
        data["weightType"] = "Aria"
        fitbit.append(data)
    return _by_day(manual + fitbit)


def _date_value(value: Any) -> float:
    """``typeof d === 'string' ? new Date(d).getTime() : d`` (sort key)."""
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return math.nan
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.timestamp() * 1000
    return value if _is_js_number(value) else math.nan


def _by_day(weights: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``fetchWeightByDay``: sort, then the latest ``createdAt`` per date."""

    def key(w: dict[str, Any]) -> tuple[float, float]:
        created = w.get("createdAt")
        return (_date_value(w.get("date", MISSING)), created if _is_js_number(created) else math.nan)

    ordered = sorted(weights, key=key)
    by_date: dict[str, dict[str, Any]] = {}
    for weight in ordered:
        day = _js_to_string(weight.get("date", MISSING))
        current = by_date.get(day)
        created = weight.get("createdAt")
        if current is None:
            by_date[day] = weight
        else:
            held = current.get("createdAt")
            if _is_js_number(created) and _is_js_number(held) and created > held:
                by_date[day] = weight
    return list(by_date.values())


def _day(deps: CompatDeps, owner: str, window: tuple[int, int, str, str], keyspace: str) -> dict[str, Any]:
    s, e, s_date, e_date = window
    manual: Any = 0
    rows = _view(deps.bucket, PA_VIEW, ViewOptions(startkey=[owner, s, 0], endkey=[owner, e, 99999999999], inclusive_end=True))
    for row in rows:
        value = row.value
        if not isinstance(value, (dict, list)):
            raise _Step("/".join(PA_VIEW), TypeError("value is not an object"))
        manual = js_add(manual, _prop(value, "mvpa"))
    fitbit: Any = 0
    rows = _view(
        deps.bucket,
        FITBIT_VIEW,
        ViewOptions(startkey=[owner, s_date, 0], endkey=[owner, e_date, 99999999999], inclusive_end=True, group_level=2),
    )
    for row in rows:
        try:
            mvpa = _prop(row.value, "mvpa")
        except TypeError as exc:
            raise _Step("/".join(FITBIT_VIEW), exc) from exc
        if mvpa is not MISSING:
            fitbit = js_add(fitbit, mvpa)
    calories: Any = 0
    fats: Any = 0
    rows = _view(deps.bucket, FOOD_VIEW, ViewOptions(startkey=[owner, s, 0], endkey=[owner, e, 9999999999999], inclusive_end=True))
    for row in rows:
        try:
            calories = js_add(calories, _prop(row.value, "calories"))
            fats = js_add(fats, _prop(row.value, "fat"))
        except TypeError as exc:
            raise _Step("/".join(FOOD_VIEW), exc) from exc
    weight: Any = 0
    weight_type: Any = "Unknown"
    weights = _weights(deps.cluster, keyspace, owner, window)
    if len(weights) == 1:
        weight = weights[0].get("weight", MISSING)
        weight_type = weights[0].get("weightType", MISSING)
    return {
        "activity": js_add(fitbit, manual),
        "calories": calories,
        "fat": fats,
        "date": s,
        "weight": weight,
        "weightType": weight_type,
    }


def _summary(deps: CompatDeps, query: dict[str, Any], zone_of: Callable[[], tzinfo]) -> Response:
    owner, start = query["owner"], query["start"]
    try:
        windows = week_windows(start, zone_of())
    except (OverflowError, OSError, ValueError) as exc:
        log_compat_error(route=PATH, step="window", exc=exc)
        return internal()
    keyspace = getattr(deps.bucket, "name", "")
    days: list[dict[str, Any]] = []
    try:
        for window in windows:
            days.append(_day(deps, owner, window, keyspace))
    except _Step as failed:
        log_compat_error(route=PATH, step=failed.step, exc=failed.exc)
        return internal()
    except Exception as exc:
        log_compat_error(route=PATH, step="merge", exc=exc)
        return internal()
    # JSON.stringify omits undefined properties.
    body = [{k: v for k, v in day.items() if v is not MISSING} for day in days]
    try:
        return JsJSONResponse(body)
    except Exception as exc:
        log_compat_error(route=PATH, step="render", exc=exc)
        return internal()


async def get_summary(
    _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    query: Annotated[dict[str, Any], Depends(query_dependency(QUERY))],
    _group: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    deps: Annotated[CompatDeps, Depends(get_compat_deps)],
) -> Response:
    return await run_in_threadpool(_summary, deps, query, frame_zone)
