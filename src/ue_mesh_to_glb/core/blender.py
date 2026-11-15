"""Locate Blender and check its version."""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from .engine import platform_key
from .errors import BlenderError

MIN_VERSION = (3, 6)
MAC_PATH = "/Applications/Blender.app/Contents/MacOS/Blender"
WIN_GLOB = r"C:\Program Files\Blender Foundation\Blender *\blender.exe"


def _version_key(p: str) -> tuple:
    m = re.search(r"Blender (\d+)(?:\.(\d+))?", p)
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)


def autodetect_blender(
    system: str | None = None,
    exists: Callable[[str], bool] = os.path.exists,
    globber: Callable[[str], list[str]] = glob.glob,
    which: Callable[[str], str | None] = shutil.which,
) -> str | None:
    k = platform_key(system)
    if k == "mac" and exists(MAC_PATH):
        return MAC_PATH
    if k == "win":
        hits = sorted(globber(WIN_GLOB), key=_version_key, reverse=True)
        if hits:
            return hits[0]
    return which("blender")


def resolve_blender(configured: str | None, **kw) -> str:
    exists = kw.get("exists", os.path.exists)
    if configured:
        if not exists(configured):
            raise BlenderError(f"Blender not found at the configured path: {configured}. Fix the path in Settings.")
        return configured
    found = autodetect_blender(**kw)
    if not found:
        raise BlenderError(
            "Blender was not found. Install Blender 3.6 or newer and set its path in Settings "
            "(macOS: /Applications/Blender.app/Contents/MacOS/Blender, Windows: Program Files\\Blender Foundation, "
            "Linux: 'blender' on PATH)."
        )
    return found


def parse_blender_version(text: str) -> tuple[int, int, int] | None:
    m = re.search(r"Blender\s+(\d+)\.(\d+)(?:\.(\d+))?", text)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def check_blender_version(path: str) -> tuple[int, int, int]:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60).stdout
    except Exception as e:
        raise BlenderError(f"Could not run Blender at {path}: {e}") from e
    v = parse_blender_version(out)
    if v is None:
        raise BlenderError(f"{path} did not report a Blender version; is it really Blender?")
    if v[:2] < MIN_VERSION:
        raise BlenderError(f"Blender {v[0]}.{v[1]} is too old; version {MIN_VERSION[0]}.{MIN_VERSION[1]} or newer is required.")
    return v
