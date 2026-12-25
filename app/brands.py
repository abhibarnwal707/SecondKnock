from __future__ import annotations

from functools import lru_cache
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from app.config import ROOT


class Brand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tone: Literal["friendly", "formal"] = "friendly"
    languages: list[Literal["en", "hinglish", "hi", "ta"]] = ["en", "hinglish", "hi", "ta"]
    allowed_actions: list[Literal["reattempt", "address", "prepaid", "rto"]] = ["reattempt", "address", "prepaid", "rto"]


@lru_cache
def _all() -> tuple[Brand, dict[str, Brand]]:
    raw = yaml.safe_load((ROOT / "config" / "brands.yaml").read_text(encoding="utf-8"))
    base = raw.get("defaults") or {}
    return Brand(**base), {name: Brand(**{**base, **(own or {})}) for name, own in (raw.get("brands") or {}).items()}


def brand(name: str) -> Brand:
    default, named = _all()
    return named.get(name, default)
