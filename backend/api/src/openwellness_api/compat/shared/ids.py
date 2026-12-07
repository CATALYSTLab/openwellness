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


def mongoose_object_id(value: object) -> ObjectId:
    """The ``ObjectId`` a mongoose 7 query casts ``value`` to, or ``InvalidId``.

    mongoose 7.8.11 casts with its bson 5.5.1 ``new ObjectId(value)``: a
    24-hex string, or a string of length 12 whose UTF-8 encoding is 12 bytes
    (12 ASCII characters); anything else throws a CastError, which a frame
    handler turns into hapi's 500.
    """
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str):
        if _HEX24.fullmatch(value):
            return ObjectId(value)
        raw = value.encode("utf-8", "surrogatepass")
        if len(value.encode("utf-16-le", "surrogatepass")) == 24 and len(raw) == 12:
            return ObjectId(raw)
    raise InvalidId(f"not a mongoose ObjectId: {type(value).__name__}")
