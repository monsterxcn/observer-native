"""Fault code names and remedies, transcribed from the site manuals.

The JSON is produced by _work/tools/build_fault_codes.py; this module only
maps a model profile (phase2-2mw, phase3-2mw, phase3-15mw, sishui-2mw) and a
fault code from an FLT file name to the manual entry.
"""

import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "fault_codes.json"

# The two 2 MW profiles share device descriptions but not the manual.
DEFAULT_MANUAL = "new"


@lru_cache(maxsize=4)
def _load(stamp: int) -> dict:
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"manuals": {}, "profiles": {}, "codes": {}}


def load() -> dict:
    """Read the manual transcription, re-reading it when the file changes.

    An operator who edits data/fault_codes.json must see the new text without
    reinstalling the program, so the cache key is the file's modification time.
    """
    try:
        stamp = DATA.stat().st_mtime_ns
    except OSError:
        return {"manuals": {}, "profiles": {}, "codes": {}}
    return _load(stamp)


def manual_for(profile_key: str) -> str:
    return load().get("profiles", {}).get(profile_key, DEFAULT_MANUAL)


def manual_info(manual_key: str) -> dict:
    return load().get("manuals", {}).get(manual_key, {})


def describe(profile_key: str, side: str, code: int):
    """Return {hex, decimal, name, advice} for a fault code, or None."""
    data = load().get("codes", {}).get(manual_for(profile_key), {})
    entry = data.get("afe" if side == "afe" else "inu", {}).get(str(int(code)))
    if entry is None:
        return None
    return dict(entry, manual=manual_for(profile_key))


def describe_any(side: str, code: int):
    """Look the code up in every manual (for records of unknown model)."""
    for manual in ("new", "p2", "p3"):
        entry = load().get("codes", {}).get(manual, {}).get(side, {}).get(str(int(code)))
        if entry is not None:
            return dict(entry, manual=manual)
    return None


def format_code(code: int) -> str:
    return "0x{:04X}".format(int(code))


def known_codes(manual_key: str, side: str):
    return set(int(key) for key in load().get("codes", {}).get(manual_key, {}).get(side, {}))
