"""fitToThriveMind: frame's FIT TO THRIVE MIND study page controller (D-26 slot 2, 11-15).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/fitToThriveMind/``:

* ``fitToThriveMindPageController.js`` (17 lines): namespace
  ``fitToThriveMind``, relHref ``/rels/fitToThriveMind/rel``,
  :class:`FitToThriveMindPageData` and :class:`FitToThriveMindPageView`;
* ``fitToThriveMindPageData.js`` (911 lines): the constructor (22-63), the
  getters and helpers (65-327), the per-page fetches (333-677), the reads
  (684-839) and ``fetchInputs``/``_validateInputFor``/``fetchFor``
  (841-908);
* ``fitToThriveMindPageView.js`` (781 lines): one generator per page id and
  the ``DailyControl`` tabs (Summary, Activity, Buddy, Pamind, Mind).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``,
``dailyActivity``, ``dailyBuddy``, ``info``, ``participants``,
``dailyMind``, ``dailyPamind``, ``ecoach``, ``notifications``.

Dates. ``startDate`` is ``Moment(input.startDate)`` and ``endDate`` is
``Moment(input.endDate).endOf('day')``, aware datetimes on their own wall
clock (:mod:`..moment`).

Conditions. fitToThriveMind overrides ``fetchConditions`` (833-839): it reads
``Condition.fetchForParticipant(owner)`` (:data:`N1QL_CONDITIONS_FOR_PARTICIPANT`,
every condition, ``createdAt`` descending), not the base weekly view, and
never reads ``settings.startDate``. ``latestCondition`` (65-70) is the LAST
row's ``spring`` body: the earliest-created condition. Kept as frame has it.

frame starts each page's reads together (``Promise.all``) and the rows' reads
alongside the parent's; here they run in code order, so the step a failure
names is the first failing read in that order. Every read only reads.

fitToThriveMind's own reads, each a D-11 constant with every value frame
concatenates bound as a named parameter (11-16's optToMove and 11-23's wells
import them from here, never redefine them):

* :data:`N1QL_CONDITIONS_FOR_PARTICIPANT`: ``Condition.fetchForParticipant(owner,
  start = 0, end = 99999999999)`` (``couchbase/condition.js`` 46-50 over
  ``queryAll`` 288-304): :func:`conditions_for_participant`, the raw ``SELECT
  *`` rows (``{spring: body, id, _rev}``).
* :data:`N1QL_LAST_POST`: ``Post.fetchLastPost(cbAdmin, owner, channel)``
  (``couchbase/post.js`` 90-109): :func:`last_post`, ``new Post(...)`` per
  row.
* :data:`N1QL_LAST_POST_IN_CONVO`: ``Post.fetchLastPostInConvo(cbAdmin,
  owner, channel, convoid)`` (``post.js`` 116-136): :func:`last_post_in_convo`.
* :data:`N1QL_CONVERSATIONS`: ``Conversation.fetch(cbAdmin, channel)``
  (``couchbase/conversation.js`` 34-50): :func:`conversations_for_channel`,
  ``new Conversation(...)`` per row.

frame reads the posts, the buddy's group and the conditions through its own
``new CouchbaseAdmin()``, the same bucket as ``cbAdmin``; here every read
goes through ``cb_admin``. frame names the bucket ``spring`` in the heart
record and condition getters (``record.spring...``, ``.spring``); every
host's keyspace is ``spring``, so those getters read that literal name.

Not ported (no page id calls them): ``fetchUnreadParticipants`` (694-698,
``Post.fetchParticipantsWithUnreadPosts``), ``fetchPostsAndMetaPostsForConversation``
(713-718), ``_fetchNotificationRow`` (595-607), ``fetchParticipantbyid``
(613-616) and the PageView's two buttons (659-673).

Child rows. The participants and notifications rows (339-347, 554-563) are
built from ``{}`` plus the dates and owner, so frame's row has no
``cbAdmin``; none of the row's reads uses it. Here the row carries the
parent's ``cb_admin``, which the ported readers take as their dependencies.
The weekly, daily summary and activity chart rows copy ``fetchInputs()``.
Each row is built as ``type(self)(...)``: frame's optToMove copy of this file
builds ``new optToMovePageData(...)`` rows, so :mod:`.slot3_a`'s subclass
gets rows of its own class.
"""

from __future__ import annotations

import math
from typing import Any, ClassVar, Final

from ....shared.deps import CompatDeps
from ....shared.joi import MISSING
from ...summary import js_add
from ..components import Paging, Table, TableHeader, TableRow, js_truthy
from ..controller import PageController
from ..couch import js_string_key, n1ql_rows
from ..link import Link
from ..model_views import _base_object
from ..moment import (
    add_days,
    end_of_day,
    end_of_isoweek,
    format_moment,
    from_unix,
    from_value,
    start_of_day,
    start_of_isoweek,
    value_of,
)
from ..page_data import PageData, js_prop, to_fixed
from ..page_view import PageView
from . import (
    OBJECT_PROTOTYPE_KEYS,
    PageInputError,
    call_page_method,
    daily_controls,
    js_div,
    js_list,
    js_number,
    js_round,
    js_strict_eq,
    moment_input,
    page_method,
)

__all__ = [
    "FITTOTHRIVEMIND_KEY",
    "N1QL_CONDITIONS_FOR_PARTICIPANT",
    "N1QL_CONVERSATIONS",
    "N1QL_LAST_POST",
    "N1QL_LAST_POST_IN_CONVO",
    "FitToThriveMindPageController",
    "FitToThriveMindPageData",
    "FitToThriveMindPageView",
    "conditions_for_participant",
    "conversations_for_channel",
    "js_loose_eq",
    "last_post",
    "last_post_in_convo",
]

FITTOTHRIVEMIND_KEY: Final = "fitToThriveMind"

# condition.js Condition.queryAll (288-304), parameterized.
N1QL_CONDITIONS_FOR_PARTICIPANT: Final = (
    "SELECT *, META().id, META().xattrs._sync.rev AS _rev FROM {keyspace}"
    " USE KEYS (SELECT RAW META().id FROM {keyspace}"
    ' WHERE type="Condition" AND owner=$owner AND META().id NOT LIKE "_sync:rev%"'
    " AND createdAt >= $start AND createdAt <= $end ORDER BY createdAt DESC)"
)
# post.js Post.fetchLastPost (90-109), parameterized.
N1QL_LAST_POST: Final = (
    "SELECT {keyspace}.*, meta().id, meta().xattrs._sync.rev as _rev FROM {keyspace}"
    " USE KEYS (SELECT RAW meta().id FROM {keyspace} WHERE type='Post'"
    " AND owner=$owner AND $channel IN channels) ORDER BY createdAt DESC LIMIT 1"
)
# post.js Post.fetchLastPostInConvo (116-136), parameterized.
N1QL_LAST_POST_IN_CONVO: Final = (
    "SELECT {keyspace}.*, meta().id, meta().xattrs._sync.rev as _rev FROM {keyspace}"
    " USE KEYS (SELECT RAW meta().id FROM {keyspace} WHERE type='Post'"
    " AND owner=$owner AND $channel IN channels AND conversationId=$conversationId)"
    " ORDER BY createdAt DESC LIMIT 1"
)
# conversation.js Conversation.fetch (34-50), parameterized.
N1QL_CONVERSATIONS: Final = (
    "SELECT {keyspace}.*, meta().id, meta().xattrs._sync.rev as _rev FROM {keyspace}"
    " USE KEYS (SELECT RAW meta().id FROM {keyspace} WHERE type='Conversation'"
    " AND ANY c in channels SATISFIES c IN [$channel] END) ORDER BY kind, createdAt"
)

