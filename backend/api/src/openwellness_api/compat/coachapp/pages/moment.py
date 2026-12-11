"""The Moment 2.30 (``en`` locale) behavior frame's pages rely on (11-12).

frame's ``api`` pins ``moment ^2.30.1``. The pages build Moments four ways
and format them with ``format(fmt)``:

* ``Moment.unix(s)`` (:func:`from_unix`): ``moment(s * 1000)`` in the
  process's zone (``TZ``, :func:`..summary.frame_zone`); ``.utc()`` switches
  to UTC (``utc=True``). A Date holds whole milliseconds, truncated.
* ``Moment(x)`` (:func:`from_value`): a number is milliseconds; an ISO
  string is parsed (a date or a time without an offset is local); a
  datetime stands for a Moment already built.
* ``Moment.utc(text, 'YYYY-MM-DD_HH:mm:ss')`` (:func:`parse_utc_ymdhms`):
  Moment's forgiving parse takes the first run of 1-4 digits as the year and
  each next run of 1-2 digits as the following field, skipping anything in
  between, so ``2022-02-13T23:40:47.000`` reads as 23:40:47 UTC.
* ``Moment(m).add(n, 'days')`` (:func:`add_days`): same wall-clock time
  ``n`` days later in the Moment's own zone.

An invalid Moment is ``None`` here and formats as ``Invalid date``.

:func:`format_moment` reproduces ``format``: long-date tokens (``LT``,
``L``...) expand first, ``[...]`` is literal, and each token in Moment's
token pattern prints its field; any other character prints as itself. Moment
tokens with no port here (week-year, ISO week, quarter, era) raise
``ValueError`` rather than print a wrong value.

Not reproduced: Moment's fallback to ``new Date(string)`` for a non-ISO
string (here invalid), and the ``Moment.utc`` parse of fields beyond
seconds.
"""

from __future__ import annotations

import functools
import math
import re
import zoneinfo
from datetime import UTC, datetime, time, timedelta, tzinfo
from typing import Any, Final

from ...shared.joi import MISSING
from ..summary import frame_zone

__all__ = [
    "INVALID_DATE",
    "add_days",
    "diff_days",
    "end_of_day",
    "end_of_isoweek",
    "format_moment",
    "from_unix",
    "from_value",
    "in_zone",
    "js_to_number",
    "parse_utc_ymdhms",
    "start_of_day",
    "start_of_isoweek",
    "start_of_week",
    "to_utc",
    "tz_parse",
    "unix",
    "value_of",
    "zone_named",
]

INVALID_DATE: Final = "Invalid date"
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
# ECMAScript's time value range, in milliseconds.
_MAX_MS: Final = 8.64e15

_MONTHS: Final = (
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
)
_DAYS: Final = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")

# moment/src/lib/locale/en.js longDateFormat, and the lowercase forms
# moment derives by stripping leading zeros and shortening names.
_LONG: Final[dict[str, str]] = {
    "LTS": "h:mm:ss A",
    "LT": "h:mm A",
    "L": "MM/DD/YYYY",
    "LL": "MMMM D, YYYY",
    "LLL": "MMMM D, YYYY h:mm A",
    "LLLL": "dddd, MMMM D, YYYY h:mm A",
    "l": "M/D/YYYY",
    "ll": "MMM D, YYYY",
    "lll": "MMM D, YYYY h:mm A",
    "llll": "ddd, MMM D, YYYY h:mm A",
}
_LONG_RX: Final = re.compile(r"(\[[^\[]*\])|(\\)?(LTS|LT|LL?L?L?|l{1,4})")

