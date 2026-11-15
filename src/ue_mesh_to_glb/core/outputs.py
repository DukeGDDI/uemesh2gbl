"""Decide where each GLB goes. Never writes outside the chosen output folder."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from .models import CollisionPolicy, Layout, MeshInfo

_BAD = re.compile(r'[<>:"\\|?*\x00-\x1f]')


def safe_part(s: str) -> str:
    s = _BAD.sub("_", s).strip().rstrip(".")
    return s or "_"


def relative_target(mesh: MeshInfo, layout: Layout) -> Path:
    """Relative path (without collision handling) of the GLB for *mesh*."""
    name = safe_part(mesh.name)
    if layout == Layout.FLAT:
        return Path(name + ".glb")
    parts = [p for p in mesh.asset_path.strip("/").split("/")]
    if len(parts) < 2:
        return Path(name + ".glb")
    root, folders = parts[0], parts[1:-1]
    prefix = [] if root == "Game" else [safe_part(root)]
    return Path(*prefix, *[safe_part(f) for f in folders], name + ".glb")


@dataclass
class PlannedOutput:
    mesh: MeshInfo
    path: Path | None  # None -> skipped
    note: str = ""
    overwrites: bool = False


def _inside(out_dir: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(out_dir.resolve())
        return True
    except ValueError:
        return False


def plan_outputs(
    meshes: Sequence[MeshInfo],
    out_dir: str | Path,
    layout: Layout,
    policy: CollisionPolicy,
    exists: Callable[[Path], bool] = lambda p: p.exists(),
) -> list[PlannedOutput]:
    out = Path(out_dir)
    claimed: dict[str, int] = {}  # lower-cased path -> index in plans
    plans: list[PlannedOutput] = []

    for mesh in meshes:
        rel = relative_target(mesh, layout)
        target = out / rel
        if not _inside(out, target):
            plans.append(PlannedOutput(mesh, None, "path would leave the output folder"))
            continue
        key = str(target).lower()
        taken_in_batch = key in claimed
        taken = taken_in_batch or exists(target)

        if not taken:
            claimed[key] = len(plans)
            plans.append(PlannedOutput(mesh, target))
            continue

        if policy == CollisionPolicy.SKIP:
            reason = "name already used in this export" if taken_in_batch else "file already exists"
            plans.append(PlannedOutput(mesh, None, f"skipped: {reason}"))
        elif policy == CollisionPolicy.OVERWRITE:
            if taken_in_batch:
                old = plans[claimed[key]]
                plans[claimed[key]] = PlannedOutput(old.mesh, None, "skipped: replaced by a later mesh with the same name")
            claimed[key] = len(plans)
            plans.append(PlannedOutput(mesh, target, "overwrites existing file", overwrites=not taken_in_batch))
        else:  # SUFFIX
            n = 2
            while True:
                cand = target.with_name(f"{target.stem}_{n}{target.suffix}")
                ck = str(cand).lower()
                if ck not in claimed and not exists(cand):
                    break
                n += 1
            claimed[ck] = len(plans)
            plans.append(PlannedOutput(mesh, cand, f"renamed to {cand.name}"))
    return plans
