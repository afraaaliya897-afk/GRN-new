"""Loads backend/fields_config.json and splits requested field keys by scope.

Real GRNs have two kinds of fields: document-level ("header": vendor, DO number, buyer...)
and per-line-item ("header" of a table repeated per row: description, qty, serial number...).
Every part of the pipeline that needs to know which requested field belongs to which scope
goes through this module, so the split logic lives in exactly one place.
"""
import json
from functools import lru_cache
from pathlib import Path

FIELDS_CONFIG_PATH = Path(__file__).resolve().parent.parent / "fields_config.json"


@lru_cache
def load_field_definitions() -> list[dict]:
    return json.loads(FIELDS_CONFIG_PATH.read_text())


@lru_cache
def _scope_by_key() -> dict[str, str]:
    return {f["key"]: f["scope"] for f in load_field_definitions()}


def split_by_scope(requested_keys: list[str]) -> tuple[list[str], list[str]]:
    """Returns (header_keys, line_item_keys) preserving the caller's order within each group."""
    scopes = _scope_by_key()
    header_keys = [k for k in requested_keys if scopes.get(k) == "header"]
    line_item_keys = [k for k in requested_keys if scopes.get(k) == "line_item"]
    return header_keys, line_item_keys


def all_keys_by_scope() -> tuple[list[str], list[str]]:
    """All configured header/line_item keys, regardless of what a document requested —
    used by CSV export so every column shows up even if a particular batch requested fewer.
    """
    defs = load_field_definitions()
    header_keys = [f["key"] for f in defs if f["scope"] == "header"]
    line_item_keys = [f["key"] for f in defs if f["scope"] == "line_item"]
    return header_keys, line_item_keys