# moment/src/lib/format/format.js formattingTokens.
_TOKEN_RX: Final = re.compile(
    r"(\[[^\[]*\])|(\\)?([Hh]mm(?:ss)?|Mo|MM?M?M?|Do|DDDo|DD?D?D?|ddd?d?|do?|w[o|w]?"
    r"|W[o|W]?|Qo?|N{1,5}|YYYYYY|YYYYY|YYYY|YY|y{2,4}|yo?|gg(?:ggg?)?|GG(?:GGG?)?|e|E"
    r"|a|A|hh?|HH?|kk?|mm?|ss?|S{1,9}|x|X|zz?|ZZ?|.)",
    re.DOTALL,
)
_NOT_PORTED: Final = re.compile(r"^(w[o|w]?|W[o|W]?|Qo?|N{1,5}|y{2,4}|yo?|gg(ggg?)?|GG(GGG?)?|e|E|zz?)$")

_JS_WS: Final = " \t\n\v\f\r                 　﻿"
_DEC_RX: Final = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")


def js_to_number(value: Any) -> float:
    """JavaScript ``Number(value)`` for the values a page reads."""
    if value is MISSING:
        return math.nan
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip(_JS_WS)
        if text == "":
            return 0.0
        if text in ("Infinity", "+Infinity"):
            return math.inf
        if text == "-Infinity":
            return -math.inf
        for prefix, base in (("0x", 16), ("0o", 8), ("0b", 2)):
            if text[:2].lower() == prefix:
                try:
                    return float(int(text[2:], base))
                except ValueError:
                    return math.nan
        if _DEC_RX.match(text):
            return float(text)
        return math.nan
    if isinstance(value, list):
        if not value:
            return 0.0
        if len(value) == 1:
            return js_to_number("" if value[0] is None else value[0])
    return math.nan


def _from_ms(ms: float, zone: tzinfo) -> datetime | None:
    if not math.isfinite(ms) or abs(ms) > _MAX_MS:
        return None
    return (_EPOCH + timedelta(milliseconds=math.trunc(ms))).astimezone(zone)


def from_unix(seconds: Any, *, utc: bool = False) -> datetime | None:
    """``Moment.unix(seconds)`` (local, or ``.utc()``); ``None`` if invalid."""
    return _from_ms(js_to_number(seconds) * 1000, UTC if utc else frame_zone())


def from_value(value: Any) -> datetime | None:
    """``Moment(value)`` for a number, an ISO string or a built Moment."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _from_ms(float(value), frame_zone())
    if value is MISSING:
        # Moment(undefined) is now.
        return datetime.now(frame_zone())
    if isinstance(value, str):
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=frame_zone())
        return parsed.astimezone(frame_zone())
    return None


_YEAR_RX: Final = re.compile(r"\d{1,4}")
_PART_RX: Final = re.compile(r"\d\d?")


def parse_utc_ymdhms(text: Any) -> datetime | None:
    """``Moment.utc(text, 'YYYY-MM-DD_HH:mm:ss')`` (forgiving); ``None`` if invalid."""
    if not isinstance(text, str):
        return None
    match = _YEAR_RX.search(text)
    if match is None:
        return None
    parts = [int(match.group())]
    rest = text[match.end():]
    for _ in range(5):
        found = _PART_RX.search(rest)
        if found is None:
            break
        parts.append(int(found.group()))
        rest = rest[found.end():]
    year, month, day, hour, minute, second = (parts + [1, 1, 0, 0, 0][len(parts) - 1:])[:6]
    try:
        return datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    except ValueError:
        return None


def add_days(moment: datetime, days: int) -> datetime:
    """``moment.add(days, 'days')``: same wall-clock time in the Moment's zone."""
    zone = moment.tzinfo
    naive = moment.replace(tzinfo=None) + timedelta(days=days)
    return naive.replace(tzinfo=zone)


def _local_midnight(moment: datetime, days: int) -> datetime:
    """``new Date(y, m, d + days)``: local midnight ``days`` after the Moment's date."""
    day = moment.date() + timedelta(days=days)
    return datetime.combine(day, time(0, 0), moment.tzinfo)


def start_of_isoweek(moment: datetime) -> datetime:
    """``moment.startOf('isoWeek')``: the Monday's local midnight."""
    return _local_midnight(moment, 1 - moment.isoweekday())


