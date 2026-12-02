"""End-to-end orchestration test with FAKE Unreal and Blender executables (no real launches)."""
import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from glbbuilder import POS, TRIS, build_glb  # noqa: E402

from ue_mesh_to_glb.core.engine import editor_cmd_path  # noqa: E402
from ue_mesh_to_glb.core.models import CollisionPolicy, Layout, MeshInfo, Settings, VerifyStatus  # noqa: E402
from ue_mesh_to_glb.core.pipeline import export_meshes, scan_project  # noqa: E402

pytestmark = pytest.mark.skipif(os.name == "nt", reason="fake tools are shell scripts")

FAKE_UE = '''
import json, os, sys
print("LogInit: ARGS " + " ".join(sys.argv[1:]))
job = json.load(open(os.environ["UE_MESH2GLB_JOB"]))
if "assets" in job:
    os.makedirs(job["out_dir"], exist_ok=True)
    res = []
    for a in job["assets"]:
        ok = "Broken" not in a["asset_path"]
        if ok:
            open(os.path.join(job["out_dir"], a["file_id"] + ".fbx"), "w").write("fbx")
            print("LogPython: M2G_EXPORT_OK " + a["file_id"])
        else:
            print("LogPython: Error: M2G_EXPORT_FAIL %s exporter said no" % a["file_id"])
        res.append({"file_id": a["file_id"], "asset_path": a["asset_path"], "ok": ok, "slot_names": ["M_A"], "error": "" if ok else "exporter said no"})
    json.dump({"complete": True, "results": res}, open(job["result_path"], "w"))
else:
    meshes = [
      {"asset_path": "/Game/A/SM_One", "name": "SM_One", "triangles": 2, "vertices": 4, "material_slots": 1, "bounds_cm": [100, 200, 300], "slot_names": ["M_A"]},
      {"asset_path": "/Game/B/SM_Broken", "name": "SM_Broken", "triangles": 2, "vertices": 4, "material_slots": 1, "bounds_cm": [100, 200, 300], "slot_names": ["M_A"]},
      {"asset_path": "/Game/B/SM_Wrong", "name": "SM_Wrong", "triangles": 99, "vertices": 4, "material_slots": 1, "bounds_cm": [100, 200, 300], "slot_names": ["M_A"]},
    ]
    json.dump({"complete": True, "meshes": meshes, "warnings": []}, open(job["result_path"], "w"))
'''

FAKE_BLENDER = '''
import json, os, sys
sys.path.insert(0, %r)
if "--version" in sys.argv:
    print("Blender 4.2.0"); sys.exit(0)
from glbbuilder import build_glb, POS, TRIS
fbx_dir, mapping = sys.argv[sys.argv.index("--") + 1:][:2]
for fid, info in json.load(open(mapping)).items():
    assert os.path.exists(os.path.join(fbx_dir, fid + ".fbx"))
    os.makedirs(os.path.dirname(info["glb"]), exist_ok=True)
    open(info["glb"], "wb").write(build_glb(POS, TRIS))
    print("CONVERTED %%s -> %%s slots: %%s" %% (fid, info["glb"], json.dumps(["M_A"])))
'''


def make_exe(path: Path, body: str):
    py = path.with_suffix(".py")
    py.write_text(body)
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py}" "$@"\n')
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def env(tmp_path, monkeypatch):
    proj = tmp_path / "Proj"
    proj.mkdir()
    (proj / "Proj.uproject").write_text(json.dumps({"EngineAssociation": "5.7", "Plugins": [{"Name": "PythonScriptPlugin", "Enabled": True}]}))
    ue = tmp_path / "UE"
    cmd = editor_cmd_path(ue)
    cmd.parent.mkdir(parents=True)
    make_exe(cmd, FAKE_UE)
    blender = tmp_path / "blender"
    make_exe(blender, FAKE_BLENDER % str(Path(__file__).parent))
    return Settings(project_dir=str(proj), engine_override=str(ue), blender_path=str(blender), out_dir=str(tmp_path / "out"))


def test_scan_with_fake_unreal(env):
    meshes, warnings = scan_project(env)
    assert [m.name for m in meshes] == ["SM_One", "SM_Broken", "SM_Wrong"]


def test_export_end_to_end_with_fakes(env, tmp_path):
    meshes, _ = scan_project(env)
    env.keep_fbx, env.fbx_dir = True, str(tmp_path / "fbx")
    events = []
    from ue_mesh_to_glb.core.pipeline import Callbacks
    cb = Callbacks(status=lambda m, s, msg: events.append((m.name, s)))
    results = export_meshes(env, meshes, cb)
    by = {r.mesh.name: r for r in results}
    assert by["SM_One"].status == "converted" and by["SM_One"].verify.status == VerifyStatus.VERIFIED
    assert (tmp_path / "out" / "A" / "SM_One.glb").exists()
    assert by["SM_Broken"].status == "failed" and "exporter said no" in by["SM_Broken"].message
    assert by["SM_Wrong"].status == "converted" and by["SM_Wrong"].verify.status == VerifyStatus.MISMATCH
    assert ("SM_One", "queued") in events and ("SM_One", "exported") in events
    assert (tmp_path / "fbx" / "A" / "SM_One.fbx").exists()


def test_flat_layout_collision_skip(env, tmp_path):
    env.layout, env.policy = Layout.FLAT, CollisionPolicy.SKIP
    ms = [MeshInfo("/Game/A/SM_One", "SM_One", 2, 4, 1, (100, 200, 300)),
          MeshInfo("/Game/B/SM_One", "SM_One", 2, 4, 1, (100, 200, 300))]
    results = export_meshes(env, ms)
    assert [r.status for r in results] == ["converted", "skipped"]
    assert (tmp_path / "out" / "SM_One.glb").exists()


def _scan_args(env):
    from ue_mesh_to_glb.core.pipeline import Callbacks
    lines = []
    meshes, _ = scan_project(env, Callbacks(log=lines.append))
    return meshes, next(l for l in lines if l.startswith("LogInit: ARGS ")), lines


def test_enabled_python_plugin_needs_no_flag(env):
    meshes, args, _ = _scan_args(env)
    assert meshes and "-EnablePlugins" not in args


def test_unlisted_python_plugin_is_enabled_for_the_run_only(env):
    proj = Path(env.project_dir) / "Proj.uproject"
    proj.write_text(json.dumps({"EngineAssociation": "5.7"}))
    meshes, args, lines = _scan_args(env)
    assert meshes and "-EnablePlugins=PythonScriptPlugin" in args
    assert any("for this run only" in l for l in lines)
    assert json.loads(proj.read_text()) == {"EngineAssociation": "5.7"}  # project untouched


def test_disabled_python_plugin_stops_early(env):
    proj = Path(env.project_dir) / "Proj.uproject"
    proj.write_text(json.dumps({"EngineAssociation": "5.7", "Plugins": [{"Name": "PythonScriptPlugin", "Enabled": False}]}))
    from ue_mesh_to_glb.core.errors import ProjectError
    with pytest.raises(ProjectError, match="explicitly disables"):
        scan_project(env)


def test_cancel_before_start_kills_nothing_and_raises(env):
    import threading
    from ue_mesh_to_glb.core.errors import Cancelled
    ev = threading.Event(); ev.set()
    with pytest.raises(Cancelled):
        scan_project(env, cancel=ev)
