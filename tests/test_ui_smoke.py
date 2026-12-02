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
    w._toggle_shown()  # header checkbox ticks the rows shown
    assert {m.name for m in w.model.selected_meshes()} == {"SM_One", "SM_Two"}
    from PySide6.QtCore import Qt
    assert w.header.state == Qt.Checked
    w.folder_combo.setCurrentIndex(0)
    assert w.header.state == Qt.PartiallyChecked
    w._toggle_shown()
    assert len(w.model.selected_meshes()) == 3
    w._toggle_shown()  # all ticked -> untick all
    assert w.model.selected_meshes() == []
    from ue_mesh_to_glb.ui.mesh_table import C_TRIS
    assert w.model.data(w.model.index(2, C_TRIS)) == "?"  # unknown stat shows '?'


def _window(tmp_path):
    from PySide6.QtCore import QSettings
    from ue_mesh_to_glb.ui.main_window import MainWindow
    return MainWindow(QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat))


def test_numeric_columns_sort_as_numbers(app, tmp_path):
    from PySide6.QtCore import Qt
    from ue_mesh_to_glb.ui.mesh_table import C_NAME, C_TRIS
    w = _window(tmp_path)
    w.model.set_meshes([MeshInfo("/Game/A", "A", 1000), MeshInfo("/Game/B", "B", 197), MeshInfo("/Game/C", "C", None),
                        MeshInfo("/Game/D", "D", 25)])
    w.table.sortByColumn(C_TRIS, Qt.AscendingOrder)
    names = [w.proxy.index(r, C_NAME).data() for r in range(4)]
    assert names == ["C", "D", "B", "A"]
    assert w.proxy.index(3, C_TRIS).data() == "1,000"


def test_result_column_merges_status_and_check(app, tmp_path):
    from ue_mesh_to_glb.ui.mesh_table import C_RESULT
    w = _window(tmp_path)
    w.model.set_meshes([MeshInfo("/Game/A", "A", 10), MeshInfo("/Game/B", "B", 10), MeshInfo("/Game/C", "C", 10)])
    w.model.set_status("/Game/A", "converted", "GLB written")
    w.model.set_verified("/Game/A", "Verified")
    w.model.set_status("/Game/B", "converted", "GLB written")
    w.model.set_verified("/Game/B", "Warning", "bounds differ")
    w.model.set_status("/Game/C", "failed", "Blender conversion failed: boom")
    res = [w.model.data(w.model.index(r, C_RESULT)) for r in range(3)]
    assert res == ["✓ Exported", "⚠ Warning", "✕ Failed"]
    from PySide6.QtCore import Qt
    assert "bounds differ" in w.model.data(w.model.index(1, C_RESULT), Qt.ToolTipRole)
    assert "boom" in w.model.data(w.model.index(2, C_RESULT), Qt.ToolTipRole)


def test_buttons_enable_only_when_they_can_run(app, tmp_path):
    w = _window(tmp_path)
    w.project_edit.setText(str(tmp_path / "nowhere"))
    assert not w.scan_btn.isEnabled() and w.scan_btn.toolTip()
    (tmp_path / "Proj").mkdir()
    (tmp_path / "Proj" / "Proj.uproject").write_text('{"EngineAssociation": "5.4", "Plugins": []}')
    w.model.set_meshes([MeshInfo("/Game/A", "A", 10), MeshInfo("/Game/B", "B", 10)])
    w.out_edit.setText("")
    assert not w.export_btn.isEnabled() and "Tick" in w.export_btn.toolTip()
    w.set_shown_checked(True)
    assert not w.export_btn.isEnabled() and "output folder" in w.export_btn.toolTip()
    w.out_edit.setText(str(tmp_path / "out"))
    assert w.export_btn.isEnabled() and w.export_btn.text() == "Export 2 meshes"
    w._busy(True)
    assert not w.export_btn.isEnabled() and not w.scan_btn.isEnabled() and w.cancel_btn.isEnabled()
    w._busy(False)
    assert w.export_btn.isEnabled()