def end_of_isoweek(moment: datetime) -> datetime:
    """``moment.endOf('isoWeek')``: the next Monday's local midnight, less 1 ms."""
    zone = moment.tzinfo
    following = _local_midnight(moment, 8 - moment.isoweekday())
    return (following.astimezone(UTC) - timedelta(milliseconds=1)).astimezone(zone)


def unix(moment: datetime) -> int:
    """``moment.unix()``: whole seconds, floored."""
    return math.floor((moment - _EPOCH) / timedelta(seconds=1))


def value_of(moment: datetime) -> int:
    """``moment.valueOf()``: whole milliseconds since the epoch."""
    return (moment - _EPOCH) // timedelta(milliseconds=1)


def start_of_day(moment: datetime) -> datetime:
    """``moment.startOf('day')``: the date's midnight on the Moment's own wall clock (11-14)."""
    return datetime.combine(moment.date(), time(0, 0), moment.tzinfo)


def end_of_day(moment: datetime) -> datetime:
    """``moment.endOf('day')``: 23:59:59.999 on the Moment's own wall clock (11-14)."""
    return datetime.combine(moment.date(), time(23, 59, 59, 999000), moment.tzinfo)


def start_of_week(moment: datetime) -> datetime:
    """``moment.startOf('week')``: the ``en`` locale's week starts on Sunday (11-14)."""
    return _local_midnight(moment, -(moment.isoweekday() % 7))


def to_utc(moment: datetime) -> datetime:
    """``moment.utc()``: the same instant on UTC's wall clock (11-14)."""
    return moment.astimezone(UTC)


@functools.cache
def _zone_names() -> dict[str, str]:
    return {name.lower(): name for name in zoneinfo.available_timezones()}


def zone_named(name: Any) -> tzinfo | None:
    """moment-timezone's ``getZone(name)``: case-insensitive, ``None`` when it has no data (11-14).

    A name that is not a string throws (``Time zone name must be a
    string``), as ``moment.tz``/``fn.tz`` do in moment-timezone 0.5.
    """
    if not isinstance(name, str):
        raise TypeError("Time zone name must be a string")
    key = _zone_names().get(name.lower())
    if key is None:
        return None
    try:
        return zoneinfo.ZoneInfo(key)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return None


def in_zone(moment: datetime | None, name: Any) -> datetime | None:
    """``Moment(m).tz(name)``: the same instant on the zone's wall clock (11-14).

    With no data for the zone moment-timezone logs an error and leaves the
    Moment as it was.
    """
    zone = zone_named(name)
    if moment is None or zone is None:
        return moment
    return moment.astimezone(zone)


def tz_parse(value: Any, name: Any) -> datetime | None:
    """``Moment.tz(value, name)`` (moment-timezone 0.5) (11-14).

    ``moment.utc(value)``, then, for a value without an offset, its wall
    time is read in the zone; then ``.tz(name)``. A built Moment keeps its
    instant. With no data for the zone the result stays in UTC.
    """
    zone = zone_named(name)
    target = zone if zone is not None else UTC
    if isinstance(value, datetime):
        return value.astimezone(target)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=target)
        return parsed.astimezone(target)
    moment = from_value(value)
    return None if moment is None else moment.astimezone(target)


def diff_days(moment: datetime, other: datetime) -> int:
    """``moment.diff(other, 'days')``: the wall-clock difference, truncated.

    Moment subtracts the instants and corrects for the two UTC offsets
    (``zoneDelta``), then truncates toward zero.
    """
    wall = moment.replace(tzinfo=None) - other.astimezone(moment.tzinfo).replace(tzinfo=None)
    return math.trunc(wall / timedelta(days=1))


def _ordinal(number: int) -> str:
    """en locale ``ordinal`` (moment/src/lib/locale/en.js)."""
    b = number % 10
    if (number % 100) // 10 == 1:
        suffix = "th"
    elif b == 1:
        suffix = "st"
    elif b == 2:
        suffix = "nd"
    elif b == 3:
        suffix = "rd"
    else:
        suffix = "th"
    return f"{number}{suffix}"


