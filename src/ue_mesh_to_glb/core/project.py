"""A project: a folder holding uemesh2glb.json (the source Unreal project, settings, last scan, ticks and export
record) and the exported GLBs, which always live inside it.

The file is the single source of truth for everything about the project. Machine-specific paths (Blender, Unreal
installs) are not stored here, so a project folder can be moved or shared, e.g. through git.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from .errors import ProjectError
from .models import CollisionPolicy, Layout, MeshInfo, MeshResult, Settings
from .outputs import relative_target
from .uproject import UProject, find_uproject, parse_uproject

PROJECT_FILE = "uemesh2glb.json"
FORMAT = 1
FBX_FOLDER = "fbx"

# results recorded per mesh (see Project.record_export / adopt_existing)
FOUND = "found"  # a GLB already where an export would put it, not checked by this tool


class ProjectConflict(ProjectError):
    """uemesh2glb.json changed on disk since it was loaded."""


@dataclass
class ProjectSettings:
    export_folder: str = "glb"  # relative to the project folder ("." = the project folder itself)
    layout: Layout = Layout.KEEP
    if_exists: CollisionPolicy = CollisionPolicy.SUFFIX
    include_engine_content: bool = False
    keep_fbx: bool = False

    @classmethod
    def from_dict(cls, d: dict) -> "ProjectSettings":
        d = d or {}
        s = cls()
        s.export_folder = str(d.get("export_folder", s.export_folder) or s.export_folder)
        try:
            s.layout = Layout(d.get("layout", s.layout.value))
        except ValueError:
            pass
        try:
            s.if_exists = CollisionPolicy(d.get("if_exists", s.if_exists.value))
        except ValueError:
            pass
        s.include_engine_content = bool(d.get("include_engine_content", False))
        s.keep_fbx = bool(d.get("keep_fbx", False))
        return s

    def to_dict(self) -> dict:
        return {"export_folder": self.export_folder, "layout": self.layout.value, "if_exists": self.if_exists.value,
                "include_engine_content": self.include_engine_content, "keep_fbx": self.keep_fbx}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _rel(path: Path, base: Path) -> str:
    try:
        return Path(os.path.relpath(path, base)).as_posix()
    except ValueError:  # another drive on Windows
        return path.as_posix()


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def validate_export_folder(folder: Path, export_folder: str) -> Path:
    """The export folder must be a relative path that stays inside the project folder."""
    if not export_folder or Path(export_folder).is_absolute() or Path(export_folder).drive:
        raise ProjectError("The export folder must be a folder inside the project, e.g. 'glb'.")
    target = (folder / export_folder).resolve()
    if not _inside(target, folder):
        raise ProjectError(f"The export folder '{export_folder}' would be outside the project folder.")
    return target


def is_project(folder: str | Path) -> bool:
    p = Path(folder).expanduser()
    return (p / PROJECT_FILE).is_file() or (p.is_file() and p.name == PROJECT_FILE)


class Project:
    """Load with Project.open(folder) or make one with Project.create(...); change it through the methods below,
    then save(). Unknown keys in the file are kept, so newer or hand-made additions survive a save."""

    def __init__(self, folder: Path, data: dict):
        self.folder = folder.resolve()
        self.data = data
        self._mtime = self._file_mtime()

    # ------------------------------------------------------------------ create / open / save
    @classmethod
    def create(cls, folder: str | Path, source: str | Path, settings: ProjectSettings | None = None) -> "Project":
        folder = Path(folder).expanduser()
        if (folder / PROJECT_FILE).exists():
            raise ProjectError(f"{folder} is already a project (it has a {PROJECT_FILE}). Open it instead.")
        uproject_path = find_uproject(source)
        uproj = parse_uproject(uproject_path)
        if _inside(folder, uproj.root / "Content"):
            raise ProjectError("Put the project somewhere outside the Unreal project's Content folder, so Unreal "
                               "does not try to import the exports.")
        settings = settings or ProjectSettings()
        validate_export_folder(folder, settings.export_folder)
        folder.mkdir(parents=True, exist_ok=True)  # only once everything checks out
        p = cls(folder, {"format": FORMAT, "created": now_iso()})
        p._set_source_path(uproject_path)
        p.data["settings"] = settings.to_dict()
        p.data["ticked"] = []
        p.data["exports"] = {}
        p.save()
        return p

    @classmethod
    def open(cls, folder: str | Path) -> "Project":
        folder = Path(folder).expanduser()
        if folder.is_file() and folder.name == PROJECT_FILE:
            folder = folder.parent
        path = folder / PROJECT_FILE
        if not path.is_file():
            hint = ""
            try:
                find_uproject(folder)
                hint = " That folder is an Unreal project: create a project for it with New Project."
            except ProjectError:
                pass
            raise ProjectError(f"{folder} is not a project (no {PROJECT_FILE}).{hint}")
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except OSError as e:
            raise ProjectError(f"Cannot read {path}: {e}") from e
        except json.JSONDecodeError as e:
            raise ProjectError(f"{path} is not valid JSON: {e}") from e
        if not isinstance(data, dict):
            raise ProjectError(f"{path} does not look like a {PROJECT_FILE}.")
        fmt = data.get("format", FORMAT)
        if not isinstance(fmt, int) or fmt > FORMAT:
            raise ProjectError(f"{path} was written by a newer version of this tool (format {fmt}); update the tool.")
        return cls(folder, data)

    @property
    def file(self) -> Path:
        return self.folder / PROJECT_FILE

    def _file_mtime(self) -> float | None:
        try:
            return self.file.stat().st_mtime_ns
        except OSError:
            return None

    def changed_on_disk(self) -> bool:
        return self._mtime is not None and self._file_mtime() != self._mtime

    def save(self, force: bool = False) -> None:
        """Write atomically (temp file + rename), pretty-printed with sorted keys so diffs stay readable.
        Raises ProjectConflict if the file was changed by someone else since it was loaded, unless *force*."""
        if not force and self.changed_on_disk():
            raise ProjectConflict(f"{self.file} was changed outside this app since it was opened. Reopen the "
                                  "project to see those changes, or save again to overwrite them.")
        self.data["format"] = FORMAT
        self.data["saved"] = now_iso()
        text = json.dumps(self.data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        self.folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".uemesh2glb-", suffix=".tmp", dir=self.folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, self.file)
        except OSError as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise ProjectError(f"Could not save {self.file}: {e}") from e
        self._mtime = self._file_mtime()

    # ------------------------------------------------------------------ source
    @property
    def name(self) -> str:
        return self.folder.name

    def _set_source_path(self, uproject_path: Path) -> None:
        uproject_path = Path(uproject_path).resolve()
        self.data["source"] = {"uproject": _rel(uproject_path, self.folder), "uproject_absolute": str(uproject_path)}

    def set_source(self, source: str | Path) -> None:
        """Point the project at another Unreal project (folder or .uproject). The last scan no longer applies."""
        path = find_uproject(source)
        parse_uproject(path)  # validate
        if path != self.source_path():
            self._set_source_path(path)
            self.data.pop("scan", None)

    def source_path(self) -> Path | None:
        """The .uproject: relative to the project first (survives moving both together), then the absolute path."""
        src = self.data.get("source") or {}
        for key in ("uproject", "uproject_absolute"):
            v = src.get(key)
            if v:
                p = (self.folder / v) if not Path(v).is_absolute() else Path(v)
                if p.is_file():
                    return p.resolve()
        return None

    def source_label(self) -> str:
        src = self.data.get("source") or {}
        return src.get("uproject") or src.get("uproject_absolute") or ""

    def load_source(self) -> UProject:
        p = self.source_path()
        if p is None:
            raise ProjectError(f"The project's Unreal project was not found ({self.source_label() or 'not set'}). "
                               "Choose it again in Project Settings.")
        return parse_uproject(p)

    # ------------------------------------------------------------------ settings
    @property
    def settings(self) -> ProjectSettings:
        return ProjectSettings.from_dict(self.data.get("settings") or {})

    def set_settings(self, s: ProjectSettings) -> None:
        validate_export_folder(self.folder, s.export_folder)
        self.data["settings"] = s.to_dict()

    @property
    def export_dir(self) -> Path:
        return validate_export_folder(self.folder, self.settings.export_folder)

    @property
    def fbx_dir(self) -> Path:
        return self.folder / FBX_FOLDER

    def pipeline_settings(self, blender_path: str = "", engine_override: str = "") -> Settings:
        """Settings for core.pipeline: this project's choices plus this machine's tool paths."""
        s = self.settings
        src = self.source_path()
        return Settings(source=str(src) if src else "", engine_override=engine_override, blender_path=blender_path,
                        include_engine_content=s.include_engine_content, out_dir=str(self.export_dir),
                        layout=s.layout, policy=s.if_exists, keep_fbx=s.keep_fbx,
                        fbx_dir=str(self.fbx_dir) if s.keep_fbx else "")

    # ------------------------------------------------------------------ ticks
    @property
    def ticked(self) -> list[str]:
        return [str(t) for t in self.data.get("ticked") or []]

    def set_ticked(self, asset_paths: Iterable[str]) -> None:
        self.data["ticked"] = sorted(set(asset_paths))

    # ------------------------------------------------------------------ scan
    def record_scan(self, meshes: Sequence[MeshInfo], warnings: Sequence[str] = ()) -> None:
        self.data["scan"] = {"at": now_iso(), "meshes": [m.to_dict() for m in meshes], "warnings": list(warnings)}
        known = {m.asset_path for m in meshes}
        self.data["ticked"] = [t for t in self.ticked if t in known]

    @property
    def scan_meshes(self) -> list[MeshInfo]:
        return [MeshInfo.from_dict(d) for d in (self.data.get("scan") or {}).get("meshes", [])]

    @property
    def scan_warnings(self) -> list[str]:
        return [str(w) for w in (self.data.get("scan") or {}).get("warnings", [])]

    @property
    def scanned_at(self) -> datetime | None:
        at = (self.data.get("scan") or {}).get("at")
        try:
            return datetime.fromisoformat(at) if at else None
        except ValueError:
            return None

    def content_changed_since_scan(self, budget_s: float = 0.5) -> bool | None:
        """True if any .uasset/.umap in the source's Content folder is newer than the last scan; None if unknown
        (no scan, no source, or the folder is too big to check within *budget_s*)."""
        at, src = self.scanned_at, self.source_path()
        if at is None or src is None:
            return None
        cutoff, deadline = at.timestamp(), time.monotonic() + budget_s
        for root, _dirs, files in os.walk(src.parent / "Content"):
            if time.monotonic() > deadline:
                return None
            for f in files:
                if f.endswith((".uasset", ".umap")):
                    try:
                        if os.stat(os.path.join(root, f)).st_mtime > cutoff:
                            return True
                    except OSError:
                        pass
        return False

    # ------------------------------------------------------------------ exports
    @property
    def exports(self) -> dict[str, dict]:
        return self.data.setdefault("exports", {})

    def record_export(self, results: Sequence[MeshResult]) -> None:
        """Remember each mesh's outcome. A skipped mesh keeps its earlier GLB record."""
        at = now_iso()
        for r in results:
            key = r.mesh.asset_path
            if r.status == "skipped":
                rec = dict(self.exports.get(key) or {})
                rec.update({"last_attempt": at, "last_message": r.message})
                if "result" not in rec:
                    rec["result"] = "skipped"
                self.exports[key] = rec
                continue
            rec = {"at": at, "message": r.message}
            if r.status == "converted" and r.glb_path:
                rec["glb"] = _rel(Path(r.glb_path), self.folder)
                rec["result"] = r.verify.status.value if r.verify else "converted"
                if r.verify:
                    rec["notes"] = list(r.verify.problems) + list(r.verify.notes)
                rec["slots"] = list(r.slots)
            else:
                rec["result"] = "failed"
            self.exports[key] = rec

    def adopt_existing(self, meshes: Sequence[MeshInfo]) -> int:
        """Record GLBs that already sit where this project's export would put them (e.g. from before the project
        existed) as 'found'. Returns how many were adopted."""
        n = 0
        out = self.export_dir
        for m in meshes:
            if m.asset_path in self.exports:
                continue
            p = out / relative_target(m, self.settings.layout)
            if p.is_file():
                self.exports[m.asset_path] = {"glb": _rel(p, self.folder), "result": FOUND,
                                              "at": datetime.fromtimestamp(p.stat().st_mtime).astimezone()
                                              .isoformat(timespec="seconds")}
                n += 1
        return n

    def glb_for(self, asset_path: str) -> str | None:
        rec = self.exports.get(asset_path) or {}
        g = rec.get("glb")
        if not g:
            return None
        p = self.folder / g
        return str(p) if p.is_file() else None

    def result_for(self, asset_path: str) -> tuple[str, str] | None:
        """(result, details) of the last export of this mesh, or None."""
        rec = self.exports.get(asset_path)
        if not rec or "result" not in rec:
            return None
        details = "\n".join([rec.get("message") or rec.get("last_message") or ""] + list(rec.get("notes") or []))
        return str(rec["result"]), details.strip()