# condition.js fetchForParticipant's defaults (46).
_CONDITIONS_START: Final = 0
_CONDITIONS_END: Final = 99999999999
# The keyspace frame names in its getters (``record.spring``, ``.spring``).
_SPRING: Final = "spring"
_ONE_WEEK_MS: Final = 1000 * 60 * 60 * 24 * 7

# ``key in new Map()``: Map.prototype's names and Object.prototype's.
_MAP_PROTOTYPE_KEYS: Final = OBJECT_PROTOTYPE_KEYS | frozenset(
    {"get", "set", "has", "delete", "clear", "entries", "forEach", "keys", "values", "size"}
)
# fitToThriveMindPageView.js 707-726: DailyControl.types, in orderedTypes order.
_SUMMARY: Final = "Summary"
_ACTIVITY: Final = "Activity"
_BUDDY: Final = "Buddy"
_PAMIND: Final = "Pamind"
_MIND: Final = "Mind"


def _nullish(value: Any) -> bool:
    """JavaScript's ``value == null``: ``null`` or ``undefined``."""
    return value is None or value is MISSING


def js_loose_eq(left: Any, right: Any) -> bool:
    """JavaScript's ``left == right`` for page values.

    ``null`` and ``undefined`` equal each other only; a boolean becomes a
    number; a number and a string compare as numbers; an object (dict or
    list) against a primitive compares its string form; two objects by
    identity.
    """
    if _nullish(left) or _nullish(right):
        return _nullish(left) and _nullish(right)
    if isinstance(left, bool):
        return js_loose_eq(1 if left else 0, right)
    if isinstance(right, bool):
        return js_loose_eq(left, 1 if right else 0)
    left_object = isinstance(left, (dict, list))
    right_object = isinstance(right, (dict, list))
    if left_object and right_object:
        return left is right
    if left_object:
        return js_loose_eq(js_add("", left), right)
    if right_object:
        return js_loose_eq(left, js_add("", right))
    if isinstance(left, str) and isinstance(right, str):
        return left == right
    if isinstance(left, (int, float)) or isinstance(right, (int, float)):
        return js_number(left) == js_number(right)
    return left is right


def conditions_for_participant(
    deps: CompatDeps, owner: Any, start: Any = _CONDITIONS_START, end: Any = _CONDITIONS_END
) -> list[Any]:
    """``Condition.fetchForParticipant(owner, start, end)`` (``condition.js`` 46-50): raw rows."""
    params = {"owner": js_string_key(owner), "start": start, "end": end}
    return n1ql_rows(deps, "N1QL_CONDITIONS_FOR_PARTICIPANT", N1QL_CONDITIONS_FOR_PARTICIPANT, params)


def _post_object(deps: CompatDeps, row: Any) -> dict[str, Any]:
    """``new Post(x.owner, x.studyId, x)`` (``post.js`` 20-26)."""
    obj = _base_object(deps, js_prop(row, "owner"), js_prop(row, "studyId"), row)
    obj["channels"] = js_prop(row, "channels")
    attachments = js_prop(row, "attachments")
    obj["attachments"] = attachments if js_truthy(attachments) else []
    subtype = js_prop(row, "subtype")
    obj["subtype"] = subtype if js_truthy(subtype) else None
    obj["type"] = "Post"
    return obj


def last_post(deps: CompatDeps, owner: Any, channel: Any) -> list[dict[str, Any]]:
    """``Post.fetchLastPost(cbAdmin, owner, channel)`` (``post.js`` 90-109): at most one Post."""
    params = {"owner": js_string_key(owner), "channel": js_string_key(channel)}
    rows = n1ql_rows(deps, "N1QL_LAST_POST", N1QL_LAST_POST, params)
    return [_post_object(deps, row) for row in rows]


def last_post_in_convo(deps: CompatDeps, owner: Any, channel: Any, convoid: Any) -> list[dict[str, Any]]:
    """``Post.fetchLastPostInConvo(cbAdmin, owner, channel, convoid)`` (``post.js`` 116-136)."""
    params = {
        "owner": js_string_key(owner),
        "channel": js_string_key(channel),
        "conversationId": js_string_key(convoid),
    }
    rows = n1ql_rows(deps, "N1QL_LAST_POST_IN_CONVO", N1QL_LAST_POST_IN_CONVO, params)
    return [_post_object(deps, row) for row in rows]


def _conversation_object(deps: CompatDeps, row: Any) -> dict[str, Any]:
    """``new Conversation(x.owner, x.studyId, x)`` (``conversation.js`` 21-26)."""
    obj = _base_object(deps, js_prop(row, "owner"), js_prop(row, "studyId"), row)
    obj["channels"] = js_prop(row, "channels")
    obj["kind"] = js_prop(row, "kind")
    obj["type"] = "Conversation"
    return obj


def conversations_for_channel(deps: CompatDeps, channel: Any) -> list[dict[str, Any]]:
    """``Conversation.fetch(cbAdmin, channel)`` (``conversation.js`` 34-50): ``kind, createdAt`` order."""
    params = {"channel": js_string_key(channel)}
    rows = n1ql_rows(deps, "N1QL_CONVERSATIONS", N1QL_CONVERSATIONS, params)
    return [_conversation_object(deps, row) for row in rows]


def _js_iterate(value: Any) -> list[Any]:
    """``for (const x of value)``: an array's items, a string's characters, else ``TypeError``."""
    if isinstance(value, list):
        return list(value)
    if isinstance(value, str):
        return list(value)
    raise TypeError("value is not iterable")


def _participant_id(row: Any) -> Any:
    """``nd?.participant?._id``."""
    participant = row.field("participant")
    if _nullish(participant):
        return MISSING
    return js_prop(participant, "_id")


def _duration_ms(value: Any) -> float:
    """``Moment.duration(value, 'milliseconds')``'s milliseconds.

    moment's ``createDuration`` takes a number or anything whose ``+value``
    is a number; anything else (``undefined``, a word) is an empty duration.
    """
    number = js_number(value)
    return 0.0 if math.isnan(number) else float(number)


def _channel(channeldocid: Any) -> Any:
    """`` `participantGroup:${channeldocid}` ``."""
    return js_add("participantGroup:", channeldocid)


