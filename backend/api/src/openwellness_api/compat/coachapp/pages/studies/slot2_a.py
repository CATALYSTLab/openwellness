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
"""

from __future__ import annotations

import math
from typing import Any, ClassVar, Final

from ....shared.deps import CompatDeps
from ....shared.joi import MISSING
from ...summary import js_add
from ..components import Table, TableHeader, TableRow, js_truthy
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
    start_of_isoweek,
    value_of,
)
from ..page_data import PageData, js_prop, to_fixed
from ..page_view import PageView
from . import (
    PageInputError,
    call_page_method,
    daily_controls,
    js_div,
    js_list,
    js_number,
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


def _channel(channeldocid: Any) -> Any:
    """`` `participantGroup:${channeldocid}` ``."""
    return js_add("participantGroup:", channeldocid)


class FitToThriveMindPageData(PageData):
    """``fitToThriveMindPageData`` (``fitToThriveMindPageData.js``)."""

    latest_post: Any
    last_weeks_fitbit_records: Any
    last_weeks_fitbit_heart_records: Any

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
    def last_message_ts(self) -> Any:
        """``lastMessageTs`` (258-263): the latest post's ``createdAt`` as ``ddd MMM Do LT``, else ``'-'``."""
        posts = self.field("latest_post")
        if posts is MISSING:
            return "-"
        first = js_prop(posts, "0") if not isinstance(posts, list) else (posts[0] if posts else MISSING)
        if first is MISSING:
            return "-"
        return format_moment(from_unix(js_prop(first, "createdAt")), "ddd MMM Do LT")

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
            row = FitToThriveMindPageData(week_input)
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

    # ---------------------------------------------------------------- helpers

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
