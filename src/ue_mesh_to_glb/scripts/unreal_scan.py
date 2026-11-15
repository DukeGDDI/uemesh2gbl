"""Runs INSIDE the Unreal editor (headless). Lists Static Meshes and writes a JSON file.

Job file path comes from the UE_MESH2GLB_JOB environment variable:
  {"result_path": "...", "include_engine_plugin": false}
Result JSON: {"complete": true, "unreal_version": "...", "meshes": [...], "warnings": [...]}
Every statistic is optional: if this engine version cannot give it, it is left null (shown as '?').
"""
import json
import os
import traceback

import unreal

JOB = json.load(open(os.environ["UE_MESH2GLB_JOB"], encoding="utf-8"))
RESULT = JOB["result_path"]
warnings = []
strategies_used = {}


def log(msg):
    unreal.log("M2G " + msg)


def write_result(payload):
    tmp = RESULT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1)
    os.replace(tmp, RESULT)


def wait_for_registry(ar, roots):
    try:
        ar.scan_paths_synchronous(roots, True)
    except Exception as e:
        warnings.append("scan_paths_synchronous failed: %r" % (e,))
    try:
        ar.wait_for_completion()
    except Exception as e:
        warnings.append("wait_for_completion unavailable: %r" % (e,))


def mesh_roots(include_all):
    if not include_all:
        return ["/Game"]
    roots = set()
    for p in ar.get_all_cached_paths():
        parts = str(p).strip("/").split("/")
        if parts and parts[0]:
            roots.add("/" + parts[0])
    return sorted(roots)


def count_triangles(mesh):
    """Try several APIs; return None if none works on this engine version."""
    for attr in ("get_num_triangles",):
        fn = getattr(mesh, attr, None)
        if fn:
            try:
                n = int(fn(0))
                strategies_used["triangles"] = attr
                return n
            except Exception:
                pass
    try:
        sub = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
        fn = getattr(sub, "get_number_triangles", None)
        if fn:
            n = int(fn(mesh, 0))
            strategies_used["triangles"] = "StaticMeshEditorSubsystem.get_number_triangles"
            return n
    except Exception:
        pass
    try:
        # Geometry Script (needs the GeometryScripting plugin)
        opts = unreal.GeometryScriptCopyMeshFromAssetOptions()
        lod = unreal.GeometryScriptMeshReadLOD(unreal.GeometryScriptLODType.MAX_AVAILABLE, 0)
        dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(mesh, opts, lod)
        n = int(unreal.GeometryScript_MeshQueries.get_triangle_count(dm)) if hasattr(
            unreal, "GeometryScript_MeshQueries") else int(dm.get_triangle_count())
        strategies_used["triangles"] = "GeometryScript"
        return n
    except Exception:
        pass
    return None


def count_vertices(mesh):
    try:
        sub = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
        strategies_used["vertices"] = "StaticMeshEditorSubsystem.get_number_verts"
        return int(sub.get_number_verts(mesh, 0))
    except Exception:
        pass
    try:
        strategies_used["vertices"] = "EditorStaticMeshLibrary.get_number_verts"
        return int(unreal.EditorStaticMeshLibrary.get_number_verts(mesh, 0))
    except Exception:
        return None


def source_triangles(mesh):
    """Triangles of the imported source model. Differs from LOD0 when a Nanite fallback is simplified."""
    try:
        return int(mesh.get_static_mesh_description(0).get_triangle_count())
    except Exception:
        return None


def bounds_cm(mesh):
    try:
        b = mesh.get_bounds()
        e = b.box_extent
        return [float(e.x) * 2.0, float(e.y) * 2.0, float(e.z) * 2.0]
    except Exception:
        return None


def is_nanite(mesh):
    try:
        return bool(mesh.get_editor_property("nanite_settings").enabled)
    except Exception:
        return False


def describe(asset_data):
    pkg = str(asset_data.package_name)
    d = {"asset_path": pkg, "name": str(asset_data.asset_name), "triangles": None, "vertices": None,
         "material_slots": None, "bounds_cm": None, "slot_names": [], "nanite": False,
         "source_triangles": None}
    try:
        mesh = asset_data.get_asset()
    except Exception as e:
        warnings.append("%s: could not load: %r" % (pkg, e))
        return d
    try:
        names = [str(s.material_slot_name) for s in mesh.static_materials]
        d["slot_names"] = names
        d["material_slots"] = len(names)
    except Exception:
        pass
    d["triangles"] = count_triangles(mesh)
    d["vertices"] = count_vertices(mesh)
    d["bounds_cm"] = bounds_cm(mesh)
    d["nanite"] = is_nanite(mesh)
    d["source_triangles"] = source_triangles(mesh)
    return d


try:
    ar = unreal.AssetRegistryHelpers.get_asset_registry()
    roots = mesh_roots(False)
    wait_for_registry(ar, roots)
    if JOB.get("include_engine_plugin"):
        roots = mesh_roots(True)
    meshes = []
    for root in roots:
        for a in ar.get_assets_by_path(root, recursive=True):
            if str(a.asset_class_path.asset_name) == "StaticMesh":
                meshes.append(describe(a))
    meshes.sort(key=lambda m: m["asset_path"])
    for key in ("triangles", "vertices", "bounds_cm"):
        if meshes and all(m[key] is None for m in meshes):
            warnings.append("This engine version did not provide '%s' for any mesh; shown as '?'." % key)
    write_result({"complete": True, "unreal_version": str(unreal.SystemLibrary.get_engine_version()),
                  "meshes": meshes, "warnings": warnings, "strategies": strategies_used})
    log("SCAN_DONE %d meshes" % len(meshes))
except Exception:
    err = traceback.format_exc()
    unreal.log_error("M2G SCAN_FAILED " + err)
    write_result({"complete": False, "error": err, "meshes": [], "warnings": warnings})
finally:
    try:
        unreal.SystemLibrary.execute_console_command(None, "QUIT_EDITOR")
    except Exception:
        pass
