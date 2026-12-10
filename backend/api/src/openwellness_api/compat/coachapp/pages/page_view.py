"""frame's base ``PageView`` (R3, 11-12).

Frame: ``api/server/models/pages/pageView.js`` (202 lines, frame ``api`` @
``59dc146``). ``generateContent`` returns ``this.content``, which the
constructor sets to ``[]`` (17-28): the base page is empty.

The four table helpers the study PageViews call are ported with frame's
cells and order:

* ``generateDailyActivityDetailsTable`` (34-63);
* ``generateFitbitInfo`` (65-126), the Google Health and legacy layouts;
* ``generateParticipantInfo`` (128-170);
* ``generateDeviceDetails`` (172-198).

Each returns ``Table.generateDisplayed()``. Cells keep frame's values: an
absent field is ``MISSING`` (``undefined``, written ``null`` in an array by
:func:`.components.js_plain`), Mongo ids and dates are serialized on the
way out.
"""

from __future__ import annotations

from typing import Any

from ...shared.joi import MISSING
from ..summary import js_add
from .components import Table, TableHeader, TableRow, js_truthy
from .moment import format_moment, from_unix
from .page_data import PageData, js_prop

__all__ = ["PageView"]


def _field(data: Any, name: str) -> Any:
    """``this._data.<name>``: ``MISSING`` until the PageData fetched it."""
    return getattr(data, name, MISSING)


class PageView:
    """``PageView``: renders one page id from its PageData."""

    def __init__(self, data: PageData) -> None:
        self.data = data
        self.content: list[Any] = []

    def generate_content(self, page_id: str) -> Any:
        """``generateContent``: the base renders its empty content (26-28)."""
        return self.content

    def generate_daily_activity_details_table(self) -> dict[str, Any]:
        """``generateDailyActivityDetailsTable`` (34-63)."""
        data = self.data
        rows: list[Any] = [TableHeader(["Date", "Time", "Steps", "MVPA Mins", "MVPA Type"])]
        records = _field(data, "fitbit_records")
        if len(records) == 0:
            rows.append(TableRow(["No Activity Data", "", "", ""]))
        else:
            for record in records:
                rows.append(
                    TableRow(
                        [
                            js_prop(record, "fitbitDate"),
                            "12:00 AM",
                            js_prop(record, "steps"),
                            js_prop(record, "mvpaMinutes"),
                            "Fitbit",
                        ]
                    )
                )
        title = js_add(js_add(js_add(js_add("Week ", data.week), " Details ("), data.date_range()), ")")
        return Table(title, rows).generate_displayed()

    def generate_fitbit_info(self) -> dict[str, Any]:
        """``generateFitbitInfo`` (65-126)."""
        data = self.data
        headers: list[Any] = []
        cells: list[Any] = []
        validity = data.is_fitbit_valid
        fitbit = _field(data, "fitbit")
        is_google = js_truthy(fitbit) and js_prop(fitbit, "provider") == "googleHealth"
        # Any reason (no credentials, missing scopes, a Google Health state)
        # takes the invalid layout (frame's D-11).
        if validity is None:
            headers.append("Fitbit is valid: ")
            cells.append("True (Google Health)" if is_google else "True")
        else:
            headers.extend(["Fitbit is invalid", "Missing"])
            cells.extend(["", validity])
        devices = js_prop(fitbit, "devices") if js_truthy(fitbit) else MISSING
        if isinstance(devices, list):
            for index, device in enumerate(devices):
                headers.extend(
                    [
                        "- Device Number",
                        "Device Version",
                        "Device Type",
                        "Last Sync Time",
                        "Battery",
                        "Battery Level",
                    ]
                )
                cells.extend(
                    [
                        index + 1,
                        js_prop(device, "deviceVersion"),
                        js_prop(device, "type"),
                        js_prop(device, "lastSyncTime"),
                        js_prop(device, "battery"),
                        js_prop(device, "batteryLevel"),
                    ]
                )
        if is_google:
            # When Google data last landed (lastSyncAt), valid or not (17.2 D-07).
            headers.append("Data Received")
            received = data.google_data_received
            cells.append(received if js_truthy(received) else "")
            if validity is None:
                headers.append("Provider")
                cells.append("Google Health")
        elif js_truthy(fitbit) and not js_truthy(js_prop(fitbit, "googleHealthReason")):
            subscription = js_prop(fitbit, "subscriptionId")
            headers.append("Subscription Id")
            cells.append("Invalid - Missing Key" if not js_truthy(subscription) else subscription)
        table = Table("Fitbit Details", [TableHeader(headers), TableRow(cells)])
        # coachapp's revoke-button signal (17.3 D-08): absent, not false.
        if is_google:
            table.set("googleHealthLinked", True)
        return table.generate_displayed()

    def generate_participant_info(self) -> dict[str, Any]:
        """``generateParticipantInfo`` (128-170)."""
        data = self.data
        participant = _field(data, "participant")
        user = _field(data, "user")
        coach = _field(data, "coach")
        settings = _field(data, "settings")
        tz = js_prop(participant, "tz")
        name = js_prop(coach, "name")
        rows = [
            TableHeader(
                [
                    "Participant Number",
                    "Participant Id",
                    "Location",
                    "Assigned Coach",
                    "Start Date",
                    "Time Created",
                    "Google Id",
                    "Device Id",
                    "Participant Timezone",
                ]
            ),
            TableRow(
                [
                    js_prop(participant, "participantNumber"),
                    js_prop(participant, "_id"),
                    js_prop(user, "location"),
                    js_add(js_add(js_prop(name, "first"), " "), js_prop(name, "last")),
                    format_moment(from_unix(js_prop(settings, "startDate"), utc=True), "L"),
                    js_prop(user, "timeCreated"),
                    js_prop(participant, "googleId"),
                    js_prop(participant, "deviceId"),
                    tz if js_truthy(tz) else "None",
                ]
            ),
        ]
        return Table("Participant Info", rows).generate_displayed()

    def generate_device_details(self) -> dict[str, Any]:
        """``generateDeviceDetails`` (172-198): a fixed placeholder table."""
        rows = [
            TableHeader(["Mobile Device Details", "Platform", "Time Created"]),
            TableRow(["-", "-", "-"]),
        ]
        return Table("Device Info", rows).generate_displayed()