class FitToThriveMindPageData(PageData):
    """``fitToThriveMindPageData`` (``fitToThriveMindPageData.js``)."""

    latest_post: Any
    latest_post_by_convo: Any
    last_weeks_fitbit_records: Any
    last_weeks_fitbit_heart_records: Any
    conversations: Any
    buddy: Any
    items: Any
    pages: Any

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (22-63)."""
        super().__init__(page_input)
        page_input = page_input if page_input is not None else {}
        deps = page_input.get("cbAdmin", MISSING)
        self.data_by_id: dict[str, Any] = {}
        self.page = page_input.get("page", MISSING)
        self.sort = page_input.get("sort", MISSING)
        self.order = page_input.get("order", MISSING)
        self.limit = page_input.get("limit", MISSING)
        self.wave_filter = page_input.get("wave", MISSING)
        self.logged_in_coach_id = page_input.get("loggedInCoachId", MISSING)
        self.assigned_coach_id = page_input.get("assignedCoachId", MISSING)
        self.participant_number = page_input.get("participantNumber", MISSING)
        self.exclude_inactive = page_input.get("excludeInactive", MISSING)
        self.owner = page_input.get("owner", MISSING)
        self.start_date = moment_input(page_input.get("startDate", MISSING), deps)
        end = moment_input(page_input.get("endDate", MISSING), deps)
        self.end_date = None if end is None else end_of_day(end)
        self.weekly_page_id = "weekly"
        self.daily_summary_page_id = "dailySummary"
        self.daily_activity_page_id = "dailyActivity"
        self.daily_buddy_page_id = "dailyBuddy"
        self.daily_mind_page_id = "dailyMind"
        self.daily_pamind_page_id = "dailyPamind"
        self.ecoach_id = "ecoach"
        self.info_page_id = "info"
        self.participants_id = "participants"
        self.notifications_id = "notifications"
        # frame's ``new Map()`` (49): nothing a page fetches ever sets it.
        self.posts: dict[str, Any] = {}
        self.page_ids = {
            self.weekly_page_id: "_fetch_weekly",
            self.daily_summary_page_id: "_fetch_daily_summary",
            self.daily_activity_page_id: "_fetch_daily_activity",
            self.daily_buddy_page_id: "_fetch_daily_buddy_activity",
            self.info_page_id: "_fetch_info",
            self.participants_id: "_fetch_participants",
            self.daily_mind_page_id: "_fetch_mind",
            self.daily_pamind_page_id: "_fetch_pamind",
            self.ecoach_id: "_fetch_ecoach",
            self.notifications_id: "_fetch_notifications",
        }

    # ----------------------------------------------------------------- getters

    @property
    def latest_condition(self) -> Any:
        """``latestCondition`` (65-70): the last row's ``spring``, else ``null``.

        The rows are ``createdAt`` descending, so this is the earliest
        condition. A last row of ``null`` throws ``TypeError``.
        """
        conditions = self.field("conditions")
        if js_truthy(conditions) and isinstance(conditions, list) and len(conditions) > 0:
            return js_prop(conditions[-1], _SPRING)
        return None

    def fetchfitbit_hr_mins(self, type_: Any, user: Any = "participant") -> Any:
        """``fetchfitbitHRmins(type, user)`` (72-98): zone minutes over the heart records.

        ``moderate`` is fat burn, ``vigorous`` cardio plus peak, ``mvpa`` the
        records' ``zoneMinutes``; ``'-'`` for ``null`` records or another
        type. ``user == 'buddy'`` reads the buddy's records.
        """
        if js_loose_eq(user, "buddy"):
            records = js_prop(self.field("buddy"), "fitbitHeartRecords")
        else:
            records = self.field("fitbit_heart_records")
        if records is None:
            return "-"
        total: Any = 0
        if js_strict_eq(type_, "moderate"):
            for record in js_list(records):
                total = js_add(total, js_prop(js_prop(js_prop(record, _SPRING), "fatBurn"), "zoneMinutes"))
            return total
        if js_strict_eq(type_, "vigorous"):
            for record in js_list(records):
                spring = js_prop(record, _SPRING)
                cardio = js_prop(js_prop(spring, "cardio"), "zoneMinutes")
                peak = js_prop(js_prop(spring, "peak"), "zoneMinutes")
                total = js_add(total, js_add(cardio, peak))
            return total
        if js_strict_eq(type_, "mvpa"):
            for record in js_list(records):
                total = js_add(total, js_prop(js_prop(record, _SPRING), "zoneMinutes"))
            return total
        return "-"

    @property
    def weight(self) -> Any:
        """``weight`` (105-111): the last weight's ``weight``, else 0."""
        weights = js_list(self.field("weights"))
        last = weights[-1] if weights else MISSING
        if js_truthy(last):
            return js_prop(last, "weight")
        return 0.0

    @property
    def weight_delta(self) -> Any:
        """``weightDelta`` (117-123): the first condition row's ``weightDelta``, else 0."""
        conditions = self.field("conditions")
        first = js_prop(conditions, "0") if not isinstance(conditions, list) else (conditions[0] if conditions else MISSING)
        if js_truthy(first):
            return js_prop(first, "weightDelta")
        return 0.0

    def condition(self, type_: Any) -> Any:
        """``condition(type)`` (133-149): ``'True'``/``'False'`` for Buddy, eCoach, Mind or PAMind.

        ``'No Condition'`` when the latest condition is ``null``; ``'-'``
        when it is ``undefined`` (a row without ``spring``).
        """
        latest = self.latest_condition
        if js_truthy(latest):
            for wanted, key in (("Buddy", "buddy"), ("eCoach", "eCoach"), ("Mind", "mind"), ("PAMind", "paMind")):
                if js_strict_eq(type_, wanted) and js_truthy(js_prop(latest, key)):
                    return "True"
            return "False"
        if latest is None:
            return "No Condition"
        return "-"

    @property
    def short_condition(self) -> str:
        """``shortCondition`` (151-165)."""
        bd = "Bd " if self.condition("Buddy") == "True" else "- "
        ec = "Ec " if self.condition("eCoach") == "True" else "- "
        md = "Md " if self.condition("Mind") == "True" else "- "
        pa = "Pa" if self.condition("PAMind") == "True" else "-"
        return bd + ec + md + pa

    def calculate_week_number(self) -> Any:
        """``calculateWeekNumber()`` (175-185): ``floor((startDate - settings.startDate) / week) + 1``.

        ``'error'`` when ``settings`` is ``undefined``; ``NaN`` with an
        invalid Moment on either side.
        """
        settings = self.field("settings")
        if settings is MISSING:
            return "error"
        start = from_unix(js_prop(settings, "startDate"), utc=True)
        compare = from_value(self.field("start_date"))
        if start is None or compare is None:
            return math.nan
        return math.floor((value_of(compare) - value_of(start)) / _ONE_WEEK_MS) + 1

    def _latest_key(self, key: str, default: Any) -> Any:
        latest = self.latest_condition
        if js_truthy(latest):
            return js_prop(latest, key)
        return default

    @property
    def wave(self) -> Any:
        """``wave`` (187-193)."""
        return self._latest_key("wave", "-")

    @property
    def buddygroup(self) -> Any:
        """``buddygroup`` (199-205): the latest condition's ``buddy``, else 0."""
        return self._latest_key("buddy", 0)

    @property
    def ecoachgroup(self) -> Any:
        """``ecoachgroup`` (210-216): the latest condition's ``eCoach``, else 0."""
        return self._latest_key("eCoach", 0)

    @property
    def formatted_start_date(self) -> str:
        """``formattedStartDate`` (222-224)."""
        return format_moment(self.field("start_date"), "M/D/YYYY")

    @property
    def last_weeks_fitbit_steps(self) -> Any:
        """``lastWeeksfitbitSteps`` (226-237): last week's Fitbit steps, ``'-'`` for ``null``."""
        records = self.field("last_weeks_fitbit_records")
        if records is None:
            return "-"
        total: Any = 0
        for record in js_list(records):
            total = js_add(total, js_prop(record, "steps"))
        return total

    @property
    def fetch_last_weeks_fitbit_hr_mins(self) -> Any:
        """``fetchLastWeeksfitbitHRmins`` (239-251), a getter: last week's zone minutes."""
        records = self.field("last_weeks_fitbit_heart_records")
        if records is None:
            return "-"
        total: Any = 0
        for record in js_list(records):
            total = js_add(total, js_prop(js_prop(record, _SPRING), "zoneMinutes"))
        return total

    @property
    def last_message_ts(self) -> Any:
        """``lastMessageTs`` (258-263): the latest post's ``createdAt`` as ``ddd MMM Do LT``, else ``'-'``."""
        posts = self.field("latest_post")
        if posts is MISSING:
            return "-"
        first = js_prop(posts, "0") if not isinstance(posts, list) else (posts[0] if posts else MISSING)
        if first is MISSING:
            return "-"
        return format_moment(from_unix(js_prop(first, "createdAt")), "ddd MMM Do LT")

    def last_message_for_convo(self, convoid: Any) -> Any:
        """``lastMessageForConvo(convoid)`` (271-278): the conversation's last post's ``updatedAt``.

        ``latestPostByConvo.get(convoid)``; an empty list is ``'-'``, an
        absent entry throws ``TypeError`` (``post.length`` on ``undefined``).
        """
        by_convo = self.field("latest_post_by_convo")
        if _nullish(by_convo):
            raise TypeError("Cannot read properties of undefined (reading 'get')")
        try:
            posts = by_convo.get(convoid, MISSING)
        except TypeError:  # an object key: no entry (a Map keys objects by identity)
            posts = MISSING
        if js_loose_eq(js_prop(posts, "length"), 0) or _nullish(posts):
            return "-"
        first = posts[0] if isinstance(posts, list) and posts else MISSING
        return format_moment(from_unix(js_prop(first, "updatedAt")), "ddd MMM Do LT")

    def convo_has_unread(self, convoid: Any) -> str:
        """``convoHasUnread(convoid)`` (280-291): ``convoid in this.posts``.

        ``this.posts`` is a ``Map`` nothing sets, so ``in`` finds only the
        names on its prototype chain (``size``, ``get``...), whose
        ``posts.get(name)`` is ``undefined`` and not iterable: ``TypeError``.
        Every other id is ``'-'``.
        """
        if js_string_key(convoid) in _MAP_PROTOTYPE_KEYS:
            raise TypeError("posts is not iterable")
        return "-"

    @property
    def days_logged(self) -> int:
        """``daysLogged`` (301-303)."""
        return len(self.combined_activity)

    def fetch_goal_for(self, metric: Any) -> Any:
        """``fetchGoalFor(metric)`` (305-318): ``'-'`` for every metric."""
        self.latest_goal
        return "-"

    @property
    def percent_goal_complete(self) -> str:
        """``percentGoalComplete`` (320-327): MVPA zone minutes over the goal minutes."""
        goal = self.goal_minutes
        actual = self.fetchfitbit_hr_mins("mvpa")
        if js_strict_eq(goal, -1) or js_number(actual) < 0:
            return "-"
        return to_fixed(js_div(actual, goal) * 100, 0) + " %"

    # ------------------------------------------------------------------- reads

    def fetch_conditions(self) -> Any:
        """``fetchConditions`` (833-839): every condition of the owner, ``createdAt`` descending.

        Reads the settings first only when ``this.settings`` is falsy, and
        never reads ``settings.startDate``.
        """
        if not js_truthy(self.field("settings")):
            self.fetch_user_settings()
        self.conditions = conditions_for_participant(self.cb_admin, self.field("owner"))
        return self.conditions

    def fetch_latest_post(self, channeldocid: Any) -> Any:
        """``fetchLatestPost(channeldocid)`` (703-708): the owner's last post in the group's channel."""
        self.latest_post = last_post(self.cb_admin, self.field("owner"), _channel(channeldocid))
        return self.latest_post

    def fetch_conversations(self, channeldocid: Any) -> Any:
        """``fetchConversations(channeldocid)`` (684-689): the group channel's conversations."""
        self.conversations = conversations_for_channel(self.cb_admin, _channel(channeldocid))
        return self.conversations

    def fetch_latest_post_for_conversation(self, channeldocid: Any, convoid: Any) -> Any:
        """``fetchLatestPostForConversation(channeldocid, convoid)`` (723-733).

        frame's ``Map`` is a dict here, created on the first call and keyed
        by the conversation id.
        """
        if not js_truthy(self.field("latest_post_by_convo")):
            self.latest_post_by_convo = {}
        latest = last_post_in_convo(self.cb_admin, self.field("owner"), _channel(channeldocid), convoid)
        self.latest_post_by_convo[convoid] = latest
        return self.latest_post_by_convo

    def fetch_participant_buddy(self) -> Any:
        """``fetchParticipantBuddy()`` (739-766): the other participant of the buddy group.

        ``null`` without a latest condition, or when its ``buddy`` is 0 or
        ``null`` (``undefined`` reads the document ``'undefined'``), or when
        ``ParticipantGroup.fetchById`` finds no group (each leaves
        ``this.buddy`` unset). The buddy is the LAST id of
        ``participantIds`` that is not ``== owner``; with none,
        ``this.buddy`` is ``null``; else ``Participant.findById(buddyid)``.
        """
        from ..ftmb import participant_group_by_id
        from ..model_mongo import participant_by_id

        latest = self.latest_condition
        if _nullish(latest):
            return None
        group_id = js_prop(latest, "buddy")
        if js_strict_eq(group_id, 0) or group_id is None:
            return None
        group = participant_group_by_id(self.cb_admin, group_id)
        if group is None:
            return None
        buddy_id: Any = None
        owner = self.field("owner")
        for pid in _js_iterate(js_prop(group, "participantIds")):
            if js_loose_eq(pid, owner):
                continue
            buddy_id = pid
        if _nullish(buddy_id):
            self.buddy = None
            return self.buddy
        self.buddy = participant_by_id(self.cb_admin, buddy_id)
        return self.buddy

    def _buddy_user(self, userid: Any) -> Any:
        """A ``userid = this.owner`` default: ``undefined`` takes the owner."""
        return self.field("owner") if userid is MISSING else userid

    def _set_buddy(self, key: str, value: Any) -> Any:
        """``this.buddy.<key> = value`` (``TypeError`` on ``null``/``undefined``)."""
        buddy = self.field("buddy")
        if _nullish(buddy) or not isinstance(buddy, dict):
            raise TypeError(f"Cannot set properties of {buddy!r} (setting '{key}')")
        buddy[key] = value
        return value

    def fetch_buddy_activities(self, userid: Any = MISSING) -> Any:
        """``fetchBuddyActivities(userid)`` (774-779): ``PhysicalActivity.fetchAll`` over unix bounds."""
        from ..model_views import physical_activities_all

        start = self._unix("start_date")
        end = self._unix("end_date")
        rows = physical_activities_all(self.cb_admin, self._buddy_user(userid), start, end)
        return self._set_buddy("activities", rows)

    def fetch_buddy_fitbit_records(self, userid: Any = MISSING) -> Any:
        """``fetchBuddyFitbitRecords(userid)`` (786-791): ``FitbitRecord.fetchBetween`` over local dates."""
        from ..model_views import fitbit_records_between

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        rows = fitbit_records_between(self.cb_admin, self._buddy_user(userid), start, end)
        return self._set_buddy("fitbitRecords", rows)

    def fetch_buddy_fitbit_heart_records(self, userid: Any = MISSING) -> Any:
        """``fetchBuddyFitbitHeartRecords(userid)`` (798-803): ``FitbitHeartRecord.fetchBetween``, raw rows."""
        from ..model_queries import fitbit_heart_records_between

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        rows = fitbit_heart_records_between(self.cb_admin, self._buddy_user(userid), start, end)
        return self._set_buddy("fitbitHeartRecords", rows)

    def _last_week_dates(self) -> tuple[str, str]:
        """``startDate.clone().subtract(1, 'week')`` and the end's, as ``YYYY-MM-DD``."""
        start = self._moment("start_date")
        end = self._moment("end_date")
        return (
            format_moment(None if start is None else add_days(start, -7), "YYYY-MM-DD"),
            format_moment(None if end is None else add_days(end, -7), "YYYY-MM-DD"),
        )

    def fetch_last_week_fitbit_records(self) -> Any:
        """``fetchLastWeekFitbitRecords()`` (810-815): the week before's FitbitRecords."""
        from ..model_views import fitbit_records_between

        start, end = self._last_week_dates()
        self.last_weeks_fitbit_records = fitbit_records_between(self.cb_admin, self.field("owner"), start, end)
        return self.last_weeks_fitbit_records

    def fetch_last_week_fitbit_heart_records(self) -> Any:
        """``fetchLastWeekFitbitHeartRecords()`` (822-827): the week before's heart records, raw rows."""
        from ..model_queries import fitbit_heart_records_between

        start, end = self._last_week_dates()
        self.last_weeks_fitbit_heart_records = fitbit_heart_records_between(
            self.cb_admin, self.field("owner"), start, end
        )
        return self.last_weeks_fitbit_heart_records

    def fetch_inputs(self) -> dict[str, Any]:
        """``fetchInputs`` (841-849)."""
        inputs = super().fetch_inputs()
        inputs.update({"owner": self.owner, "startDate": self.start_date, "endDate": self.end_date})
        return inputs

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor`` (851-898).

        ``participants`` needs ``cbAdmin``, ``studyId``, ``sort``, ``order``
        and ``page``; ``ecoach`` ``cbAdmin``, ``owner``, ``studyId`` and
        ``loggedInCoachId``; ``notifications`` ``cbAdmin``, ``studyId`` and
        ``loggedInCoachId``; every other page ``cbAdmin``, ``owner``,
        ``startDate`` and ``endDate``. A Moment is an object, so the dates
        are never missing (an invalid Moment too).
        """
        if page_id == self.participants_id:
            values: tuple[tuple[str, Any], ...] = (
                ("cbAdmin", self.cb_admin),
                ("studyId", self.study_id),
                ("sort", self.sort),
                ("order", self.order),
                ("page", self.page),
            )
        elif page_id == self.ecoach_id:
            values = (
                ("cbAdmin", self.cb_admin),
                ("owner", self.owner),
                ("studyId", self.study_id),
                ("loggedInCoachId", self.logged_in_coach_id),
            )
        elif page_id == self.notifications_id:
            values = (
                ("cbAdmin", self.cb_admin),
                ("studyId", self.study_id),
                ("loggedInCoachId", self.logged_in_coach_id),
            )
        else:
            values = (("cbAdmin", self.cb_admin), ("owner", self.owner))
        missing = [key for key, value in values if not js_truthy(value)]
        if missing:
            raise PageInputError("Missing " + ", ".join(missing))

    def fetch_for(self, page_id: str) -> None:
        """``fetchFor`` (900-908)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            self.validate_input_for(page_id)
            call_page_method(self, name)

    # ---------------------------------------------------------- page fetches

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (376-405): one row per iso week of the window, then the eCoach post."""
        start_date = self._moment("start_date")
        end_date = self._moment("end_date")
        start = None if start_date is None else start_of_isoweek(start_date)
        end = None if end_date is None else end_of_isoweek(end_date)
        week_input = self.fetch_inputs()
        weekly: list[FitToThriveMindPageData] = []
        self.fetch_user_settings()
        current = start
        while current is not None and end is not None and current < end:
            week_input = {**week_input, "startDate": current, "endDate": end_of_isoweek(current)}
            row = type(self)(week_input)
            row.settings = self.field("settings")
            weekly.append(row)
            row._fetch_week_row()
            current = add_days(current, 7)
        self.data_by_id["weekly"] = weekly
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        if js_truthy(self.ecoachgroup):
            self.fetch_latest_post(self.ecoachgroup)

    def _fetch_week_row(self) -> None:
        """``_fetchWeekRow`` (422-438)."""
        self.fetch_goals()
        self.fetch_conditions()
        self.fetch_fitbit_records()
        self.fetch_fitbit_heart_records()
        self.fetch_activities()
        self.fetch_user_stress()
        self.fetch_user_sleep()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_sessions()
        self.fetch_coach()
        self.fetch_fitbit()

    def _row_input(self) -> dict[str, Any]:
        """``{startDate: Moment().startOf('isoWeek'), endDate: Moment().endOf('isoWeek')}``, plus ``cb_admin``."""
        now = moment_input(MISSING, self.cb_admin)
        assert now is not None
        return {"cbAdmin": self.cb_admin, "startDate": start_of_isoweek(now), "endDate": end_of_isoweek(now)}

    def _fetch_participants(self) -> None:
        """``_fetchParticipants`` (333-350): a row per participant of the page, over this iso week."""
        self.fetch_participants_paged()
        self.items = js_prop(self.participants_page, "items")
        self.pages = js_prop(self.participants_page, "pages")
        self.participant_data: list[FitToThriveMindPageData] = []
        row_input = self._row_input()
        for participant in js_list(js_prop(self.participants_page, "data")):
            row = type(self)({**row_input, "owner": js_prop(participant, "couchId")})
            row.participant = participant
            row._fetch_participant_row()
            self.participant_data.append(row)

    def _fetch_participant_row(self) -> None:
        """``_fetchParticipantRow`` (352-369)."""
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_fitbit_records()
        self.fetch_last_week_fitbit_heart_records()
        self.fetch_last_week_fitbit_records()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_fitbit_heart_records()
        if js_truthy(self.ecoachgroup):
            self.fetch_latest_post(self.ecoachgroup)

    def _fetch_info(self) -> None:
        """``_fetchInfo`` (407-416)."""
        self.fetch_participant()
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_user()
        self.fetch_coach()
        self.fetch_fitbit()

    def _day_inputs(self) -> list[dict[str, Any]]:
        """``Moment(day).startOf('day')`` to ``endOf('day')`` for each day of ``datesByDay``."""
        base = self.fetch_inputs()
        inputs: list[dict[str, Any]] = []
        for day in self.dates_by_day:
            moment = from_value(day)
            inputs.append(
                {
                    **base,
                    "startDate": None if moment is None else start_of_day(moment),
                    "endDate": None if moment is None else end_of_day(moment),
                }
            )
        return inputs

    def _fetch_daily_summary(self) -> None:
        """``_fetchDailySummary`` (445-465): a row per day."""
        summary: list[FitToThriveMindPageData] = []
        for day_input in self._day_inputs():
            row = type(self)(day_input)
            summary.append(row)
            row._fetch_daily_summary_row()
        self.data_by_id["dailySummary"] = summary
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_goals()

    def _fetch_daily_summary_row(self) -> None:
        """``_fetchDailySummaryRow`` (473-485)."""
        self.fetch_weights()
        self.fetch_fitbit_records()
        self.fetch_fitbit_heart_records()
        self.fetch_activities()
        self.fetch_user_stress()
        self.fetch_user_sleep()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_sessions()

    def _fetch_mind(self) -> None:
        """``_fetchMind`` (492-503): Mind video (type 0) and audio (type 1) sessions."""
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_goals()
        self.fetch_session_by_type(0)
        self.fetch_session_by_type(1)

    def _fetch_pamind(self) -> None:
        """``_fetchPamind`` (505-515): PA Mind video (type 2) and audio (type 3) sessions."""
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_session_by_type(2)
        self.fetch_session_by_type(3)

    def _fetch_ecoach(self) -> None:
        """``_fetchEcoach`` (518-541): the eCoach group's conversations and their last posts.

        ``this.latestCondition.eCoach`` throws ``TypeError`` with no latest
        condition. With an ``eCoach`` of ``null``/``undefined`` the
        conversations are never fetched, so the loop over ``undefined``
        throws ``TypeError`` (a page error, D-12).
        """
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_goals()
        if not _nullish(js_prop(self.latest_condition, "eCoach")) and not _nullish(self.latest_condition):
            self.fetch_conversations(js_prop(self.latest_condition, "eCoach"))
            self.fetch_latest_post(self.ecoachgroup)
        for datum in _js_iterate(self.field("conversations")):
            convoid = js_prop(datum, "id")
            self.fetch_latest_post_for_conversation(self.ecoachgroup, convoid)

    def _fetch_notifications(self) -> None:
        """``_fetchNotifications`` (544-593): the page's participants in the ``wave`` filter.

        Each row reads its settings and conditions; a row is kept when
        ``waveFilter === null`` (never, from a query), else when it has an
        eCoach group and a latest condition whose ``wave == waveFilter``
        (an absent ``wave`` keeps the rows whose condition has none). The
        kept rows then read their last eCoach post and coach; the result
        keeps the page's order.
        """
        self.fetch_participants_paged()
        self.items = js_prop(self.participants_page, "items")
        self.pages = js_prop(self.participants_page, "pages")
        self.notif_data: list[FitToThriveMindPageData] = []
        wave_filter = self.wave_filter
        row_input = self._row_input()
        all_data: list[FitToThriveMindPageData] = []
        for participant in js_list(js_prop(self.participants_page, "data")):
            row = type(self)({**row_input, "owner": js_prop(participant, "couchId")})
            row.participant = participant
            all_data.append(row)
            row.fetch_user_settings()
            row.fetch_conditions()

        def kept(row: FitToThriveMindPageData) -> bool:
            if wave_filter is None:
                return True
            latest = row.latest_condition
            group = row.ecoachgroup
            if not js_truthy(group) or not js_truthy(latest):
                return False
            return js_loose_eq(js_prop(latest, "wave"), wave_filter)

        filtered = [row for row in all_data if kept(row)]
        for row in filtered:
            row.fetch_latest_post(row.ecoachgroup)
            row.fetch_coach()
        notif_data: list[FitToThriveMindPageData] = []
        for row in all_data:
            pid = js_prop(row.field("participant"), "_id")
            match = next((nd for nd in filtered if js_strict_eq(_participant_id(nd), pid)), None)
            if match is not None:
                notif_data.append(match)
        self.notif_data = notif_data

    def _fetch_daily_activity(self) -> None:
        """``_fetchDailyActivity`` (623-647): the window's activity and a chart row per day.

        The chart rows are fetched but the view never renders them.
        """
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_goals()
        self.fetch_fitbit_records()
        self.fetch_fitbit_heart_records()
        self.fetch_activities()
        chart: list[FitToThriveMindPageData] = []
        for day_input in self._day_inputs():
            datum = type(self)(day_input)
            chart.append(datum)
            datum._fetch_daily_activity_charts_data()
        self.data_by_id["dailyActivityChart"] = chart

    def _fetch_daily_activity_charts_data(self) -> None:
        """``_fetchDailyActivityChartsData`` (649-654)."""
        self.fetch_fitbit_records()
        self.fetch_fitbit_heart_records()

    def _fetch_daily_buddy_activity(self) -> None:
        """``_fetchDailyBuddyActivity`` (657-677): the buddy and the buddy's activity for the window."""
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_participant_buddy()
        buddy = self.field("buddy")
        if not _nullish(buddy) and not _nullish(self.latest_condition):
            couch_id = js_prop(buddy, "couchId")
            self.fetch_buddy_fitbit_records(couch_id)
            self.fetch_buddy_fitbit_heart_records(couch_id)
            self.fetch_buddy_activities(couch_id)


