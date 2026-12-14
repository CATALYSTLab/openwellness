"""``JsJSONResponse``: hapi's headers on a 200 JSON reply.

hapi 21.4.10 ``lib/compression.js`` ``encoding()`` appends ``accept-encoding``
to ``vary`` for a compressible reply of at least ``compression.minBytes``
(default 1024) bytes, whether or not the caller accepts an encoding. frame
keeps the default, and staging showed it on every page body of that size
(opserver 11-LIVE-EVIDENCE.md, E18).
"""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("content", "size", "vary"),
    [
        ("a" * 1021, 1023, "origin"),
        ("a" * 1022, 1024, "origin,accept-encoding"),
        ("a" * 5000, 5002, "origin,accept-encoding"),
        # The length is bytes on the wire, not characters.
        ("é" * 511, 1024, "origin,accept-encoding"),
    ],
    ids=["1023-bytes", "1024-bytes", "large", "1024-bytes-of-two-byte-characters"],
)
def test_vary_names_accept_encoding_from_hapis_minimum_size(content: str, size: int, vary: str) -> None:
    from openwellness_api.compat.shared.js_json import JsJSONResponse

    response = JsJSONResponse(content)

    assert len(response.body) == size
    assert response.headers.getlist("vary") == [vary]


def test_a_large_reply_does_not_change_the_shared_headers() -> None:
    from openwellness_api.compat.shared.js_json import JsJSONResponse

    JsJSONResponse("a" * 5000)

    assert JsJSONResponse("a").headers["vary"] == "origin"
