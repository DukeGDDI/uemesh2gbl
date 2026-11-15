import json

import pytest

from ue_mesh_to_glb import cli
from ue_mesh_to_glb.core.models import CollisionPolicy, Layout, MeshInfo


def test_parser_export_defaults():
    a = cli.build_parser().parse_args(["export", "--project", "/p", "--out", "/o", "--all"])
    s = cli.settings_from_args(a)
    assert s.layout == Layout.KEEP and s.policy == CollisionPolicy.SUFFIX and s.out_dir == "/o"


def test_parser_flat_overwrite_keepfbx():
    a = cli.build_parser().parse_args(["export", "--project", "/p", "--out", "/o", "--select", "SM_*",
                                       "--layout", "flat", "--policy", "overwrite", "--keep-fbx", "/f"])
    s = cli.settings_from_args(a)
    assert s.layout == Layout.FLAT and s.policy == CollisionPolicy.OVERWRITE and s.keep_fbx and s.fbx_dir == "/f"


def test_select_by_name_and_path_patterns():
    ms = [MeshInfo("/Game/A/SM_One", "SM_One"), MeshInfo("/Game/B/SM_Two", "SM_Two"), MeshInfo("/Game/B/Other", "Other")]
    assert [m.name for m in cli.select_meshes(ms, ["SM_*"], False)] == ["SM_One", "SM_Two"]
    assert [m.name for m in cli.select_meshes(ms, ["/Game/B/*"], False)] == ["SM_Two", "Other"]
    assert len(cli.select_meshes(ms, [], True)) == 3
    assert cli.select_meshes(ms, ["nothing"], False) == []


def test_export_without_selection_is_usage_error(capsys):
    assert cli.main(["export", "--project", "/p", "--out", "/o"]) == 2


def test_errors_are_friendly(tmp_path, capsys):
    rc = cli.main(["scan", "--project", str(tmp_path)])
    assert rc == 2
    assert "No .uproject" in capsys.readouterr().err


def test_dry_run_prints_absolute_commands(tmp_path, capsys, monkeypatch):
    proj = tmp_path / "P"
    proj.mkdir()
    (proj / "P.uproject").write_text(json.dumps({"EngineAssociation": "5.7", "Plugins": [{"Name": "PythonScriptPlugin", "Enabled": True}]}))
    ue = tmp_path / "UE"
    cmd = ue / "Engine" / "Binaries" / "Mac" / "UnrealEditor-Cmd"
    cmd.parent.mkdir(parents=True)
    cmd.write_text("")
    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps({"meshes": [{"asset_path": "/Game/A/SM_A", "name": "SM_A"}]}))
    fake_blender = tmp_path / "blender"
    fake_blender.write_text("")
    monkeypatch.setattr("ue_mesh_to_glb.core.engine.platform_key", lambda system=None: "mac")
    rc = cli.main(["export", "--project", str(proj), "--engine", str(ue), "--out", str(tmp_path / "out"), "--all",
                   "--scan-json", str(scan), "--blender", str(fake_blender), "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert str(proj.resolve() / "P.uproject") in out and "SM_A.glb" in out and "-NullRHI" in out
