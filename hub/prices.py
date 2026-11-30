"""API list prices, to turn token counts into an estimated cost.

The figure is an API-equivalent estimate: subscription plans are not billed per token.
Override or add models in ~/.agent-hub/prices.json:
    {"gpt-5": {"in": 1.25, "out": 10, "cache_read": 0.125}}      # USD per million tokens
"""
from __future__ import annotations

import json

from . import core

# model id prefix -> (input $/MTok, output $/MTok, cache-read multiplier of input)
# Anthropic first-party API list prices, as of 2026-11. Haiku 5.5 is the rate for prompts up to 100K tokens.
CLAUDE = {
    "claude-fable-5-2": (8.0, 40.0, 0.025),
    "claude-mythos-5-2": (8.0, 40.0, 0.025),
    "claude-fable-5-1": (10.0, 50.0, 0.025),
    "claude-mythos-5-1": (10.0, 50.0, 0.025),
    "claude-fable-5": (10.0, 50.0, 0.1),
    "claude-opus-5-5": (4.0, 20.0, 0.05),
    "claude-opus-5": (5.0, 25.0, 0.1),
    "claude-opus-4-8": (5.0, 25.0, 0.1),
    "claude-opus-4-7": (5.0, 25.0, 0.1),
    "claude-opus-4-6": (5.0, 25.0, 0.1),
    "claude-sonnet-5-5": (2.0, 10.0, 0.05),
    "claude-sonnet-5": (2.0, 10.0, 0.1),
    "claude-sonnet-4-6": (3.0, 15.0, 0.1),
    "claude-haiku-5-5": (0.10, 0.50, 0.1),
    "claude-haiku-4-5": (1.0, 5.0, 0.1),
}
WRITE_5M, WRITE_1H = 1.25, 2.0  # cache-write multipliers of the input price
FILE = core.HOME / "prices.json"


def load() -> dict[str, dict]:
    """prefix -> {"in", "out", "cache_read", "cache_write_5m", "cache_write_1h"} in USD per MTok."""
    table = {k: {"in": i, "out": o, "cache_read": i * cr, "cache_write_5m": i * WRITE_5M,
                 "cache_write_1h": i * WRITE_1H} for k, (i, o, cr) in CLAUDE.items()}
    try:
        for k, v in json.loads(FILE.read_text()).items():
            i = float(v["in"])
            table[k] = {"in": i, "out": float(v["out"]), "cache_read": float(v.get("cache_read", i)),
                        "cache_write_5m": float(v.get("cache_write", i * WRITE_5M)),
                        "cache_write_1h": float(v.get("cache_write_1h", v.get("cache_write", i * WRITE_1H)))}
    except Exception:  # noqa: BLE001 - no file, or a malformed one: keep the defaults
        pass
    return table


def lookup(model: str, table: dict[str, dict]) -> dict | None:
    """Longest matching prefix, so claude-opus-5-5 is not priced as claude-opus-5."""
    for k in sorted(table, key=len, reverse=True):
        if model.startswith(k):
            return table[k]
    return None


def cost(model: str, inp: int, out: int, cw5: int, cw1h: int, cr: int, table: dict[str, dict]) -> float | None:
    """USD, or None when the model has no known price."""
    p = lookup(model, table)
    if p is None:
        return None
    return (inp * p["in"] + out * p["out"] + cw5 * p["cache_write_5m"] + cw1h * p["cache_write_1h"]
            + cr * p["cache_read"]) / 1_000_000


def fmt(usd: float) -> str:
    return f"${usd:,.0f}" if usd >= 100 else f"${usd:,.2f}"
