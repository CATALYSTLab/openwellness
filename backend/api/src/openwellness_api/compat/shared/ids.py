"""frame's id casts: ``Mongodb.ObjectID(value)`` as frame's driver does it.

mongo-models ``findById(id)`` queries ``{ _id: new Mongodb.ObjectID(id) }``
with frame's ``mongodb`` 3.x driver, whose js-bson 1.x ``ObjectID`` accepts
a 24-hex string, or any string of 12 UTF-16 code units (written to BSON with
``'binary'`` encoding, the low byte of each unit), and throws on anything
else. A throw inside a frame handler or ``validate`` is hapi's 500.
"""

from __future__ import annotations

import re
from typing import Final

from bson import ObjectId
from bson.errors import InvalidId

_HEX24: Final = re.compile(r"[0-9a-fA-F]{24}")


def frame_object_id(value: object) -> ObjectId:
    """The ``ObjectId`` frame would query for ``value``, or ``InvalidId``.

    FINDING [ASSUMED until the differ proves it]: the 12-unit string case
    follows js-bson 1.x source; frame then looks the id up (usually a 404 or
    a 401) where a plain 24-hex check would answer 500. A number would make
    js-bson mint a fresh id; it is refused here instead (no frame caller
    passes one).
    """
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str):
        if _HEX24.fullmatch(value):
            return ObjectId(value)
        units = value.encode("utf-16-le")
        if len(units) == 24:
            return ObjectId(bytes(units[0::2]))
    raise InvalidId(f"not a frame ObjectID: {type(value).__name__}")
