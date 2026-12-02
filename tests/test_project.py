"""The project file (uemesh2glb.json): create, open, save, paths, scan and export records."""
import json
import os
from pathlib import Path

import pytest

from ue_mesh_to_glb.core.errors import ProjectError
from ue_mesh_to_glb.core.models import (CollisionPolicy, Layout, MeshInfo, MeshResult, VerifyResult, VerifyStatus)
from ue_mesh_to_glb.core.project import (FOUND, PROJECT_FILE, Project, ProjectConflict, ProjectSettings, is_project)


def make_source(tmp_path, name="Game"):
    d = tmp_path / name
    (d / "Content").mkdir(parents=True)
    (d / f"{name}.uproject").write_text(json.dumps({"EngineAssociation": "5.8"}))
    return d


def test_create_writes_file_with_relative_source(tmp_path):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "Exports", src, ProjectSettings(layout=Layout.FLAT))
    data = json.loads((tmp_path / "Exports" / PROJECT_FILE).read_text())
    assert data["format"] == 1 and data["source"]["uproject"] == "../Game/Game.uproject"
    assert data["settings"]["layout"] == "flat" and data["settings"]["export_folder"] == "glb"
    assert is_project(tmp_path / "Exports") and p.name == "Exports"
    assert p.source_path() == (src / "Game.uproject").resolve()
    assert p.export_dir == (tmp_path / "Exports" / "glb").resolve()


def test_create_refuses_existing_project_and_content_folder(tmp_path):
    src = make_source(tmp_path)
    Project.create(tmp_path / "P", src)
    with pytest.raises(ProjectError, match="already a project"):
        Project.create(tmp_path / "P", src)
    with pytest.raises(ProjectError, match="Content folder"):
        Project.create(src / "Content" / "Exports", src)
    assert not (src / "Content" / "Exports").exists()  # nothing left behind
    (tmp_path / "Empty").mkdir()
    with pytest.raises(ProjectError, match="No .uproject"):
        Project.create(tmp_path / "Q", tmp_path / "Empty")


def test_export_folder_must_stay_inside(tmp_path):
    src = make_source(tmp_path)
    for bad in ("../elsewhere", "/abs/path", ""):
        with pytest.raises(ProjectError):
            Project.create(tmp_path / f"P{abs(hash(bad))}", src, ProjectSettings(export_folder=bad))
    p = Project.create(tmp_path / "P", src, ProjectSettings(export_folder="."))
    assert p.export_dir == p.folder


def test_open_errors(tmp_path):
    src = make_source(tmp_path)
    with pytest.raises(ProjectError, match="New Project"):
        Project.open(src)  # an Unreal project folder, not a project
    with pytest.raises(ProjectError, match="not a project"):
        Project.open(tmp_path / "nothing")
    (tmp_path / "Bad").mkdir()
    (tmp_path / "Bad" / PROJECT_FILE).write_text("{oops")
    with pytest.raises(ProjectError, match="not valid JSON"):
        Project.open(tmp_path / "Bad")
    (tmp_path / "Bad" / PROJECT_FILE).write_text(json.dumps({"format": 99}))
    with pytest.raises(ProjectError, match="newer version"):
        Project.open(tmp_path / "Bad")


def test_round_trip_keeps_unknown_keys_and_sorts(tmp_path):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src)
    raw = json.loads(p.file.read_text())
    raw["my_notes"] = {"keep": True}
    p.file.write_text(json.dumps(raw))
    p2 = Project.open(tmp_path / "P")
    p2.set_ticked(["/Game/B", "/Game/A", "/Game/A"])
    p2.save()
    text = p2.file.read_text()
    assert json.loads(text)["my_notes"] == {"keep": True}
    assert json.loads(text)["ticked"] == ["/Game/A", "/Game/B"]
    assert text.index('"exports"') < text.index('"format"') < text.index('"my_notes"')  # sorted keys
    assert not [f for f in os.listdir(p2.folder) if f.endswith(".tmp")]  # no leftover temp file


def test_conflict_when_changed_on_disk(tmp_path):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src)
    other = Project.open(tmp_path / "P")
    other.set_ticked(["/Game/X"])
    os.utime(other.file, ns=(1, 1))  # make sure the mtime differs even on coarse file systems
    other.save(force=True)
    p.set_ticked(["/Game/Y"])
    with pytest.raises(ProjectConflict):
        p.save()
    p.save(force=True)
    assert Project.open(tmp_path / "P").ticked == ["/Game/Y"]


