import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from ue_mesh_to_glb import cli  # noqa: E402
from ue_mesh_to_glb.core.models import MeshInfo  # noqa: E402
from ue_mesh_to_glb.core.project import PROJECT_FILE, Project  # noqa: E402


def make_source(tmp_path, plugins=True):
    d = tmp_path / "Game"
    (d / "Content").mkdir(parents=True)
    doc = {"EngineAssociation": "5.7"}
    if plugins:
        doc["Plugins"] = [{"Name": "PythonScriptPlugin", "Enabled": True}]
    (d / "Game.uproject").write_text(json.dumps(doc))
    return d


def test_select_by_name_and_path_patterns():
    ms = [MeshInfo("/Game/A/SM_One", "SM_One"), MeshInfo("/Game/B/SM_Two", "SM_Two"), MeshInfo("/Game/B/Other", "Other")]
    assert [m.name for m in cli.select_meshes(ms, ["SM_*"], False)] == ["SM_One", "SM_Two"]
    assert [m.name for m in cli.select_meshes(ms, ["/Game/B/*"], False)] == ["SM_Two", "Other"]
    assert len(cli.select_meshes(ms, [], True)) == 3
    assert cli.select_meshes(ms, ["nothing"], False) == []


def test_new_creates_project(tmp_path, capsys):
    src = make_source(tmp_path)
    rc = cli.main(["new", str(tmp_path / "P"), "--source", str(src), "--layout", "flat", "--if-exists", "skip"])
    assert rc == 0
    data = json.loads((tmp_path / "P" / PROJECT_FILE).read_text())
    assert data["settings"]["layout"] == "flat" and data["settings"]["if_exists"] == "skip"
    assert "Next: ue-mesh-to-glb scan" in capsys.readouterr().out


def test_old_usage_explains_projects(capsys):
    assert cli.main(["scan", "--project", "/p"]) == 2
    assert "ue-mesh-to-glb new" in capsys.readouterr().err


def test_errors_are_friendly(tmp_path, capsys):
    src = make_source(tmp_path)
    assert cli.main(["scan", str(src)]) == 2  # an Unreal folder is not a project
    assert "New Project" in capsys.readouterr().err


def test_info(tmp_path, capsys):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src)
    p.record_scan([MeshInfo("/Game/A", "A")])
    p.set_ticked(["/Game/A"])
    p.save()
    assert cli.main(["info", str(tmp_path / "P")]) == 0
    out = capsys.readouterr().out
    assert "Game.uproject" in out and "1 mesh(es)" in out and "Ticked   1" in out and "nothing yet" in out


def test_export_ticked_needs_ticks(tmp_path, capsys):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src)
    p.record_scan([MeshInfo("/Game/A", "A")])
    p.save()
    assert cli.main(["export", str(tmp_path / "P")]) == 2
    assert "No meshes are ticked" in capsys.readouterr().err


def test_dry_run_prints_absolute_commands(tmp_path, capsys, monkeypatch):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src)
    p.record_scan([MeshInfo("/Game/A/SM_A", "SM_A")])
    p.save()
    ue = tmp_path / "UE"
    cmd = ue / "Engine" / "Binaries" / "Mac" / "UnrealEditor-Cmd"
    cmd.parent.mkdir(parents=True)
    cmd.write_text("")
    fake_blender = tmp_path / "blender"
    fake_blender.write_text("")
    monkeypatch.setattr("ue_mesh_to_glb.core.engine.platform_key", lambda system=None: "mac")
    rc = cli.main(["export", str(tmp_path / "P"), "--engine", str(ue), "--all", "--blender", str(fake_blender),
                   "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert str(src.resolve() / "Game.uproject") in out and "-NullRHI" in out
    assert str(p.export_dir / "A" / "SM_A.glb") in out


@pytest.mark.skipif(os.name == "nt", reason="fake tools are shell scripts")
def test_scan_and_export_end_to_end_with_fake_tools(tmp_path, capsys):
    from test_pipeline_fake_tools import FAKE_BLENDER, FAKE_UE, make_exe
    from ue_mesh_to_glb.core.engine import editor_cmd_path
    src = make_source(tmp_path)
    ue = tmp_path / "UE"
    ecmd = editor_cmd_path(ue)
    ecmd.parent.mkdir(parents=True)
    make_exe(ecmd, FAKE_UE)
    blender = tmp_path / "blender"
    make_exe(blender, FAKE_BLENDER % str(Path(__file__).parent))
    proj = tmp_path / "P"
    assert cli.main(["new", str(proj), "--source", str(src)]) == 0
    assert cli.main(["scan", str(proj), "--engine", str(ue)]) == 0
    p = Project.open(proj)
    assert [m.name for m in p.scan_meshes] == ["SM_One", "SM_Broken", "SM_Wrong"]
    rc = cli.main(["export", str(proj), "--engine", str(ue), "--blender", str(blender), "--select", "SM_One"])
    assert rc == 0
    p = Project.open(proj)
    assert p.glb_for("/Game/A/SM_One") == str(proj / "glb" / "A" / "SM_One.glb")
    assert p.result_for("/Game/A/SM_One")[0] == "Verified"
    assert cli.main(["info", str(proj)]) == 0
    assert "1 Verified" in capsys.readouterr().out
