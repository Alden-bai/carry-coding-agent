"""Tests for API usage cache fields."""

from __future__ import annotations

from llm_cli.usage import parse_usage


def test_parse_full_usage_with_cache_fields():
    usage = parse_usage(
        {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_creation_input_tokens": 7,
            "cache_read_input_tokens": 3,
        }
    )
    assert usage.to_dict() == {
        "input_tokens": 10,
        "output_tokens": 5,
        "cache_creation_input_tokens": 7,
        "cache_read_input_tokens": 3,
    }


def test_parse_cache_creation_and_read_independently():
    assert parse_usage({"cache_creation_input_tokens": 11}).cache_creation_input_tokens == 11
    assert parse_usage({"cache_read_input_tokens": 12}).cache_read_input_tokens == 12


def test_parse_usage_missing_and_unknown_fields_are_compatible():
    usage = parse_usage({"input_tokens": 1, "provider_field": "kept"})
    assert usage.output_tokens is None
    assert usage.cache_creation_input_tokens is None
    assert usage.cache_read_input_tokens is None
    assert usage.to_dict() == {"input_tokens": 1, "provider_field": "kept"}
    assert parse_usage(None).to_dict() == {}
