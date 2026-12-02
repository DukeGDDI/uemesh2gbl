"""Scan / export orchestration. UI-free: progress is reported through Callbacks."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import threading
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import blender as blender_mod
from .engine import EngineInstall, resolve_engine
from .errors import Cancelled, PipelineError
from .models import MeshInfo, MeshResult, Settings, VerifyResult
from .outputs import plan_outputs
from .procs import ProcResult, run_process
from .uproject import (PYTHON_PLUGIN, UProject, editor_running_on_project, load_uproject, require_python_plugin)
from .verify import verify_mesh

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
JOB_ENV = "UE_MESH2GLB_JOB"


def _noop(*a, **k):
    pass


@dataclass
class Callbacks:
    log: Callable[[str], None] = _noop
    status: Callable[[MeshInfo, str, str], None] = _noop  # mesh, status, message
    verified: Callable[[MeshInfo, VerifyResult], None] = _noop
    progress: Callable[[int, int], None] = _noop  # done, total (total 0 = indeterminate)


@dataclass
class Environment:
    project: UProject
    engine: EngineInstall


# ---------------------------------------------------------------- command lines

def build_unreal_command(editor_cmd: Path, uproject: Path, script: Path, log_file: Path,
                         enable_plugins: Sequence[str] = ()) -> list[str]:
    """The .uproject path MUST be absolute or the editor exits with 'UProject file not found'.
    *enable_plugins* are turned on for this run only (-EnablePlugins); the .uproject is not changed."""
    uproject = Path(uproject)
    if not uproject.is_absolute():
        raise ValueError(f"uproject path must be absolute, got {uproject}")
    script_arg = f'"{script}"' if " " in str(script) else str(script)
    return [
        str(editor_cmd),
        str(uproject),
        f"-ExecCmds=py {script_arg}",
        "-unattended", "-nopause", "-nosplash", "-NullRHI", "-log",
        f"-ABSLOG={log_file}",
    ] + ([f"-EnablePlugins={','.join(enable_plugins)}"] if enable_plugins else [])


def run_only_plugins(project: UProject) -> list[str]:
    """Plugins to enable with -EnablePlugins for the tool's own Unreal run: Python, when the .uproject does not
    mention it. (Unreal ignores the flag for a plugin the .uproject explicitly disables.)"""
    return [PYTHON_PLUGIN] if project.python_plugin_state == "absent" else []


def build_blender_command(blender: str, script: Path, fbx_dir: Path, mapping: Path) -> list[str]:
    return [blender, "--background", "--python", str(script), "--", str(fbx_dir), str(mapping)]


# ---------------------------------------------------------------- parsing

_CONVERTED = re.compile(r"^CONVERTED (\S+) -> (.+?) slots: (\[.*\])\s*$")
_FAILED = re.compile(r"^FAILED (\S+): (.*)$")
_EXPORT_OK = re.compile(r"M2G_EXPORT_OK (\S+)")
_EXPORT_FAIL = re.compile(r"M2G_EXPORT_FAIL (\S+) (.*)")


def parse_blender_line(line: str):
    """-> ('converted', file_id, glb, slots) | ('failed', file_id, reason) | None"""
    m = _CONVERTED.match(line)
    if m:
        try:
            slots = json.loads(m.group(3))
        except json.JSONDecodeError:
            slots = []
        return ("converted", m.group(1), m.group(2), slots)
    m = _FAILED.match(line)
    if m:
        return ("failed", m.group(1), m.group(2))
    return None


def slots_consistent(unreal: Sequence[str], glb: Sequence[str]) -> bool:
    """GLB slot names must be Unreal's names in Unreal's order; slots that share a material may be merged away."""
    it = iter(unreal)
    return all(name in it for name in glb)


def read_json_result(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def parse_scan_result(data: dict) -> tuple[list[MeshInfo], list[str]]:
    if not data.get("complete"):
        raise PipelineError("The scan script reported a failure inside Unreal:\n" + str(data.get("error", "unknown error")))
    meshes = [MeshInfo.from_dict(m) for m in data.get("meshes", [])]
    return meshes, [str(w) for w in data.get("warnings", [])]


def parse_export_result(data: dict) -> dict[str, dict]:
    return {str(r["file_id"]): r for r in data.get("results", [])}


# ---------------------------------------------------------------- environment

def load_environment(settings: Settings) -> Environment:
    project = load_uproject(settings.source)
    if not settings.skip_plugin_check:
        require_python_plugin(project)
    engine = resolve_engine(project.engine_association, settings.engine_override or None)
    return Environment(project, engine)


def _check_not_cancelled(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled("Cancelled by user.")


def _run_unreal(env: Environment, script_name: str, job: dict, work: Path, settings: Settings,
                cb: Callbacks, cancel: threading.Event | None, on_extra: Callable[[str], None] | None = None) -> dict:
    result_path = Path(job["result_path"])
    job_path = work / "job.json"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    log_file = work / "unreal.log"
    extra = run_only_plugins(env.project)
    if extra:
        cb.log("The project does not list the Python Editor Script Plugin; enabling it for this run only "
               "(the .uproject is not changed).")
    cmd = build_unreal_command(env.engine.editor_cmd, env.project.uproject, SCRIPTS_DIR / script_name, log_file,
                               enable_plugins=extra)
    cb.log("Launching Unreal Engine (first launch can take several minutes while shaders and caches load)...")
    cb.log("$ " + " ".join(cmd))
    tail: deque[str] = deque(maxlen=25)

    def on_line(line: str) -> None:
        tail.append(line)
        cb.log(line)
        if on_extra:
            on_extra(line)

    res: ProcResult = run_process(
        cmd, timeout=settings.unreal_timeout, on_line=on_line, cancel=cancel,
        env={JOB_ENV: str(job_path)}, stop_when=result_path.exists,
    )
    _check_not_cancelled(cancel if res.cancelled else None)
    if res.timed_out:
        raise PipelineError(f"Unreal did not finish within {settings.unreal_timeout:.0f} s and was stopped. See the log.")
    if res.stopped_early:
        cb.log("Unreal wrote its result but did not quit by itself; it was stopped.")
    if not result_path.exists():
        hint = ""
        joined = "\n".join(tail)
        if "UProject file not found" in joined or "project file" in joined.lower():
            hint = " The editor could not open the project file."
        elif "PythonScriptPlugin" in joined or "py " in joined and "Unknown" in joined:
            hint = " The Python Editor Script plugin may be disabled."
        raise PipelineError(
            f"Unreal exited (code {res.returncode}) without producing a result.{hint}\n"
            f"Last log lines:\n{joined}\nFull log: {log_file}"
        )
    return read_json_result(result_path)


def _guard_editor(env: Environment, cb: Callbacks) -> None:
    if editor_running_on_project(env.project.uproject):
        raise PipelineError(
            f"The Unreal Editor appears to be open on {env.project.name}. Close it first: two editors cannot use the "
            "same project at once."
        )


# ---------------------------------------------------------------- scan

def scan_project(settings: Settings, cb: Callbacks | None = None,
                 cancel: threading.Event | None = None) -> tuple[list[MeshInfo], list[str]]:
    cb = cb or Callbacks()
    env = load_environment(settings)
    cb.log(f"UProject: {env.project.uproject}")
    cb.log(f"Engine:  {env.engine.root} ({env.engine.source})")
    _guard_editor(env, cb)
    work = Path(tempfile.mkdtemp(prefix="m2g_scan_"))
    cb.progress(0, 0)
    try:
        job = {"result_path": str(work / "scan.json"), "include_engine_plugin": settings.include_engine_content}
        data = _run_unreal(env, "unreal_scan.py", job, work, settings, cb, cancel)
        meshes, warnings = parse_scan_result(data)
        for w in warnings:
            cb.log("WARNING: " + w)
        cb.log(f"Found {len(meshes)} Static Mesh(es).")
        cb.progress(1, 1)
        return meshes, warnings
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- export

def export_meshes(settings: Settings, meshes: Sequence[MeshInfo], cb: Callbacks | None = None,
                  cancel: threading.Event | None = None) -> list[MeshResult]:
    cb = cb or Callbacks()
    if not meshes:
        raise PipelineError("No meshes selected.")
    if not settings.out_dir:
        raise PipelineError("Choose an output folder first.")
    env = load_environment(settings)
    blender_path = blender_mod.resolve_blender(settings.blender_path or None)
    version = blender_mod.check_blender_version(blender_path)
    cb.log(f"Blender {version[0]}.{version[1]}.{version[2]} at {blender_path}")
    _guard_editor(env, cb)

    out_dir = Path(settings.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    plans = plan_outputs(meshes, out_dir, settings.layout, settings.policy)

    results: dict[str, MeshResult] = {}
    todo: list[tuple[str, MeshInfo, Path]] = []
    for i, p in enumerate(plans):
        r = MeshResult(p.mesh)
        results[p.mesh.asset_path + f"#{i}"] = r
        if p.path is None:
            r.status, r.message = "skipped", p.note
            cb.status(p.mesh, "skipped", p.note)
        else:
            r.status, r.message = "queued", p.note
            todo.append((f"m{i:04d}", p.mesh, p.path))
            cb.status(p.mesh, "queued", p.note)
            r.glb_path = str(p.path)
    ordered = list(results.values())
    by_id = {fid: (mesh, path) for fid, mesh, path in todo}
    result_for = {fid: ordered[int(fid[1:])] for fid in by_id}
    if not todo:
        return ordered

    slot_materials: dict[str, list[str]] = {}
    total = len(todo) * 2  # export step + convert step per mesh
    done = 0
    cb.progress(0, total)
    work = Path(tempfile.mkdtemp(prefix="m2g_export_"))
    fbx_dir = work / "fbx"
    try:
        # ---- Unreal -> FBX
        def on_extra(line: str) -> None:
            nonlocal done
            m = _EXPORT_OK.search(line)
            if m and m.group(1) in result_for:
                r = result_for[m.group(1)]
                r.status = "exported"
                done += 1
                cb.status(r.mesh, "exported", "FBX exported")
                cb.progress(done, total)
            m = _EXPORT_FAIL.search(line)
            if m and m.group(1) in result_for:
                r = result_for[m.group(1)]
                r.status, r.message = "failed", f"Unreal export failed: {m.group(2)}"
                done += 2
                cb.status(r.mesh, "failed", r.message)
                cb.progress(done, total)

        job = {
            "result_path": str(work / "export.json"),
            "out_dir": str(fbx_dir),
            "assets": [{"asset_path": mesh.asset_path, "file_id": fid} for fid, mesh, _ in todo],
        }
        data = _run_unreal(env, "unreal_export.py", job, work, settings, cb, cancel, on_extra)
        exported = parse_export_result(data)
        if not data.get("complete"):
            cb.log("WARNING: the export script did not finish: " + str(data.get("error", "")).strip()[:500])
        for fid in by_id:
            r, rec = result_for[fid], exported.get(fid)
            if rec is None:
                if r.status != "failed":
                    r.status, r.message = "failed", "Unreal did not report this mesh (export script stopped early)."
                    cb.status(r.mesh, "failed", r.message)
            elif rec.get("ok"):
                r.slots = list(rec.get("slot_names", []))
                slot_materials[fid] = list(rec.get("slot_materials", []))
                cb.log(f"{r.mesh.name}: Unreal slots {r.slots} use materials {slot_materials[fid]}")
                if r.status == "queued":
                    r.status = "exported"
            elif r.status != "failed":
                r.status, r.message = "failed", f"Unreal export failed: {rec.get('error') or 'unknown error'}"
                cb.status(r.mesh, "failed", r.message)
        _check_not_cancelled(cancel)

        # ---- FBX -> GLB (one Blender launch)
        mapping = {fid: {"name": by_id[fid][0].name, "glb": str(by_id[fid][1]),
                         "slot_names": result_for[fid].slots,
                         "slot_materials": slot_materials.get(fid, [])}
                   for fid in by_id if result_for[fid].status == "exported"}
        if mapping:
            mapping_path = work / "mapping.json"
            mapping_path.write_text(json.dumps(mapping), encoding="utf-8")
            cmd = build_blender_command(blender_path, SCRIPTS_DIR / "blender_fbx_to_glb.py", fbx_dir, mapping_path)
            cb.log("$ " + " ".join(cmd))

            def on_blender(line: str) -> None:
                nonlocal done
                cb.log(line)
                parsed = parse_blender_line(line)
                if not parsed or parsed[1] not in result_for:
                    return
                r = result_for[parsed[1]]
                if parsed[0] == "converted":
                    r.status, r.glb_path = "converted", parsed[2]
                    r.message = ""
                    unreal_slots, got = r.slots, parsed[3]
                    r.slots = got
                    if unreal_slots and got and not slots_consistent(unreal_slots, got):
                        r.message = f"material slot names differ from Unreal: {unreal_slots} vs {got}"
                else:
                    r.status, r.message = "failed", f"Blender conversion failed: {parsed[2]}"
                done += 1
                cb.status(r.mesh, r.status, r.message or "GLB written")
                cb.progress(done, total)

            res = run_process(cmd, timeout=settings.blender_timeout, on_line=on_blender, cancel=cancel)
            _check_not_cancelled(cancel if res.cancelled else None)
            if res.timed_out:
                raise PipelineError(f"Blender did not finish within {settings.blender_timeout:.0f} s and was stopped.")
            for fid in mapping:
                r = result_for[fid]
                if r.status == "exported":
                    r.status = "failed"
                    r.message = f"Blender produced no result for this mesh (exit code {res.returncode})."
                    cb.status(r.mesh, "failed", r.message)

        # ---- verify
        for fid in by_id:
            r = result_for[fid]
            if r.status != "converted" or not r.glb_path:
                continue
            r.verify = verify_mesh(r.glb_path, r.mesh)
            cb.verified(r.mesh, r.verify)
            for pr in r.verify.problems:
                cb.log(f"  [{r.mesh.name}] {r.verify.status.value}: {pr}")

        # ---- keep FBX files
        if settings.keep_fbx and settings.fbx_dir:
            keep = Path(settings.fbx_dir).expanduser().resolve()
            for fid, (mesh, glb) in by_id.items():
                src = fbx_dir / f"{fid}.fbx"
                if src.exists():
                    dst = keep / glb.relative_to(out_dir).with_suffix(".fbx")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
            cb.log(f"Intermediate FBX files kept in {keep}")
        cb.progress(total, total)
        return ordered
    finally:
        shutil.rmtree(work, ignore_errors=True)


def summarize(results: Sequence[MeshResult]) -> dict:
    ok = [r for r in results if r.status == "converted"]
    failed = [r for r in results if r.status == "failed"]
    skipped = [r for r in results if r.status == "skipped"]
    mism = [r for r in ok if r.verify and r.verify.status.value == "Mismatch"]
    warn = [r for r in ok if r.verify and r.verify.status.value == "Warning"]
    return {"succeeded": len(ok), "failed": len(failed), "skipped": len(skipped),
            "mismatches": mism, "warnings": warn, "failed_results": failed}


def format_summary(results: Sequence[MeshResult]) -> str:
    s = summarize(results)
    lines = [f"Exported {s['succeeded']} mesh(es); {s['failed']} failed; {s['skipped']} skipped."]
    for r in s["failed_results"]:
        lines.append(f"  FAILED   {r.mesh.name}: {r.message}")
    for r in s["mismatches"]:
        lines.append(f"  MISMATCH {r.mesh.name}: " + "; ".join(r.verify.problems))
    for r in s["warnings"]:
        lines.append(f"  WARNING  {r.mesh.name}: " + "; ".join(r.verify.problems))
    return "\n".join(lines)
