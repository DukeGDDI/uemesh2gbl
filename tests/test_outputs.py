from pathlib import Path

from ue_mesh_to_glb.core.models import CollisionPolicy as P, Layout, MeshInfo
from ue_mesh_to_glb.core.outputs import plan_outputs, relative_target


def m(path):
    return MeshInfo(asset_path=path, name=path.rsplit("/", 1)[-1])


def test_keep_mirrors_game_path():
    r = relative_target(m("/Game/Meshes/CubeAssembly/Numbers/SM_Number3"), Layout.KEEP)
    assert r == Path("Meshes/CubeAssembly/Numbers/SM_Number3.glb")


def test_keep_plugin_content_under_plugin_name():
    r = relative_target(m("/MyPlugin/Props/SM_Crate"), Layout.KEEP)
    assert r == Path("MyPlugin/Props/SM_Crate.glb")


def test_keep_mesh_directly_under_game():
    assert relative_target(m("/Game/SM_Top"), Layout.KEEP) == Path("SM_Top.glb")


def test_flat():
    assert relative_target(m("/Game/A/B/SM_X"), Layout.FLAT) == Path("SM_X.glb")


def test_plan_keep_has_no_collisions(tmp_path):
    plans = plan_outputs([m("/Game/A/SM_X"), m("/Game/B/SM_X")], tmp_path, Layout.KEEP, P.SUFFIX)
    assert [p.path for p in plans] == [tmp_path / "A/SM_X.glb", tmp_path / "B/SM_X.glb"]


def test_flat_collision_suffix(tmp_path):
    ms = [m("/Game/A/SM_X"), m("/Game/B/SM_X"), m("/Game/C/SM_X")]
    plans = plan_outputs(ms, tmp_path, Layout.FLAT, P.SUFFIX)
    assert [p.path.name for p in plans] == ["SM_X.glb", "SM_X_2.glb", "SM_X_3.glb"]


def test_flat_collision_skip(tmp_path):
    plans = plan_outputs([m("/Game/A/SM_X"), m("/Game/B/SM_X")], tmp_path, Layout.FLAT, P.SKIP)
    assert plans[0].path == tmp_path / "SM_X.glb"
    assert plans[1].path is None and "skipped" in plans[1].note


def test_flat_collision_overwrite_last_wins(tmp_path):
    plans = plan_outputs([m("/Game/A/SM_X"), m("/Game/B/SM_X")], tmp_path, Layout.FLAT, P.OVERWRITE)
    assert plans[0].path is None
    assert plans[1].path == tmp_path / "SM_X.glb"


def test_existing_file_suffix_skip_overwrite(tmp_path):
    (tmp_path / "SM_X.glb").write_bytes(b"old")
    assert plan_outputs([m("/Game/A/SM_X")], tmp_path, Layout.FLAT, P.SUFFIX)[0].path == tmp_path / "SM_X_2.glb"
    assert plan_outputs([m("/Game/A/SM_X")], tmp_path, Layout.FLAT, P.SKIP)[0].path is None
    o = plan_outputs([m("/Game/A/SM_X")], tmp_path, Layout.FLAT, P.OVERWRITE)[0]
    assert o.path == tmp_path / "SM_X.glb" and o.overwrites


def test_suffix_avoids_existing_suffixed_file(tmp_path):
    (tmp_path / "SM_X.glb").write_bytes(b"1")
    (tmp_path / "SM_X_2.glb").write_bytes(b"2")
    assert plan_outputs([m("/Game/A/SM_X")], tmp_path, Layout.FLAT, P.SUFFIX)[0].path == tmp_path / "SM_X_3.glb"


def test_case_insensitive_collision(tmp_path):
    plans = plan_outputs([m("/Game/A/SM_x"), m("/Game/B/sm_X")], tmp_path, Layout.FLAT, P.SUFFIX)
    assert plans[1].path.name == "sm_X_2.glb"


def test_path_never_leaves_output_folder(tmp_path):
    evil = MeshInfo(asset_path="/Game/../../etc/SM_Evil", name="../../evil")
    for layout in (Layout.KEEP, Layout.FLAT):
        for plan in plan_outputs([evil], tmp_path / "out", layout, P.SUFFIX):
            assert plan.path is None or Path(plan.path).resolve().is_relative_to((tmp_path / "out").resolve())


def test_dotdot_segments_are_neutralised(tmp_path):
    p = plan_outputs([MeshInfo(asset_path="/Game/../x/SM_A", name="SM_A")], tmp_path, Layout.KEEP, P.SUFFIX)[0]
    assert p.path is None or ".." not in p.path.relative_to(tmp_path).parts