def test_source_survives_moving_project_and_source_together(tmp_path):
    src = make_source(tmp_path / "a")
    Project.create(tmp_path / "a" / "P", src)
    (tmp_path / "a").rename(tmp_path / "b")
    p = Project.open(tmp_path / "b" / "P")
    assert p.source_path() == (tmp_path / "b" / "Game" / "Game.uproject").resolve()


def test_source_falls_back_to_absolute_when_project_moves_alone(tmp_path):
    src = make_source(tmp_path)
    Project.create(tmp_path / "x" / "P", src)
    (tmp_path / "x" / "P").rename(tmp_path / "P2")
    p = Project.open(tmp_path / "P2")
    assert p.source_path() == (src / "Game.uproject").resolve()


def test_pipeline_settings(tmp_path):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src, ProjectSettings(layout=Layout.FLAT, if_exists=CollisionPolicy.SKIP,
                                                            keep_fbx=True, include_engine_content=True))
    s = p.pipeline_settings(blender_path="/b", engine_override="/ue")
    assert s.source == str((src / "Game.uproject").resolve()) and s.out_dir == str(p.export_dir)
    assert (s.layout, s.policy, s.keep_fbx, s.include_engine_content) == (Layout.FLAT, CollisionPolicy.SKIP, True, True)
    assert s.fbx_dir == str(p.folder / "fbx") and s.blender_path == "/b" and s.engine_override == "/ue"


def test_scan_and_export_records(tmp_path):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src)
    a, b, c = MeshInfo("/Game/M/SM_A", "SM_A", 10), MeshInfo("/Game/M/SM_B", "SM_B"), MeshInfo("/Game/M/SM_C", "SM_C")
    p.set_ticked(["/Game/M/SM_A", "/Game/Gone"])
    p.record_scan([a, b, c], ["a warning"])
    assert [m.name for m in p.scan_meshes] == ["SM_A", "SM_B", "SM_C"] and p.scan_warnings == ["a warning"]
    assert p.ticked == ["/Game/M/SM_A"]  # ticks for meshes that no longer exist are dropped
    glb = p.export_dir / "M" / "SM_A.glb"
    glb.parent.mkdir(parents=True)
    glb.write_bytes(b"x")
    ok = MeshResult(a, "converted", "", str(glb), VerifyResult(VerifyStatus.WARNING, problems=["bounds differ"]),
                    ["Body"])
    bad = MeshResult(b, "failed", "Blender conversion failed: boom")
    p.record_export([ok, bad])
    p.save()
    q = Project.open(tmp_path / "P")
    assert q.exports["/Game/M/SM_A"]["glb"] == "glb/M/SM_A.glb"
    assert q.glb_for("/Game/M/SM_A") == str(glb) and q.glb_for("/Game/M/SM_B") is None
    assert q.result_for("/Game/M/SM_A") == ("Warning", "bounds differ")
    assert q.result_for("/Game/M/SM_B") == ("failed", "Blender conversion failed: boom")
    q.record_export([MeshResult(a, "skipped", "skipped: file already exists")])
    assert q.glb_for("/Game/M/SM_A") == str(glb) and q.result_for("/Game/M/SM_A")[0] == "Warning"


def test_adopt_existing_glbs(tmp_path):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src)
    a, b = MeshInfo("/Game/M/SM_A", "SM_A"), MeshInfo("/Game/M/SM_B", "SM_B")
    (p.export_dir / "M").mkdir(parents=True)
    (p.export_dir / "M" / "SM_A.glb").write_bytes(b"x")
    assert p.adopt_existing([a, b]) == 1
    assert p.result_for("/Game/M/SM_A")[0] == FOUND and p.glb_for("/Game/M/SM_A")
    assert p.adopt_existing([a, b]) == 0  # never twice


def test_content_changed_since_scan(tmp_path):
    src = make_source(tmp_path)
    p = Project.create(tmp_path / "P", src)
    assert p.content_changed_since_scan() is None  # never scanned
    asset = src / "Content" / "SM_A.uasset"
    asset.write_bytes(b"x")
    os.utime(asset, (1_000_000, 1_000_000))
    p.record_scan([])
    assert p.content_changed_since_scan() is False
    asset.touch()
    os.utime(asset, None)
    p.data["scan"]["at"] = "2000-01-01T00:00:00+00:00"
    assert p.content_changed_since_scan() is True
