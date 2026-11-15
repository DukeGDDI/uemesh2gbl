"""Runs INSIDE the Unreal editor (headless). Exports the chosen Static Meshes to FBX.

UE_MESH2GLB_JOB -> {"result_path": "...", "out_dir": "...", "assets": [{"asset_path": "...", "file_id": "m0001"}]}
Result JSON: {"complete": true, "results": [{"file_id", "asset_path", "ok", "slot_names", "error"}]}
Progress lines (parsed by the tool): "M2G_EXPORT_OK <file_id>" / "M2G_EXPORT_FAIL <file_id> <reason>".
We use Unreal's FBX exporter on purpose: its glTF exporter writes corrupt index buffers on some meshes.
"""
import json
import os
import traceback

import unreal

JOB = json.load(open(os.environ["UE_MESH2GLB_JOB"], encoding="utf-8"))
RESULT = JOB["result_path"]
OUT = JOB["out_dir"]
os.makedirs(OUT, exist_ok=True)
results = []


def write_result(complete, error=None):
    payload = {"complete": complete, "results": results}
    if error:
        payload["error"] = error
    tmp = RESULT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1)
    os.replace(tmp, RESULT)


try:
    ar = unreal.AssetRegistryHelpers.get_asset_registry()
    try:
        ar.wait_for_completion()
    except Exception:
        pass
    for item in JOB["assets"]:
        fid, path = item["file_id"], item["asset_path"]
        rec = {"file_id": fid, "asset_path": path, "ok": False, "slot_names": [], "slot_materials": [], "error": ""}
        try:
            mesh = unreal.load_asset(path)
            if mesh is None:
                raise RuntimeError("asset could not be loaded")
            rec["slot_names"] = [str(s.material_slot_name) for s in mesh.static_materials]
            rec["slot_materials"] = [s.material_interface.get_name() if s.material_interface else ""
                                     for s in mesh.static_materials]
            fbx = os.path.join(OUT, fid + ".fbx")
            task = unreal.AssetExportTask()
            task.object = mesh
            task.filename = fbx
            task.automated = True
            task.prompt = False
            task.replace_identical = True
            task.exporter = unreal.StaticMeshExporterFBX()
            ok = bool(unreal.Exporter.run_asset_export_task(task))
            if not ok or not os.path.exists(fbx):
                raise RuntimeError("Unreal's FBX exporter reported failure")
            rec["ok"] = True
            unreal.log("M2G_EXPORT_OK " + fid)
        except Exception as e:
            rec["error"] = str(e)
            unreal.log_error("M2G_EXPORT_FAIL %s %s" % (fid, e))
        results.append(rec)
        write_result(False)  # progress snapshot; final write marks complete
    write_result(True)
except Exception:
    err = traceback.format_exc()
    unreal.log_error("M2G_EXPORT_ABORT " + err)
    write_result(False, err)
finally:
    try:
        unreal.SystemLibrary.execute_console_command(None, "QUIT_EDITOR")
    except Exception:
        pass
