"""Command-line entry point: the same jobs as the window, on a project folder (one with a uemesh2glb.json).

  ue-mesh-to-glb new DIR --source PATH [--export-folder glb] [--layout keep|flat] [--if-exists suffix|skip|overwrite]
  ue-mesh-to-glb scan DIR                       (scan the source; the result is saved in the project)
  ue-mesh-to-glb export DIR (--ticked | --all | --select PATTERN ...) [--rescan]
  ue-mesh-to-glb info DIR
  ue-mesh-to-glb enable-python DIR              (turn on the Python Editor Script Plugin in the source .uproject)

Machine-specific paths are options or environment variables, never stored in the project:
--engine (or $UE_ROOT) and --blender (or $BLENDER_PATH).
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import sys
import threading
from pathlib import Path

from .core import blender as blender_mod
from .core.errors import Cancelled, ToolError
from .core.models import CollisionPolicy, Layout, MeshInfo
from .core.outputs import plan_outputs
from .core.pipeline import (SCRIPTS_DIR, Callbacks, build_blender_command, build_unreal_command, export_meshes,
                            format_summary, load_environment, run_only_plugins, scan_project, summarize)
from .core.project import Project, ProjectSettings
from .core.uproject import enable_python_plugin

OLD_USAGE = (
    "The command line now works on projects: a folder with a uemesh2glb.json that names the Unreal project and "
    "holds the exports.\n"
    "  Create one:   ue-mesh-to-glb new MyExports --source /path/to/UnrealProject\n"
    "  Then:         ue-mesh-to-glb scan MyExports\n"
    "                ue-mesh-to-glb export MyExports --all"
)


def _machine(p: argparse.ArgumentParser) -> None:
    p.add_argument("--engine", default="", help="Unreal Engine root for this machine (overrides EngineAssociation "
                                                "and $UE_ROOT)")
    p.add_argument("--skip-plugin-check", action="store_true",
                   help="run even if the .uproject explicitly disables PythonScriptPlugin")
    p.add_argument("--dry-run", action="store_true", help="print the commands that would run; launch nothing")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="ue-mesh-to-glb",
                                 description="Export Unreal Static Meshes to GLB (Unreal -> FBX -> Blender -> GLB).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    nw = sub.add_parser("new", help="create a project folder for an Unreal project")
    nw.add_argument("dir", help="project folder (created if needed)")
    nw.add_argument("--source", required=True, help="the Unreal project: its folder or its .uproject")
    nw.add_argument("--export-folder", default="glb", help="folder inside the project for the GLBs (default: glb)")
    nw.add_argument("--layout", choices=[l.value for l in Layout], default="keep")
    nw.add_argument("--if-exists", choices=[p.value for p in CollisionPolicy], default="suffix",
                    help="what to do when a GLB with the same name exists")
    nw.add_argument("--include-engine-content", action="store_true", help="also scan engine and plugin content")
    nw.add_argument("--keep-fbx", action="store_true", help="keep the intermediate FBX files (in DIR/fbx)")

    sc = sub.add_parser("scan", help="list the source's Static Meshes and save the list in the project")
    sc.add_argument("dir", help="project folder")
    _machine(sc)

    ex = sub.add_parser("export", help="export meshes to the project's export folder")
    ex.add_argument("dir", help="project folder")
    which = ex.add_mutually_exclusive_group()
    which.add_argument("--ticked", action="store_true", help="export the meshes ticked in the project (default)")
    which.add_argument("--all", action="store_true", help="export every mesh")
    which.add_argument("--select", nargs="+", default=[], metavar="PATTERN",
                       help="mesh name or /Game path patterns (wildcards allowed, e.g. 'SM_Number*' '/Game/Meshes/*')")
    ex.add_argument("--rescan", action="store_true", help="scan again first instead of using the saved scan")
    ex.add_argument("--blender", default="", help="path to Blender (default: $BLENDER_PATH or auto-detected)")
    _machine(ex)

    inf = sub.add_parser("info", help="show a project's source, settings, last scan and exports")
    inf.add_argument("dir", help="project folder")

    en = sub.add_parser("enable-python", help="enable the Python Editor Script Plugin in the project's source "
                                              ".uproject (the original is kept as .uproject.bak)")
    en.add_argument("dir", help="project folder")
    return ap


def select_meshes(meshes: list[MeshInfo], patterns: list[str], select_all: bool) -> list[MeshInfo]:
    if select_all:
        return list(meshes)
    return [m for m in meshes
            if any(fnmatch.fnmatchcase(m.name, p) or fnmatch.fnmatchcase(m.asset_path, p) for p in patterns)]


def _fmt(v) -> str:
    return "?" if v is None else str(v)


def print_table(meshes: list[MeshInfo]) -> None:
    print(f"{'Name':32} {'Tris':>8} {'Verts':>8} {'Slots':>5}  {'Bounds (cm)':24} Path")
    for m in meshes:
        b = "?" if m.bounds_cm is None else " x ".join(f"{x:.1f}" for x in m.bounds_cm)
        print(f"{m.name[:32]:32} {_fmt(m.triangles):>8} {_fmt(m.vertices):>8} {_fmt(m.material_slots):>5}  {b:24} "
              f"{m.asset_path}")
    print(f"{len(meshes)} mesh(es)")


def _settings(project: Project, args: argparse.Namespace):
    s = project.pipeline_settings(blender_path=getattr(args, "blender", "") or os.environ.get("BLENDER_PATH", ""),
                                  engine_override=getattr(args, "engine", ""))
    s.skip_plugin_check = getattr(args, "skip_plugin_check", False)
    return s


def _unreal_cmd(settings, script: str) -> str:
    env = load_environment(settings)
    return "$ " + " ".join(build_unreal_command(env.engine.editor_cmd, env.project.uproject, SCRIPTS_DIR / script,
                                                Path("<tmp>/unreal.log"), run_only_plugins(env.project)))


def _scan(project: Project, args, cb, cancel) -> list[MeshInfo]:
    meshes, warnings = scan_project(_settings(project, args), cb, cancel)
    project.record_scan(meshes, warnings)
    adopted = project.adopt_existing(meshes)
    project.save()
    if adopted:
        print(f"Found {adopted} GLB(s) from earlier exports in {project.export_dir}.")
    return meshes


def cmd_new(args) -> int:
    s = ProjectSettings(export_folder=args.export_folder, layout=Layout(args.layout),
                        if_exists=CollisionPolicy(args.if_exists), include_engine_content=args.include_engine_content,
                        keep_fbx=args.keep_fbx)
    p = Project.create(args.dir, args.source, s)
    print(f"Created project {p.folder}")
    print(f"  source:  {p.source_path()}")
    print(f"  exports: {p.export_dir}")
    print(f"Next: ue-mesh-to-glb scan {args.dir}")
    return 0


def cmd_info(args) -> int:
    p = Project.open(args.dir)
    s = p.settings
    print(f"Project  {p.folder}")
    print(f"Source   {p.source_path() or p.source_label() + '  (NOT FOUND)'}")
    print(f"Exports  {p.export_dir}  (layout {s.layout.value}, if a file exists: {s.if_exists.value})")
    at = p.scanned_at
    print(f"Scan     {len(p.scan_meshes)} mesh(es)" + (f", {at.isoformat(timespec='minutes')}" if at else
                                                       " (not scanned yet)"))
    results: dict[str, int] = {}
    for rec in p.exports.values():
        results[rec.get("result", "?")] = results.get(rec.get("result", "?"), 0) + 1
    print(f"Ticked   {len(p.ticked)}")
    print("Exported " + (", ".join(f"{n} {k}" for k, n in sorted(results.items())) or "nothing yet"))
    return 0


def cmd_enable_python(args) -> int:
    proj = Project.open(args.dir).load_source()
    if proj.python_plugin_enabled:
        print(f"{proj.uproject.name} already enables the Python Editor Script Plugin.")
        return 0
    backup = enable_python_plugin(proj)
    print(f"Enabled the Python Editor Script Plugin in {proj.uproject} (original saved as {backup.name}).")
    return 0


def cmd_scan(args, cb, cancel) -> int:
    p = Project.open(args.dir)
    if args.dry_run:
        print(_unreal_cmd(_settings(p, args), "unreal_scan.py"))
        return 0
    print_table(_scan(p, args, cb, cancel))
    return 0


def cmd_export(args, cb, cancel) -> int:
    p = Project.open(args.dir)
    settings = _settings(p, args)
    meshes = p.scan_meshes
    if args.rescan or not meshes:
        if args.dry_run:
            print("A real run would scan first with:")
            print(_unreal_cmd(settings, "unreal_scan.py"))
            return 0
        if not meshes:
            print("The project has not been scanned yet; scanning first.", file=sys.stderr)
        meshes = _scan(p, args, cb, cancel)
    if args.all or args.select:
        chosen = select_meshes(meshes, args.select, args.all)
    else:
        ticked = set(p.ticked)
        chosen = [m for m in meshes if m.asset_path in ticked]
        if not chosen:
            print("No meshes are ticked in this project. Tick some in the app, or use --all / --select PATTERN.",
                  file=sys.stderr)
            return 2
    if not chosen:
        print("No meshes matched the selection.", file=sys.stderr)
        return 2

    if args.dry_run:
        blender = blender_mod.resolve_blender(settings.blender_path or None)
        print(f"Would export {len(chosen)} mesh(es):")
        for plan in plan_outputs(chosen, Path(settings.out_dir), settings.layout, settings.policy):
            print(f"  {plan.mesh.asset_path} -> {plan.path or 'SKIPPED'} {('(' + plan.note + ')') if plan.note else ''}")
        print(_unreal_cmd(settings, "unreal_export.py"))
        print("$", " ".join(build_blender_command(blender, SCRIPTS_DIR / "blender_fbx_to_glb.py", Path("<tmp>/fbx"),
                                                  Path("<tmp>/mapping.json"))))
        return 0

    results = export_meshes(settings, chosen, cb, cancel)
    p.record_export(results)
    p.save()
    print()
    print(format_summary(results))
    s = summarize(results)
    return 0 if not s["failed"] and not s["mismatches"] else 1


def run(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--project" in argv or "--out" in argv:
        print(OLD_USAGE, file=sys.stderr)
        return 2
    args = build_parser().parse_args(argv)
    if args.cmd == "new":
        return cmd_new(args)
    if args.cmd == "info":
        return cmd_info(args)
    if args.cmd == "enable-python":
        return cmd_enable_python(args)
    cb = Callbacks(log=lambda s: print(s, file=sys.stderr, flush=True),
                   status=lambda m, st, msg: print(f"[{st:9}] {m.name}" + (f": {msg}" if msg else ""), flush=True))
    cancel = threading.Event()
    return cmd_scan(args, cb, cancel) if args.cmd == "scan" else cmd_export(args, cb, cancel)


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
