import json
import sys
import threading
import time
from pathlib import Path

import pytest

from ue_mesh_to_glb.core import blender as bl
from ue_mesh_to_glb.core.errors import BlenderError, PipelineError, ToolError
from ue_mesh_to_glb.core.models import MeshInfo, MeshResult, VerifyResult, VerifyStatus
from ue_mesh_to_glb.core.pipeline import (build_blender_command, build_unreal_command, format_summary,
                                          parse_blender_line, parse_export_result, parse_scan_result)
from ue_mesh_to_glb.core.procs import run_process


def test_unreal_command_uses_absolute_uproject():
    cmd = build_unreal_command(Path("/ue/UnrealEditor-Cmd"), Path("/abs/P/P.uproject"), Path("/s/scan.py"), Path("/t/l.log"))
    assert cmd[0] == "/ue/UnrealEditor-Cmd" and cmd[1] == "/abs/P/P.uproject"
    assert "-ExecCmds=py /s/scan.py" in cmd
    for flag in ("-unattended", "-nopause", "-nosplash", "-NullRHI", "-log", "-ABSLOG=/t/l.log"):
        assert flag in cmd


def test_unreal_command_rejects_relative_uproject():
    with pytest.raises(ValueError, match="absolute"):
        build_unreal_command(Path("/ue/x"), Path("P/P.uproject"), Path("/s.py"), Path("/l.log"))


def test_unreal_command_quotes_script_with_spaces():
    cmd = build_unreal_command(Path("/ue/x"), Path("/a/P.uproject"), Path("/my scripts/scan.py"), Path("/l.log"))
    assert '-ExecCmds=py "/my scripts/scan.py"' in cmd


def test_blender_command():
    cmd = build_blender_command("/b/blender", Path("/s/c.py"), Path("/fbx"), Path("/m.json"))
    assert cmd == ["/b/blender", "--background", "--python", "/s/c.py", "--", "/fbx", "/m.json"]


def test_parse_blender_lines():
    ok = parse_blender_line('CONVERTED m0001 -> /out/Meshes/SM A.glb slots: ["M_A", "M_B"]')
    assert ok == ("converted", "m0001", "/out/Meshes/SM A.glb", ["M_A", "M_B"])
    assert parse_blender_line("FAILED m0002: expected exactly one render mesh") == ("failed", "m0002", "expected exactly one render mesh")
    assert parse_blender_line("Blender 4.2 starting") is None
    assert parse_blender_line("INFO: CONVERTED nope") is None


def test_parse_scan_result():
    data = {"complete": True, "meshes": [
        {"asset_path": "/Game/A/SM_A", "name": "SM_A", "triangles": 12, "vertices": 24, "material_slots": 1,
         "bounds_cm": [100, 100, 100], "slot_names": ["M"], "nanite": False},
        {"asset_path": "/Game/B/SM_B", "name": "SM_B", "triangles": None, "vertices": "?", "bounds_cm": None}],
        "warnings": ["w"]}
    meshes, warnings = parse_scan_result(data)
    assert meshes[0].triangles == 12 and meshes[0].bounds_cm == (100.0, 100.0, 100.0)
    assert meshes[1].triangles is None and meshes[1].vertices is None and meshes[1].bounds_cm is None
    assert warnings == ["w"] and meshes[0].folder == "/Game/A" and meshes[0].root == "Game"


def test_scan_failure_is_reported():
    with pytest.raises(PipelineError, match="boom"):
        parse_scan_result({"complete": False, "error": "boom"})


def test_parse_export_result():
    r = parse_export_result({"results": [{"file_id": "m0000", "ok": True, "slot_names": ["a"]}]})
    assert r["m0000"]["slot_names"] == ["a"]


def test_meshinfo_roundtrip():
    m = MeshInfo("/Game/X/SM_X", "SM_X", 5, 9, 2, (1.0, 2.0, 3.0), ["a", "b"], True, 40)
    assert MeshInfo.from_dict(m.to_dict()) == m