class FitToThriveMindPageView(PageView):
    """``fitToThriveMindPageView`` (``fitToThriveMindPageView.js``)."""

    data: FitToThriveMindPageData

    page_ids: ClassVar[dict[str, str]] = {
        "weekly": "_generate_weekly",
        "dailySummary": "_generate_daily_summary",
        "dailyActivity": "_generate_daily_activity",
        "dailyBuddy": "_generate_daily_buddy",
        "ecoach": "_generate_ecoach",
        "dailyMind": "_generate_daily_mind",
        "dailyPamind": "_generate_daily_pamind",
        "info": "_generate_participant_info",
        "participants": "_generate_participant_list",
        "notifications": "_generate_notification_center",
    }

    def generate_content(self, page_id: str) -> Any:
        """``generateContent`` (686-692)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            call_page_method(self, name)
        return self.content

    # ------------------------------------------------------------------ pages

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (33-39)."""
        self.content = [
            self.generate_participant_information_table(),
            self.generate_weekly_information_table(),
        ]
        return self.content

    def _generate_daily_summary(self) -> list[Any]:
        """``_generateDailySummary`` (41-51)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_SUMMARY))
        content.append(self.generate_daily_summary_table())
        self.content = content
        return self.content

    def _generate_daily_mind(self) -> list[Any]:
        """``_generateDailyMind`` (53-63)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_MIND))
        content.append(self.generate_daily_mind_table())
        self.content = content
        return self.content

    def _generate_daily_pamind(self) -> list[Any]:
        """``_generateDailyPamind`` (65-75)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_PAMIND))
        content.append(self.generate_daily_pamind_table())
        self.content = content
        return self.content

    def _generate_ecoach(self) -> list[Any]:
        """``_generateEcoach`` (77-87): ``DailyControl.types.ecoach`` is ``undefined``."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(None))
        content.append(self._generate_ecoach_chat())
        self.content = content
        return self.content

    def _generate_notification_center(self) -> list[Any]:
        """``_generateNotificationCenter`` (89-97)."""
        self.content = [
            self._generate_notifications(),
            self.generate_paging_pages(),
            self.generate_paging_items(),
        ]
        return self.content

    def _generate_daily_activity(self) -> list[Any]:
        """``_generateDailyActivity`` (99-110)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_ACTIVITY))
        content.append(self.generate_daily_activity_details_table())
        content.append(self.generate_daily_activity_sessions_table())
        self.content = content
        return self.content

    def _generate_daily_buddy(self) -> list[Any]:
        """``_generateDailyBuddy`` (112-123).

        ``[].concat(...)`` appends the details table (an object) and the
        sessions table, which is ``undefined`` without a buddy (``null`` in
        the array).
        """
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_BUDDY))
        content.append(self.generate_daily_buddy_activity_details_table())
        content.append(self.generate_daily_buddy_activity_sessions_table())
        self.content = content
        return self.content

    def _generate_participant_info(self) -> list[Any]:
        """``_generateParticipantInfo`` (125-134): the base participant and Fitbit tables around the conditions."""
        self.content = [
            self.generate_participant_info(),
            self.generate_condition_info(),
            self.generate_fitbit_info(),
        ]
        return self.content

    def _generate_participant_list(self) -> list[Any]:
        """``_generateParticipantList`` (136-144)."""
        self.content = [
            self.generate_participants(),
            self.generate_paging_pages(),
            self.generate_paging_items(),
        ]
        return self.content

    # ---------------------------------------------------------------- helpers

    def generate_condition_info(self) -> dict[str, Any]:
        """``generateConditionInfo`` (149-176)."""
        data = self.data
        data.field("participant")
        rows: list[Any] = [
            TableHeader(["Buddy", "Buddy id", "eCoach", "eCoach id", "Mind", "PAMind"]),
            TableRow(
                [
                    data.condition("Buddy"),
                    data.buddygroup,
                    data.condition("eCoach"),
                    data.ecoachgroup,
                    data.condition("Mind"),
                    data.condition("PAMind"),
                ]
            ),
        ]
        return Table("Participant Conditions", rows).generate_displayed()

    def generate_participants(self) -> dict[str, Any]:
        """``generateParticipants`` (185-232): one row per participant, linking its goals."""
        rows: list[Any] = [
            TableHeader(
                ["ID", "Coach", "Condition", "Week", "Zone Mins", "Steps", "Wave", "Last Message", "Fitbit Status"]
            )
        ]
        participant_data = self.data.field("participant_data")
        if js_prop(participant_data, "length") == 0:
            rows.append(TableRow(["No participants to display"]))
        else:
            for row in participant_data:
                couch_id = js_prop(row.field("participant"), "couchId")
                href = js_add(js_add("/dashboard/participant/", couch_id), "/goals/list")
                link = Link("participant", "GET", href)
                rows.append(
                    TableRow(
                        [
                            row.participant_num,
                            row.coach_last_first_name,
                            row.short_condition,
                            row.calculate_week_number(),
                            js_add(js_add(row.fetchfitbit_hr_mins("mvpa"), " / "), row.fetch_last_weeks_fitbit_hr_mins),
                            js_add(js_add(row.fitbit_steps, " / "), row.last_weeks_fitbit_steps),
                            row.wave,
                            row.last_message_ts,
                            row.fitbit_status,
                        ],
                        [link],
                    )
                )
        return Table("Select Participant", rows).generate_displayed()

    def _paging(self, name: str, paging_type: str) -> dict[str, Any]:
        """``new Paging(this._data.<name>, type)``; ``undefined`` takes the default ``null``."""
        content = self.data.field(name)
        return Paging(None if content is MISSING else content, paging_type).generate_displayed()

    def generate_paging_pages(self) -> dict[str, Any]:
        """``generatePagingPages`` (234-237)."""
        return self._paging("pages", Paging.types["pages"])

    def generate_paging_items(self) -> dict[str, Any]:
        """``generatePagingItems`` (239-242)."""
        return self._paging("items", Paging.types["items"])

    def generate_participant_information_table(
        self, has_add_butt: bool = True, has_start_butt: bool = True
    ) -> dict[str, Any]:
        """``generateParticipantInformationTable`` (249-264); frame ignores both flags."""
        data = self.data
        participant = data.field("participant")
        header = ["Participant Num", "Coach", "Buddy", "eCoach", "Last Message", "Mind", "PAMind", "Fitbit Status"]
        row = [
            js_prop(participant, "participantNumber"),
            data.coach_last_first_name,
            data.condition("Buddy"),
            data.condition("eCoach"),
            data.last_message_ts,
            data.condition("Mind"),
            data.condition("PAMind"),
            data.fitbit_status,
        ]
        return Table("Participant Information", [TableHeader(header), TableRow(row)]).generate_displayed()

    def generate_weekly_information_table(self) -> dict[str, Any]:
        """``generateWeeklyInformationTable`` (271-294)."""
        rows: list[Any] = [
            TableHeader(["Week", "Dates", "Moderate", "Vigorous", "Active Zone Mins", "Goal", "% Goal Met", "Steps"])
        ]
        for datum in self.data.data_by_id["weekly"]:
            rows.append(self.generate_week_row_from(datum))
        return Table("Weekly Breakdown", rows).generate_displayed()

    def generate_week_row_from(self, data: FitToThriveMindPageData) -> TableRow:
        """``generateWeekRowFrom`` (301-323): the week's row, linking its daily summary."""
        pid = js_prop(self.data.field("participant"), "couchId")
        start = format_moment(from_value(data.start_date), "YYYY-MM-DD")
        end = format_moment(from_value(data.end_date), "YYYY-MM-DD")
        page_id = self.data.daily_summary_page_id
        href = js_add(f"/pages/{page_id}?owner=", pid) + f"&startDate={start}&endDate={end}"
        link = Link("dailySummary", "GET", href)
        displayed = [
            data.calculate_week_number(),
            data.date_range(),
            data.fetchfitbit_hr_mins("moderate"),
            data.fetchfitbit_hr_mins("vigorous"),
            data.fetchfitbit_hr_mins("mvpa"),
            data.goal_minutes,
            data.percent_goal_complete,
            data.fitbit_steps,
        ]
        return TableRow(displayed, [link])

    def generate_daily_summary_table(self) -> dict[str, Any]:
        """``generateDailySummaryTable`` (327-352): one row per day."""
        rows: list[Any] = [TableHeader(["Date", "Moderate", "Vigorous", "Active Zone Mins", "Steps"])]
        for datum in self.data.data_by_id["dailySummary"]:
            rows.append(
                TableRow(
                    [
                        datum.formatted_start_date,
                        datum.fetchfitbit_hr_mins("moderate"),
                        datum.fetchfitbit_hr_mins("vigorous"),
                        datum.fetchfitbit_hr_mins("mvpa"),
                        datum.fitbit_steps,
                    ]
                )
            )
        title = js_add(js_add("Week ", self.data.calculate_week_number()), " - Day by Day Summary")
        return Table(title, rows).generate_displayed()

    def _session_row(self, kind: str, session: Any, reflection: bool) -> TableRow:
        """A Mind or PA Mind session row (369-389, 409-429)."""
        start = moment_input(js_prop(session, "timeStartInMS"), self.data.cb_admin)
        minutes = js_round(_duration_ms(js_prop(session, "durationInMS")) / 60000)
        return TableRow(
            [
                kind,
                js_prop(session, "name"),
                js_prop(session, "intensity"),
                format_moment(start, "ddd Do LT"),
                js_add(minutes, " mins"),
                js_prop(session, "notes") if reflection else "-",
            ]
        )

    def _sessions_table(self, video_type: int, audio_type: int, title: str) -> dict[str, Any]:
        """``generateDailyMindTable``/``generateDailyPamindTable``: audio rows, then video rows."""
        by_type = self.data.field("sessions_by_type")
        if _nullish(by_type) or not isinstance(by_type, dict):
            raise TypeError("Cannot read properties of undefined (reading 'get')")
        videos = by_type.get(video_type, MISSING)
        audios = by_type.get(audio_type, MISSING)
        rows: list[Any] = [TableHeader(["Type", "Name", "Intensity", "Start Time", "Duration", "Reflection"])]
        for session in _js_iterate(audios):
            rows.append(self._session_row("Audio", session, True))
        for session in _js_iterate(videos):
            rows.append(self._session_row("Video", session, False))
        return Table(js_add(js_add("Week ", self.data.calculate_week_number()), title), rows).generate_displayed()

    def generate_daily_mind_table(self) -> dict[str, Any]:
        """``generateDailyMindTable`` (355-393): Mind audio (type 1), then video (type 0)."""
        return self._sessions_table(0, 1, " Mind Details")

    def generate_daily_pamind_table(self) -> dict[str, Any]:
        """``generateDailyPamindTable`` (395-433): PA Mind audio (type 3), then video (type 2)."""
        return self._sessions_table(2, 3, " PA Mind Details")

    def _generate_ecoach_chat(self) -> dict[str, Any]:
        """``_generateEcoachChat`` (437-470): the eCoach group's conversations."""
        data = self.data
        participant = data.field("participant")
        rows: list[Any] = []
        if js_truthy(data.ecoachgroup):
            title = js_add("Conversations with ", js_prop(participant, "participantNumber"))
            conversations = data.field("conversations")
            if js_loose_eq(js_prop(conversations, "length"), 0):
                rows.append(TableHeader(["There are no Conversations to display"]))
            else:
                rows.append(TableHeader(["Week", "Title", "Last Message From Participant"]))
                for datum in _js_iterate(conversations):
                    rows.append(self.generate_conversation_row(datum))
        else:
            title = js_add(js_prop(participant, "participantNumber"), " is Not in the Ecoach Condition")
        return Table(title, rows).generate_displayed()

    def generate_conversation_row(self, datum: Any) -> TableRow:
        """``generateConversationRow`` (476-491): four cells under a three-column header."""
        convoid = js_prop(datum, "id")
        convo_link = Link("posts", "GET", convoid)
        channel_link = Link("posts", "GET", self.data.ecoachgroup)
        displayed = [
            js_prop(datum, "week"),
            js_prop(datum, "title"),
            self.data.last_message_for_convo(convoid),
            self.data.convo_has_unread(convoid),
        ]
        return TableRow(displayed, [channel_link, convo_link])

    def generate_daily_activity_details_table(self) -> dict[str, Any]:
        """``generateDailyActivityDetailsTable`` (494-512), fitToThriveMind's own: zone minutes."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["Moderate Total", "Vigorous Total", "MVPA Goal", "MVPA Total"]),
            TableRow(
                [
                    data.fetchfitbit_hr_mins("moderate"),
                    data.fetchfitbit_hr_mins("vigorous"),
                    data.goal_minutes,
                    data.fetchfitbit_hr_mins("mvpa"),
                ]
            ),
        ]
        return Table(self._week_title(" Activity Details ("), rows).generate_displayed()

    def _week_title(self, middle: str) -> Any:
        """``Week ${calculateWeekNumber()}<middle>${dateRange()})``."""
        data = self.data
        return js_add(js_add(js_add(js_add("Week ", data.calculate_week_number()), middle), data.date_range()), ")")

    def generate_daily_activity_sessions_table(self) -> dict[str, Any]:
        """``generateDailyActivitySessionsTable`` (517-541): a row per heart record."""
        data = self.data
        rows: list[Any] = [TableHeader(["Date", "Zone Mins", "Type"])]
        records = data.field("fitbit_heart_records")
        if js_prop(records, "length") == 0:
            rows.append(TableRow(["No Fitbit Activity Data", "", "", "", ""]))
        else:
            for record in _js_iterate(records):
                spring = js_prop(record, _SPRING)
                rows.append(TableRow([js_prop(spring, "fitbitDate"), js_prop(spring, "zoneMinutes"), "Fitbit"]))
        return Table(self._week_title(" Activity Sessions ("), rows).generate_displayed()

    def generate_daily_buddy_activity_details_table(self) -> dict[str, Any]:
        """``generateDailyBuddyActivityDetailsTable`` (547-570): the buddy's zone minutes."""
        data = self.data
        if _nullish(data.field("buddy")):
            title = "The buddy for this participant could not be found or does not exist"
            return Table(title).generate_displayed()
        rows: list[Any] = [
            TableHeader(["Moderate", "Vigorous", "MVPA Goal", "MVPA Total"]),
            TableRow(
                [
                    data.fetchfitbit_hr_mins("moderate", "buddy"),
                    data.fetchfitbit_hr_mins("vigorous", "buddy"),
                    "-",
                    data.fetchfitbit_hr_mins("mvpa", "buddy"),
                ]
            ),
        ]
        return Table(self._week_title(" Buddy Details ("), rows).generate_displayed()

    def generate_daily_buddy_activity_sessions_table(self) -> Any:
        """``generateDailyBuddyActivitySessionsTable`` (575-608): the buddy's FitbitRecords.

        ``undefined`` (``MISSING``) without a buddy.
        """
        data = self.data
        buddy = data.field("buddy")
        if _nullish(buddy):
            return MISSING
        rows: list[Any] = [TableHeader(["Date", "Steps", "MVPA Mins", "Active Mins", "Type"])]
        records = js_prop(buddy, "fitbitRecords")
        if js_prop(records, "length") == 0:
            rows.append(TableRow(["No Fitbit Activity Data", "", "", "", ""]))
        else:
            for record in _js_iterate(records):
                fairly = js_prop(record, "fairlyActiveMinutes")
                very = js_prop(record, "veryActiveMinutes")
                rows.append(
                    TableRow(
                        [
                            js_prop(record, "fitbitDate"),
                            js_prop(record, "steps"),
                            js_add(fairly, very),
                            js_add(js_add(js_prop(record, "lightlyActiveMinutes"), fairly), very),
                            js_prop(record, "type"),
                        ]
                    )
                )
        return Table(self._week_title(" Details ("), rows).generate_displayed()

    def _generate_notifications(self) -> dict[str, Any]:
        """``_generateNotifications`` (612-651): a row per kept participant in an eCoach group."""
        rows: list[Any] = [TableHeader(["ID", "Wave", "Coach", "Condition", "Week", "Last Message"])]
        notif_data = self.data.field("notif_data")
        if js_prop(notif_data, "length") == 0:
            rows.append(TableRow(["No participants to display"]))
        else:
            for row in notif_data:
                if not js_truthy(row.ecoachgroup):
                    continue
                couch_id = js_prop(row.field("participant"), "couchId")
                href = js_add(js_add("/dashboard/participant/", couch_id), "/goals/list")
                link = Link("participant", "GET", href)
                rows.append(
                    TableRow(
                        [
                            row.participant_num,
                            row.wave,
                            row.coach_last_first_name,
                            row.short_condition,
                            row.calculate_week_number(),
                            row.last_message_ts,
                        ],
                        [link],
                    )
                )
        return Table("Notifications", rows).generate_displayed()

    def generate_tabbed_controls(self, current: Any) -> list[dict[str, Any]]:
        """``generateTabbedControls`` (681-684) over fitToThriveMind's ``DailyControl`` (700-778).

        ``DailyControl.types.ecoach`` does not exist, so the eCoach page
        passes ``undefined`` (``None``) and no tab links ``self``.
        """
        data = self.data
        tabs = (
            (_SUMMARY, data.daily_summary_page_id),
            (_ACTIVITY, data.daily_activity_page_id),
            (_BUDDY, data.daily_buddy_page_id),
            (_PAMIND, data.daily_pamind_page_id),
            (_MIND, data.daily_mind_page_id),
        )
        return daily_controls(data, current, tabs)


class FitToThriveMindPageController(PageController):
    """``fitToThriveMindPageController`` (``fitToThriveMindPageController.js``)."""

    namespace = FITTOTHRIVEMIND_KEY
    rel_href = "/rels/fitToThriveMind/rel"
    page_data_cls = FitToThriveMindPageData
    page_view_cls = FitToThriveMindPageView
