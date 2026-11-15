"""Find the Unreal Engine install for a project."""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from .errors import EngineError

_GUID = re.compile(r"^\{?[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}\}?$")
_VERSION = re.compile(r"^\d+\.\d+(\.\d+)?$")


@dataclass
class EngineInstall:
    root: Path
    editor_cmd: Path
    source: str  # how it was resolved (for display)


def platform_key(system: str | None = None) -> str:
    s = system or sys.platform
    if s.startswith("win"):
        return "win"
    if s == "darwin":
        return "mac"
    return "linux"


def editor_cmd_path(root: Path, system: str | None = None) -> Path:
    k = platform_key(system)
    if k == "win":
        return root / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"
    if k == "mac":
        return root / "Engine" / "Binaries" / "Mac" / "UnrealEditor-Cmd"
    return root / "Engine" / "Binaries" / "Linux" / "UnrealEditor-Cmd"


def default_install_dir(version: str, system: str | None = None) -> Path | None:
    k = platform_key(system)
    if k == "mac":
        return Path(f"/Users/Shared/Epic Games/UE_{version}")
    if k == "win":
        return Path(f"C:\\Program Files\\Epic Games\\UE_{version}")
    return None  # Linux: $UE_ROOT or an asked-for path


def _normalise_root(p: Path) -> Path:
    p = p.expanduser()
    if p.name == "Engine" and (p / "Binaries").exists():
        return p.parent
    return p


def _check_root(root: Path, source: str, system: str | None, exists: Callable[[Path], bool]) -> EngineInstall:
    root = _normalise_root(root)
    cmd = editor_cmd_path(root, system)
    if not exists(cmd):
        raise EngineError(
            f"Unreal Engine not found at {root} ({source}): {cmd.name} is missing at {cmd}. "
            "Choose the engine root folder (the one that contains the 'Engine' folder) with the Override button."
        )
    return EngineInstall(root=root, editor_cmd=cmd, source=source)


def resolve_engine(
    association: str,
    override: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    system: str | None = None,
    exists: Callable[[Path], bool] = lambda p: p.exists(),
) -> EngineInstall:
    """Priority: explicit override, then $UE_ROOT, then the project's EngineAssociation."""
    env = os.environ if env is None else env
    if override:
        return _check_root(Path(override), "manual override", system, exists)
    ue_root = env.get("UE_ROOT")
    if ue_root:
        return _check_root(Path(ue_root), "$UE_ROOT", system, exists)

    assoc = (association or "").strip()
    if not assoc:
        raise EngineError(
            "The .uproject has no EngineAssociation, so the Unreal version is unknown. "
            "Choose the engine with the Override button or set $UE_ROOT."
        )
    if _GUID.match(assoc):
        raise EngineError(
            f"This project uses a source-built engine (EngineAssociation {assoc}). "
            "Set $UE_ROOT to your engine folder or choose it with the Override button."
        )
    if _VERSION.match(assoc):
        d = default_install_dir(assoc, system)
        if d is None:
            raise EngineError(
                f"Project needs Unreal Engine {assoc}. On Linux, set $UE_ROOT to the engine folder "
                "or choose it with the Override button."
            )
        return _check_root(d, f"EngineAssociation {assoc}", system, exists)
    raise EngineError(
        f"Unrecognised EngineAssociation {assoc!r}. Choose the engine with the Override button or set $UE_ROOT."
    )
