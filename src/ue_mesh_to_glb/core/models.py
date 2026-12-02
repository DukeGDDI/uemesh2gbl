"""Plain data types shared by the core, the CLI and the UI."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Layout(str, Enum):
    KEEP = "keep"
    FLAT = "flat"


class CollisionPolicy(str, Enum):
    SUFFIX = "suffix"
    SKIP = "skip"
    OVERWRITE = "overwrite"


class VerifyStatus(str, Enum):
    VERIFIED = "Verified"
    WARNING = "Warning"
    MISMATCH = "Mismatch"


@dataclass
class MeshInfo:
    asset_path: str  # package path, e.g. /Game/Meshes/Cubes/SM_Cube
    name: str
    triangles: int | None = None  # LOD0
    vertices: int | None = None  # LOD0
    material_slots: int | None = None
    bounds_cm: tuple[float, float, float] | None = None  # full extents (not half)
    slot_names: list[str] = field(default_factory=list)
    nanite: bool = False
    source_triangles: int | None = None  # imported source model; > triangles when a Nanite fallback is simplified

    @property
    def fallback_simplified(self) -> bool:
        """Nanite mesh whose exported LOD0 (the fallback) has fewer triangles than its source model.
        Unreal's bounds come from the source, so the fallback's shape can stick out slightly."""
        return (self.nanite and self.triangles is not None and self.source_triangles is not None
                and self.source_triangles != self.triangles)

    @property
    def root(self) -> str:
        """'Game', or the plugin / 'Engine' name."""
        parts = self.asset_path.strip("/").split("/")
        return parts[0] if parts else ""

    @property
    def folder(self) -> str:
        return self.asset_path.rsplit("/", 1)[0] if "/" in self.asset_path else ""

    @classmethod
    def from_dict(cls, d: dict) -> "MeshInfo":
        b = d.get("bounds_cm")
        return cls(
            asset_path=str(d["asset_path"]),
            name=str(d.get("name") or str(d["asset_path"]).rsplit("/", 1)[-1]),
            triangles=_opt_int(d.get("triangles")),
            vertices=_opt_int(d.get("vertices")),
            material_slots=_opt_int(d.get("material_slots")),
            bounds_cm=tuple(float(x) for x in b) if b and len(b) == 3 else None,
            slot_names=[str(s) for s in d.get("slot_names") or []],
            nanite=bool(d.get("nanite", False)),
            source_triangles=_opt_int(d.get("source_triangles")),
        )

    def to_dict(self) -> dict:
        return {
            "asset_path": self.asset_path,
            "name": self.name,
            "triangles": self.triangles,
            "vertices": self.vertices,
            "material_slots": self.material_slots,
            "bounds_cm": list(self.bounds_cm) if self.bounds_cm else None,
            "slot_names": list(self.slot_names),
            "nanite": self.nanite,
            "source_triangles": self.source_triangles,
        }


def _opt_int(v):
    if v is None or v == "?":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


@dataclass
class VerifyResult:
    status: VerifyStatus
    triangles: int | None = None
    bounds_cm: tuple[float, float, float] | None = None  # measured from the GLB, x100
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class MeshResult:
    mesh: MeshInfo
    status: str = "queued"  # queued, exported, converted, failed, skipped
    message: str = ""
    glb_path: str | None = None
    verify: VerifyResult | None = None
    slots: list[str] = field(default_factory=list)


@dataclass
class Settings:
    source: str = ""  # the Unreal project: its folder or its .uproject
    engine_override: str = ""
    blender_path: str = ""
    include_engine_content: bool = False
    out_dir: str = ""
    layout: Layout = Layout.KEEP
    policy: CollisionPolicy = CollisionPolicy.SUFFIX
    keep_fbx: bool = False
    fbx_dir: str = ""
    skip_plugin_check: bool = False
    unreal_timeout: float = 3600.0
    blender_timeout: float = 1800.0