def _expand(fmt: str) -> str:
    def repl(match: re.Match[str]) -> str:
        if match.group(1) is not None or match.group(2) is not None:
            return match.group(0)
        return _LONG[match.group(3)]

    for _ in range(5):
        expanded = _LONG_RX.sub(repl, fmt)
        if expanded == fmt:
            break
        fmt = expanded
    return fmt


def _offset(moment: datetime, sep: str) -> str:
    delta = moment.utcoffset() or timedelta(0)
    minutes = int(delta.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    minutes = abs(minutes)
    return f"{sign}{minutes // 60:02d}{sep}{minutes % 60:02d}"


def _token(moment: datetime, token: str) -> str:
    year = moment.year
    hour12 = moment.hour % 12 or 12
    weekday = (moment.weekday() + 1) % 7  # Sunday = 0
    day_of_year = moment.timetuple().tm_yday
    ms = moment.microsecond // 1000
    values: dict[str, str] = {
        "YYYYYY": f"{'-' if year < 0 else '+'}{abs(year):06d}",
        "YYYYY": f"{year:05d}",
        "YYYY": f"{year:04d}" if year <= 9999 else f"+{year}",
        "YY": f"{year % 100:02d}",
        "M": str(moment.month),
        "Mo": _ordinal(moment.month),
        "MM": f"{moment.month:02d}",
        "MMM": _MONTHS[moment.month - 1][:3],
        "MMMM": _MONTHS[moment.month - 1],
        "D": str(moment.day),
        "Do": _ordinal(moment.day),
        "DD": f"{moment.day:02d}",
        "DDD": str(day_of_year),
        "DDDo": _ordinal(day_of_year),
        "DDDD": f"{day_of_year:03d}",
        "d": str(weekday),
        "do": _ordinal(weekday),
        "dd": _DAYS[weekday][:2],
        "ddd": _DAYS[weekday][:3],
        "dddd": _DAYS[weekday],
        "H": str(moment.hour),
        "HH": f"{moment.hour:02d}",
        "h": str(hour12),
        "hh": f"{hour12:02d}",
        "k": str(moment.hour or 24),
        "kk": f"{moment.hour or 24:02d}",
        "m": str(moment.minute),
        "mm": f"{moment.minute:02d}",
        "s": str(moment.second),
        "ss": f"{moment.second:02d}",
        "hmm": f"{hour12}{moment.minute:02d}",
        "hmmss": f"{hour12}{moment.minute:02d}{moment.second:02d}",
        "Hmm": f"{moment.hour}{moment.minute:02d}",
        "Hmmss": f"{moment.hour}{moment.minute:02d}{moment.second:02d}",
        "a": "pm" if moment.hour >= 12 else "am",
        "A": "PM" if moment.hour >= 12 else "AM",
        "X": str(int((moment - _EPOCH).total_seconds() // 1)),
        "x": str(int((moment - _EPOCH) // timedelta(milliseconds=1))),
        "Z": _offset(moment, ":"),
        "ZZ": _offset(moment, ""),
    }
    if token in values:
        return values[token]
    if re.fullmatch(r"S{1,9}", token):
        return f"{ms:03d}".ljust(len(token), "0")[: len(token)]
    if _NOT_PORTED.match(token):
        raise ValueError(f"Moment token not ported: {token}")
    return token


def format_moment(moment: datetime | None, fmt: str) -> str:
    """``moment.format(fmt)`` in the Moment's own zone (en locale)."""
    if moment is None:
        return INVALID_DATE
    out: list[str] = []
    for match in _TOKEN_RX.finditer(_expand(fmt)):
        bracketed, escaped, token = match.group(1), match.group(2), match.group(3)
        if bracketed is not None:
            out.append(bracketed[1:-1])
        elif escaped is not None:
            out.append(token)
        else:
            out.append(_token(moment, token))
    return "".join(out)
