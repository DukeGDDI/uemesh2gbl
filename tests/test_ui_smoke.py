import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ue_mesh_to_glb.core.models import MeshInfo  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_window_builds_and_filters(app, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from ue_mesh_to_glb.ui.main_window import MainWindow
    w = MainWindow(QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat))  # never touch the user's settings
    meshes = [MeshInfo("/Game/A/SM_One", "SM_One", 12, 24, 1, (1, 2, 3)),
              MeshInfo("/Game/A/Sub/SM_Two", "SM_Two"),
              MeshInfo("/Game/B/SM_Three", "SM_Three", None, None, None, None)]
    w.model.set_meshes(meshes)
    w._populate_folders()
    assert w.proxy.rowCount() == 3
    w.search.setText("two")
    assert w.proxy.rowCount() == 1
    w.search.setText("")
    w.folder_combo.setCurrentIndex(w.folder_combo.findData("/Game/A"))
    assert w.proxy.rowCount() == 2  # subfolder included
    w._select(True, True)
    assert {m.name for m in w.model.selected_meshes()} == {"SM_One", "SM_Two"}
    w._select(False, False)
    assert w.model.selected_meshes() == []
    assert w.model.data(w.model.index(2, 4)) == "?"  # unknown stat shows '?'