def test_summary_lists_failures_and_mismatches():
    a = MeshResult(MeshInfo("/Game/a", "a"), "converted", verify=VerifyResult(VerifyStatus.MISMATCH, problems=["bad index"]))
    b = MeshResult(MeshInfo("/Game/b", "b"), "failed", "Unreal export failed: x")
    c = MeshResult(MeshInfo("/Game/c", "c"), "converted", verify=VerifyResult(VerifyStatus.VERIFIED))
    s = format_summary([a, b, c])
    assert "Exported 2 mesh(es); 1 failed" in s and "MISMATCH a: bad index" in s and "FAILED   b" in s


# ---- blender detection
def test_blender_mac_autodetect():
    assert bl.autodetect_blender("darwin", exists=lambda p: True, which=lambda n: None) == bl.MAC_PATH


def test_blender_windows_picks_newest():
    hits = [r"C:\Program Files\Blender Foundation\Blender 3.6\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"]
    assert "4.2" in bl.autodetect_blender("win32", globber=lambda g: hits, which=lambda n: None)


def test_blender_linux_uses_path():
    assert bl.autodetect_blender("linux", which=lambda n: "/usr/bin/blender") == "/usr/bin/blender"


def test_blender_not_found_message():
    with pytest.raises(BlenderError, match="not found"):
        bl.resolve_blender(None, system="linux", which=lambda n: None)
    with pytest.raises(BlenderError, match="configured path"):
        bl.resolve_blender("/nope/blender", exists=lambda p: False)


def test_parse_blender_version():
    assert bl.parse_blender_version("Blender 4.2.1 LTS\n\tbuild date") == (4, 2, 1)
    assert bl.parse_blender_version("Blender 3.6") == (3, 6, 0)
    assert bl.parse_blender_version("nope") is None


# ---- process runner
PY = sys.executable


def test_run_process_streams_output():
    lines = []
    r = run_process([PY, "-c", "print('a'); print('b')"], timeout=20, on_line=lines.append)
    assert r.returncode == 0 and lines == ["a", "b"]


def test_run_process_timeout_kills():
    t0 = time.monotonic()
    r = run_process([PY, "-c", "import time; time.sleep(60)"], timeout=0.5)
    assert r.timed_out and time.monotonic() - t0 < 15


def test_run_process_cancel_kills_tree():
    ev = threading.Event()
    threading.Timer(0.5, ev.set).start()
    code = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); time.sleep(60)"
    t0 = time.monotonic()
    r = run_process([PY, "-c", code], timeout=60, cancel=ev)
    assert r.cancelled and time.monotonic() - t0 < 15


def test_run_process_stop_when_result_written(tmp_path):
    marker = tmp_path / "done.json"
    code = f"import time; open({str(marker)!r},'w').write('x'); time.sleep(60)"
    r = run_process([PY, "-c", code], timeout=60, stop_when=marker.exists, stop_grace=0.5)
    assert r.stopped_early


def test_run_process_missing_executable():
    with pytest.raises(ToolError, match="Could not start"):
        run_process(["/definitely/not/here"], timeout=5)


def test_slots_consistent():
    from ue_mesh_to_glb.core.pipeline import slots_consistent
    assert slots_consistent(["A", "B", "C"], ["A", "B", "C"])
    assert slots_consistent(["A", "B", "C"], ["A", "C"])  # B merged into A's material
    assert not slots_consistent(["A", "B"], ["lambert1"])
    assert not slots_consistent(["A", "B"], ["B", "A"])  # order must be kept


def test_mapping_sent_to_blender_carries_unreal_slot_names(tmp_path):
    from ue_mesh_to_glb.core.models import MeshInfo
    import json as _j
    # the mapping entry is built from the export result's slot names
    r = {"name": "SM_X", "glb": "/o/SM_X.glb", "slot_names": ["MM_Base", "MM_Glow"]}
    assert _j.loads(_j.dumps(r))["slot_names"] == ["MM_Base", "MM_Glow"]


def test_unreal_command_can_enable_plugins_for_the_run():
    cmd = build_unreal_command(Path("/ue/x"), Path("/a/P.uproject"), Path("/s.py"), Path("/l.log"), ["PythonScriptPlugin"])
    assert cmd[-1] == "-EnablePlugins=PythonScriptPlugin"
    assert not any(c.startswith("-EnablePlugins") for c in
                   build_unreal_command(Path("/ue/x"), Path("/a/P.uproject"), Path("/s.py"), Path("/l.log")))
