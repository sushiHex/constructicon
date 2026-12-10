"""The identity law: one domain-separated hash for every identity."""

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import cast

import pytest

from constructicon.core.identity import Digest, canonical_json, digest, json_value, parse_json_value


def test_digest_is_deterministic() -> None:
    assert digest("component", 1, {"a": 1, "b": [1, 2]}) == digest(
        "component", 1, {"b": [1, 2], "a": 1}
    )


def test_domain_separation() -> None:
    payload = {"same": "payload"}
    assert digest("component", 1, payload) != digest("graph", 1, payload)
    assert digest("component", 1, payload) != digest("component", 2, payload)


def test_canonical_json_is_sorted_and_compact() -> None:
    assert canonical_json({"b": 1, "a": [None, True]}) == '{"a":[null,true],"b":1}'


def test_canonical_encoder_preserves_nested_wire_and_domain_rules() -> None:
    value = {"nested": [True, 1, -0.0, "é", {"x": None}]}
    assert canonical_json(value) == '{"nested":[true,1,-0.0,"é",{"x":null}]}'
    assert canonical_json({"items": (digest("test", 1, value),)}) == canonical_json(
        {"items": [str(digest("test", 1, value))]}
    )
    with pytest.raises(ValueError, match="keys must be strings"):
        canonical_json({"nested": [{1: "invalid"}]})
    with pytest.raises(ValueError, match="Unicode scalar"):
        canonical_json({"nested": ["\udfff"]})


def test_deep_retained_arrays_still_round_trip() -> None:
    encoded = "[" * 400 + "0" + "]" * 400
    assert canonical_json(parse_json_value(encoded)) == encoded
    escaped = "[" * 600 + '"\\uD83D\\uDE00"' + "]" * 600
    assert canonical_json(parse_json_value(escaped)) == "[" * 600 + '"😀"' + "]" * 600


def test_nested_wire_values_preserve_enum_conversion_and_detach_containers() -> None:
    class State(StrEnum):
        DONE = "done"

    class Count(IntEnum):
        ONE = 1

    source = {"items": [State.DONE, Count.ONE, True, None]}
    result = json_value(source)
    source["items"].clear()
    assert isinstance(result, dict)
    assert [type(item) for item in result["items"]] == [str, int, bool, type(None)]
    assert canonical_json(result) == '{"items":["done",1,true,null]}'
    with pytest.raises(ValueError, match="keys must be strings"):
        json_value([{1: "invalid"}])


def test_canonical_json_rejects_non_finite() -> None:
    with pytest.raises(ValueError, match="NaN"):
        canonical_json({"x": float("nan")})


def test_durable_json_never_collapses_duplicate_object_keys() -> None:
    with pytest.raises(ValueError, match="repeats key 'authority'"):
        parse_json_value('{"authority":"first","authority":"second"}')


def test_json_identity_rejects_a_lone_utf16_surrogate_as_not_unicode() -> None:
    with pytest.raises(ValueError, match="Unicode scalar"):
        parse_json_value('"\\ud800"')


def test_durable_json_requires_text_instead_of_decoding_a_blob() -> None:
    with pytest.raises(ValueError, match="must be text"):
        parse_json_value(cast(str, b'{"authority":"blob"}'))


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e400", "-1e400"])
def test_durable_json_refuses_nonfinite_numbers_in_arrays(token: str) -> None:
    with pytest.raises(ValueError, match="NaN"):
        parse_json_value(f'[{{"value":{token}}}]')


def test_durable_json_checks_literal_and_escaped_unicode_in_keys_and_values() -> None:
    for invalid in ('{"\ud800":0}', '["\\uDFFF"]', '{"\\ud800":0}'):
        with pytest.raises(ValueError, match="Unicode scalar"):
            parse_json_value(invalid)
    assert parse_json_value('{"\\uD83D\\uDE00":[-0.5,1e2]}') == {"😀": [-0.5, 100.0]}


def test_digest_form_is_validated() -> None:
    with pytest.raises(ValueError):
        Digest("md5:abc")
    with pytest.raises(ValueError):
        Digest("sha256:XYZ")
    value = digest("t", 1, {})
    assert str(value).startswith("sha256:")
    assert len(str(value)) == len("sha256:") + 64