def test_space_ticks_selected_rows(app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = _window(tmp_path)
    w.model.set_meshes([MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B"), MeshInfo("/Game/C", "C")])
    w.table.selectAll()
    QTest.keyClick(w.table, Qt.Key_Space)
    assert len(w.model.selected_meshes()) == 3 and w.export_btn.text() == "Export 3 meshes"
    QTest.keyClick(w.table, Qt.Key_Space)
    assert w.model.selected_meshes() == []


def test_scan_warnings_are_shown(app, tmp_path):
    w = _window(tmp_path)
    w._scan_done(([MeshInfo("/Game/A", "A")], ["could not load /Game/X"]))
    assert "1 scan warning" in w.count_label.text() and "/Game/X" in w.count_label.toolTip()


def test_clicking_a_row_checkbox_toggles_it(app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ue_mesh_to_glb.ui.mesh_table import C_CHECK
    w = _window(tmp_path)
    w.resize(900, 500); w.show()
    w.model.set_meshes([MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B")])
    rect = w.table.visualRect(w.proxy.index(1, C_CHECK))
    QTest.mouseClick(w.table.viewport(), Qt.LeftButton, pos=rect.center())
    assert [m.name for m in w.model.selected_meshes()] == ["B"]
    QTest.mouseClick(w.table.viewport(), Qt.LeftButton, pos=rect.center())
    assert w.model.selected_meshes() == []
    w.close()


def test_preview_finds_glbs_from_an_earlier_export(app, tmp_path):
    w = _window(tmp_path)
    out = tmp_path / "out"
    (out / "D6" / "Meshes").mkdir(parents=True)
    (out / "D6" / "Meshes" / "SM_Keep.glb").write_bytes(b"x")
    (out / "SM_Flat.glb").write_bytes(b"x")
    keep, flat, none = MeshInfo("/Game/D6/Meshes/SM_Keep", "SM_Keep"), MeshInfo("/Game/D6/SM_Flat", "SM_Flat"), \
        MeshInfo("/Game/D6/SM_None", "SM_None")
    w.out_edit.setText(str(out))
    w.rb_keep.setChecked(True)
    assert w.glb_for(keep) == str(out / "D6" / "Meshes" / "SM_Keep.glb")
    assert w.glb_for(flat) == str(out / "SM_Flat.glb")  # other layout is tried too
    assert w.glb_for(none) is None
    w.model.set_meshes([keep])
    w.model.glb[keep.asset_path] = "/session/SM_Keep.glb"  # this session's export wins
    assert w.glb_for(keep) == "/session/SM_Keep.glb"
    w.out_edit.setText("")
    assert w.glb_for(flat) is None


def _proj(tmp_path, plugins):
    import json
    d = tmp_path / "Proj"
    d.mkdir(exist_ok=True)
    doc = {"EngineAssociation": "5.4"}
    if plugins is not None:
        doc["Plugins"] = plugins
    (d / "Proj.uproject").write_text(json.dumps(doc))
    return d


def test_python_plugin_absent_runs_with_note(app, tmp_path, monkeypatch):
    from ue_mesh_to_glb.ui import main_window
    monkeypatch.setattr(main_window, "resolve_engine", lambda *a, **k: type("E", (), {"root": "/ue", "source": "test"})())
    w = _window(tmp_path)
    w.project_edit.setText(str(_proj(tmp_path, None)))
    assert w.project_ok and w.scan_btn.isEnabled()
    assert not w.project_warning_row.isHidden() and "only" in w.project_warning.text()
    assert w.enable_python_btn.isHidden()


def test_python_plugin_disabled_offers_enable(app, tmp_path, monkeypatch):
    import json
    from PySide6.QtWidgets import QMessageBox
    from ue_mesh_to_glb.ui import main_window
    monkeypatch.setattr(main_window, "resolve_engine", lambda *a, **k: type("E", (), {"root": "/ue", "source": "test"})())
    monkeypatch.setattr(main_window, "editor_running_on_project", lambda p: False)
    d = _proj(tmp_path, [{"Name": "PythonScriptPlugin", "Enabled": False}])
    w = _window(tmp_path)
    w.project_edit.setText(str(d))
    assert not w.project_ok and not w.scan_btn.isEnabled() and "Python" in w.scan_btn.toolTip()
    assert not w.enable_python_btn.isHidden()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Cancel)
    w._enable_python()
    assert json.loads((d / "Proj.uproject").read_text())["Plugins"][0]["Enabled"] is False  # cancelled: untouched
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w._enable_python()
    assert json.loads((d / "Proj.uproject").read_text())["Plugins"][0]["Enabled"] is True
    assert (d / "Proj.uproject.bak").exists()
    assert w.project_ok and w.scan_btn.isEnabled() and w.project_warning_row.isHidden()
