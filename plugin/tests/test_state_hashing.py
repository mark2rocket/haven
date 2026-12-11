"""해시 규격(부록 D). 기대 해시는 손으로 만든 정규화 문자열에서 구해 구현과 따로 고정했다."""
from __future__ import annotations

import hashlib

import pytest

from haven_marketing.state import hashing


def test_canonical_json_sorts_keys_and_drops_whitespace():
    value = {"b": [1, True, None, "x"], "a": {"z": -3, "y": "가"}}
    assert hashing.canonical_json(value) == '{"a":{"y":"가","z":-3},"b":[1,true,null,"x"]}'.encode("utf-8")


def test_canonical_json_normalizes_strings_and_keys_to_nfc():
    decomposed = "가"  # 'ㄱ' + 'ㅏ' 조합형
    assert hashing.canonical_json({decomposed: decomposed}) == '{"가":"가"}'.encode("utf-8")


def test_keys_that_collide_after_nfc_are_refused():
    with pytest.raises(hashing.HashError, match="같은 키"):
        hashing.canonical_json({"가": 1, "가": 2})


def test_numbers_use_the_scale_the_schema_declares():
    schema = {"properties": {"rate": {"x-haven-scale": 4}, "rows": {"items": {"properties": {"share": {"x-haven-scale": 2}}}}}}
    value = {"rate": 0.125, "count": 12, "rows": [{"share": 50}, {"share": 12.5}, {"share": -0.0}]}
    assert hashing.canonical_json(value, schema) == (
        b'{"count":12,"rate":0.1250,"rows":[{"share":50.00},{"share":12.50},{"share":0.00}]}'
    )


def test_a_decimal_without_a_declared_scale_is_refused():
    with pytest.raises(hashing.HashError, match="자릿수"):
        hashing.canonical_json({"rate": 0.5})
    with pytest.raises(hashing.HashError, match="자릿수"):
        hashing.canonical_json({"rate": 3.0})


def test_a_number_with_more_digits_than_its_scale_is_refused():
    with pytest.raises(hashing.HashError, match="넘는다"):
        hashing.canonical_json({"rate": 0.1 + 0.2}, {"properties": {"rate": {"x-haven-scale": 2}}})


def test_values_json_cannot_hold_are_refused():
    for bad in ({"x": float("nan")}, {"x": {1, 2}}, {1: "x"}):
        with pytest.raises(hashing.HashError):
            hashing.canonical_json(bad, {"properties": {"x": {"x-haven-scale": 2}}})


def test_json_hash_matches_digests_computed_outside_the_code():
    # printf '{"a":1,"b":"가"}' | shasum -a 256
    assert hashing.json_hash({"b": "가", "a": 1}) == "2742f2bcd69b5394460fb5d7d830e8065fe507e965809a4c2b7b118b4d72f2c1"
    # printf '{"count":12,"rate":0.1250}' | shasum -a 256
    schema = {"properties": {"rate": {"x-haven-scale": 4}}}
    assert hashing.json_hash({"rate": 0.125, "count": 12}, schema) == (
        "6e61dd21af396f3b45e030428a013a3794d6c522703d439a1a1ad20f9d81c28f"
    )


def test_field_hash_follows_a_json_pointer():
    document = {"budget": {"amount": 1000, "currency": "KRW"}, "rows": [{"a/b": 1, "t~x": 2}]}
    assert hashing.field_hash(document, "/budget/amount") == hashlib.sha256(b"1000").hexdigest()
    assert hashing.field_hash(document, "/rows/0/a~1b") == hashlib.sha256(b"1").hexdigest()
    assert hashing.field_hash(document, "/rows/0/t~0x") == hashlib.sha256(b"2").hexdigest()
    assert hashing.field_hash(document, "") == hashing.json_hash(document)
    assert hashing.field_hash(document, "/budget/missing") is None
    assert hashing.field_hash(document, "/rows/5") is None


def test_field_hash_uses_the_scale_at_that_pointer():
    schema = {"properties": {"rows": {"items": {"properties": {"share": {"x-haven-scale": 2}}}}}}
    assert hashing.field_hash({"rows": [{"share": 12.5}]}, "/rows/0/share", schema) == hashlib.sha256(b"12.50").hexdigest()


def test_file_hash_is_the_hash_of_the_bytes(tmp_path):
    path = tmp_path / "image.png"
    path.write_bytes(b"\x89PNG")
    assert hashing.file_hash(path) == hashlib.sha256(b"\x89PNG").hexdigest()
