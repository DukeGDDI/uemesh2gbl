"""Command-line entry point: the same job as the UI, without the window.

  ue-mesh-to-glb scan   --project DIR [--engine DIR] [--include-engine-content] [--json FILE]
  ue-mesh-to-glb export --project DIR --out DIR (--all | --select PATTERN ...) [--scan-json FILE] [options]
  ue-mesh-to-glb enable-python --project DIR   (turn on the Python Editor Script Plugin in the .uproject)
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import sys
import threading
from pathlib import Path

from .core import blender as blender_mod
from .core.errors import Cancelled, ToolError
from .core.models import CollisionPolicy, Layout, MeshInfo, Settings
from .core.outputs import plan_outputs
from .core.pipeline import (SCRIPTS_DIR, Callbacks, build_blender_command, build_unreal_command, export_meshes,
                            format_summary, load_environment, run_only_plugins, scan_project, summarize)
from .core.project import enable_python_plugin, load_project


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--project", required=True, help="folder containing the .uproject (or the .uproject itself)")
    p.add_argument("--engine", default="", help="Unreal Engine root (overrides EngineAssociation and $UE_ROOT)")
    p.add_argument("--include-engine-content", action="store_true", help="also scan engine and plugin content")
    p.add_argument("--skip-plugin-check", action="store_true",
                   help="run even if the .uproject explicitly disables PythonScriptPlugin")
    p.add_argument("--dry-run", action="store_true", help="print the commands that would run; launch nothing")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="ue-mesh-to-glb", description="Export Unreal Static Meshes to GLB (Unreal -> FBX -> Blender -> GLB).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sc = sub.add_parser("scan", help="list the Static Meshes in a project")
    _common(sc)
    sc.add_argument("--json", help="write the scan result to this JSON file (reusable with export --scan-json)")

    ex = sub.add_parser("export", help="export meshes to GLB")
    _common(ex)
    ex.add_argument("--out", required=True, help="output folder")
    ex.add_argument("--layout", choices=[l.value for l in Layout], default="keep")
    ex.add_argument("--policy", choices=[p.value for p in CollisionPolicy], default="suffix",
                    help="what to do when two meshes map to the same file name")
    ex.add_argument("--all", action="store_true", help="export every mesh found")
    ex.add_argument("--select", nargs="+", default=[], metavar="PATTERN",
                    help="mesh name or /Game path patterns (wildcards allowed, e.g. 'SM_Number*' '/Game/Meshes/*')")
    ex.add_argument("--scan-json", help="use a previous scan result instead of scanning again")
    ex.add_argument("--blender", default="", help="path to Blender (auto-detected if omitted)")
    ex.add_argument("--keep-fbx", metavar="DIR", help="keep the intermediate FBX files in this folder")

    en = sub.add_parser("enable-python", help="enable the Python Editor Script Plugin in the .uproject "
                                              "(the original is kept as .uproject.bak)")
    en.add_argument("--project", required=True, help="folder containing the .uproject (or the .uproject itself)")
    return ap


def settings_from_args(a: argparse.Namespace) -> Settings:
    s = Settings(project_dir=a.project, engine_override=a.engine, include_engine_content=a.include_engine_content,
                 skip_plugin_check=a.skip_plugin_check)
    if a.cmd == "export":
        s.out_dir = a.out
        s.layout = Layout(a.layout)
        s.policy = CollisionPolicy(a.policy)
        s.blender_path = a.blender
        if a.keep_fbx:
            s.keep_fbx, s.fbx_dir = True, a.keep_fbx
    return s


def select_meshes(meshes: list[MeshInfo], patterns: list[str], select_all: bool) -> list[MeshInfo]:
    if select_all:
        return list(meshes)
    out = []
    for m in meshes:
        if any(fnmatch.fnmatchcase(m.name, p) or fnmatch.fnmatchcase(m.asset_path, p) for p in patterns):
            out.append(m)
    return out


def _fmt(v) -> str:
    return "?" if v is None else str(v)


def print_table(meshes: list[MeshInfo]) -> None:
    print(f"{'Name':32} {'Tris':>8} {'Verts':>8} {'Slots':>5}  {'Bounds (cm)':24} Path")
    for m in meshes:
        b = "?" if m.bounds_cm is None else " x ".join(f"{x:.1f}" for x in m.bounds_cm)
        print(f"{m.name[:32]:32} {_fmt(m.triangles):>8} {_fmt(m.vertices):>8} {_fmt(m.material_slots):>5}  {b:24} {m.asset_path}")
    print(f"{len(meshes)} mesh(es)")


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "enable-python":
        proj = load_project(args.project)
        if proj.python_plugin_enabled:
            print(f"{proj.uproject.name} already enables the Python Editor Script Plugin.")
            return 0
        backup = enable_python_plugin(proj)
        print(f"Enabled the Python Editor Script Plugin in {proj.uproject} (original saved as {backup.name}).")
        return 0
    settings = settings_from_args(args)
    cb = Callbacks(log=lambda s: print(s, file=sys.stderr, flush=True),
                   status=lambda m, st, msg: print(f"[{st:9}] {m.name}" + (f": {msg}" if msg else ""), flush=True))
    cancel = threading.Event()

    if args.cmd == "scan":
        if args.dry_run:
            env = load_environment(settings)
            print("$", " ".join(build_unreal_command(env.engine.editor_cmd, env.project.uproject,
                                                       SCRIPTS_DIR / "unreal_scan.py", Path("<tmp>/unreal.log"),
                                                       run_only_plugins(env.project))))
            return 0
        meshes, _ = scan_project(settings, cb, cancel)
        print_table(meshes)
        if args.json:
            Path(args.json).write_text(json.dumps({"meshes": [m.to_dict() for m in meshes]}, indent=1), encoding="utf-8")
            print(f"Scan saved to {args.json}")
        return 0

    # export
    if not args.all and not args.select:
        print("Nothing to export: pass --all or --select PATTERN ...", file=sys.stderr)
        return 2
    if args.scan_json:
        data = json.loads(Path(args.scan_json).read_text(encoding="utf-8"))
        meshes = [MeshInfo.from_dict(m) for m in data["meshes"]]
    elif args.dry_run:
        env = load_environment(settings)
        print("No --scan-json given; a real run would scan first with:")
        print("$", " ".join(build_unreal_command(env.engine.editor_cmd, env.project.uproject,
                                                   SCRIPTS_DIR / "unreal_scan.py", Path("<tmp>/unreal.log"),
                                                   run_only_plugins(env.project))))
        return 0
    else:
        meshes, _ = scan_project(settings, cb, cancel)
    chosen = select_meshes(meshes, args.select, args.all)
    if not chosen:
        print("No meshes matched the selection.", file=sys.stderr)
        return 2

    if args.dry_run:
        env = load_environment(settings)
        blender = blender_mod.resolve_blender(settings.blender_path or None)
        print(f"Would export {len(chosen)} mesh(es):")
        for p in plan_outputs(chosen, Path(settings.out_dir).resolve(), settings.layout, settings.policy):
            print(f"  {p.mesh.asset_path} -> {p.path or 'SKIPPED'} {('(' + p.note + ')') if p.note else ''}")
        print("$", " ".join(build_unreal_command(env.engine.editor_cmd, env.project.uproject,
                                                   SCRIPTS_DIR / "unreal_export.py", Path("<tmp>/unreal.log"),
                                                   run_only_plugins(env.project))))
        print("$", " ".join(build_blender_command(blender, SCRIPTS_DIR / "blender_fbx_to_glb.py", Path("<tmp>/fbx"), Path("<tmp>/mapping.json"))))
        return 0

    results = export_meshes(settings, chosen, cb, cancel)
    print()
    print(format_summary(results))
    s = summarize(results)
    return 0 if not s["failed"] and not s["mismatches"] else 1


def main(argv: list[str] | None = None) -> int:
    try:
        return run(argv)
    except Cancelled:
        print("Cancelled.", file=sys.stderr)
        return 130
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except ToolError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
