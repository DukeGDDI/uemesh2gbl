import json
from pathlib import Path

import pytest

from ue_mesh_to_glb.core.engine import (default_install_dir, editor_cmd_path, resolve_engine)
from ue_mesh_to_glb.core.errors import EngineError, ProjectError
from ue_mesh_to_glb.core.project import (command_line_mentions_project, find_uproject, parse_uproject,
                                         require_python_plugin)


def make_project(tmp_path, data=None, name="Demo"):
    data = data if data is not None else {"EngineAssociation": "5.7", "Plugins": [{"Name": "PythonScriptPlugin", "Enabled": True}]}
    p = tmp_path / f"{name}.uproject"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_parse_uproject(tmp_path):
    proj = parse_uproject(make_project(tmp_path))
    assert proj.engine_association == "5.7"
    assert proj.python_plugin_enabled
    assert proj.uproject.is_absolute() and proj.name == "Demo"


def test_parse_uproject_with_bom(tmp_path):
    p = tmp_path / "A.uproject"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps({"EngineAssociation": "5.4"}).encode())
    assert parse_uproject(p).engine_association == "5.4"


def test_missing_python_plugin(tmp_path):
    proj = parse_uproject(make_project(tmp_path, {"EngineAssociation": "5.7", "Plugins": [{"Name": "PythonScriptPlugin", "Enabled": False}]}))
    with pytest.raises(ProjectError, match="Python Editor Script"):
        require_python_plugin(proj)


def test_no_plugins_list(tmp_path):
    proj = parse_uproject(make_project(tmp_path, {"EngineAssociation": "5.7"}))
    assert not proj.python_plugin_enabled


def test_find_uproject_in_folder_and_by_file(tmp_path):
    p = make_project(tmp_path)
    assert find_uproject(tmp_path) == p.resolve()
    assert find_uproject(p) == p.resolve()


def test_find_uproject_errors(tmp_path):
    with pytest.raises(ProjectError, match="No .uproject"):
        find_uproject(tmp_path)
    with pytest.raises(ProjectError, match="does not exist"):
        find_uproject(tmp_path / "nope")
    make_project(tmp_path, name="A")
    make_project(tmp_path, name="B")
    with pytest.raises(ProjectError, match="More than one"):
        find_uproject(tmp_path)


def test_invalid_json(tmp_path):
    p = tmp_path / "x.uproject"
    p.write_text("{not json")
    with pytest.raises(ProjectError, match="not valid JSON"):
        parse_uproject(p)


def test_default_install_dirs():
    assert default_install_dir("5.7", "darwin") == Path("/Users/Shared/Epic Games/UE_5.7")
    assert str(default_install_dir("5.7", "win32")).endswith("UE_5.7")
    assert default_install_dir("5.7", "linux") is None


@pytest.mark.parametrize("system,tail", [("darwin", "Mac/UnrealEditor-Cmd"), ("win32", "Win64/UnrealEditor-Cmd.exe"), ("linux", "Linux/UnrealEditor-Cmd")])
def test_editor_cmd_path(system, tail):
    assert editor_cmd_path(Path("/ue"), system).as_posix().endswith(tail)


def always(p):
    return True


def test_version_resolves_on_mac():
    e = resolve_engine("5.7", env={}, system="darwin", exists=always)
    assert e.root == Path("/Users/Shared/Epic Games/UE_5.7")


def test_ue_root_overrides_association():
    e = resolve_engine("5.7", env={"UE_ROOT": "/opt/ue"}, system="linux", exists=always)
    assert e.root == Path("/opt/ue") and e.source == "$UE_ROOT"


def test_manual_override_beats_ue_root():
    e = resolve_engine("5.7", override="/mine/UE", env={"UE_ROOT": "/opt/ue"}, system="linux", exists=always)
    assert e.root == Path("/mine/UE")


def test_engine_dir_is_normalised(tmp_path):
    (tmp_path / "UE" / "Engine" / "Binaries").mkdir(parents=True)
    e = resolve_engine("", override=tmp_path / "UE" / "Engine", system="linux", exists=always)
    assert e.root == tmp_path / "UE"


def test_guid_source_build_needs_ue_root():
    with pytest.raises(EngineError, match="source-built"):
        resolve_engine("{12345678-1234-1234-1234-123456789ABC}", env={}, system="darwin", exists=always)


def test_linux_needs_ue_root():
    with pytest.raises(EngineError, match="UE_ROOT"):
        resolve_engine("5.7", env={}, system="linux", exists=always)


def test_missing_install_message():
    with pytest.raises(EngineError, match="not found"):
        resolve_engine("5.7", env={}, system="darwin", exists=lambda p: False)


def test_empty_and_odd_associations():
    with pytest.raises(EngineError, match="no EngineAssociation"):
        resolve_engine("", env={}, system="darwin", exists=always)
    with pytest.raises(EngineError, match="Unrecognised"):
        resolve_engine("banana", env={}, system="darwin", exists=always)


def test_process_listing_match():
    listing = "/x/UnrealEditor /Users/me/Proj/Proj.uproject -game\n/bin/zsh\n"
    assert command_line_mentions_project(listing, Path("/Users/me/Proj/Proj.uproject"))
    assert not command_line_mentions_project(listing, Path("/Users/me/Other/Other.uproject"))
    assert not command_line_mentions_project("/bin/vim /Users/me/Proj/Proj.uproject", Path("/Users/me/Proj/Proj.uproject"))
