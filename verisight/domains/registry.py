"""Subtype registry: the single place that knows which compilers exist."""
from __future__ import annotations

import importlib

from verisight.core.schema import DOMAINS
from verisight.domains.base import Subtype

_MODULES = {d: f"verisight.domains.{d}" for d in DOMAINS}


def subtypes(domain: str) -> list[Subtype]:
    return list(importlib.import_module(_MODULES[domain]).SUBTYPES)


def all_subtypes() -> list[Subtype]:
    out: list[Subtype] = []
    for d in DOMAINS:
        try:
            out += subtypes(d)
        except ModuleNotFoundError:
            continue
    return out


def get(domain: str, name: str) -> Subtype:
    for st in subtypes(domain):
        if st.name == name:
            return st
    raise KeyError(f"{domain}/{name}")
