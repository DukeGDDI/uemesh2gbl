"""Integration tests: launch the real UnrealEditor-Cmd / Blender. Skipped unless enabled.

  UE_MESH_TO_GLB_INTEGRATION=1 UE_MESH_TO_GLB_TEST_PROJECT=/path/to/project pytest -m integration
"""
import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("UE_MESH_TO_GLB_INTEGRATION") != "1",
                       reason="set UE_MESH_TO_GLB_INTEGRATION=1 to launch Unreal/Blender"),
]


def test_scan_real_project():
    from ue_mesh_to_glb.core.models import Settings
    from ue_mesh_to_glb.core.pipeline import scan_project
    project = os.environ.get("UE_MESH_TO_GLB_TEST_PROJECT")
    if not project:
        pytest.skip("UE_MESH_TO_GLB_TEST_PROJECT not set")
    meshes, _ = scan_project(Settings(project_dir=project))
    assert meshes


def test_blender_version_real():
    from ue_mesh_to_glb.core import blender
    path = blender.resolve_blender(os.environ.get("BLENDER_PATH"))
    assert blender.check_blender_version(path)[:2] >= (3, 6)
