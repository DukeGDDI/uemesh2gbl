import json
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ue_mesh_to_glb.core.models import CollisionPolicy, Layout, MeshInfo  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _window(tmp_path):
    from PySide6.QtCore import QSettings
    from ue_mesh_to_glb.ui.main_window import MainWindow
    return MainWindow(QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat))  # never the user's settings


def _proj(tmp_path, plugins="enabled", name="Proj"):
    d = tmp_path / name
    d.mkdir(exist_ok=True)
    doc = {"EngineAssociation": "5.4"}
    if plugins == "enabled":
        doc["Plugins"] = [{"Name": "PythonScriptPlugin", "Enabled": True}]
    elif plugins is not None:
        doc["Plugins"] = plugins
    (d / f"{name}.uproject").write_text(json.dumps(doc))
    return d


@pytest.fixture
def fake_engine(monkeypatch):
    from ue_mesh_to_glb.ui import main_window
    monkeypatch.setattr(main_window, "resolve_engine",
                        lambda *a, **k: type("E", (), {"root": "/ue", "source": "test"})())
    monkeypatch.setattr(main_window, "editor_running_on_project", lambda p: False)


def _scanned(w, meshes):
    w._scan_done((meshes, []))


def test_window_builds_and_filters(app, tmp_path):
    from PySide6.QtCore import Qt
    from ue_mesh_to_glb.ui.mesh_table import C_TRIS
    w = _window(tmp_path)
    _scanned(w, [MeshInfo("/Game/A/SM_One", "SM_One", 12, 24, 1, (1, 2, 3)),
                 MeshInfo("/Game/A/Sub/SM_Two", "SM_Two"),
                 MeshInfo("/Game/B/SM_Three", "SM_Three", None, None, None, None)])
    assert w.pages.currentWidget() is w.split
    assert w.proxy.rowCount() == 3
    w.search.setText("two")
    assert w.proxy.rowCount() == 1
    w.search.setText("")
    assert w.select_folder("/Game/A")
    assert w.proxy.rowCount() == 2  # subfolder included
    w._toggle_shown()  # header checkbox ticks the rows shown
    assert {m.name for m in w.model.selected_meshes()} == {"SM_One", "SM_Two"}
    assert w.header.state == Qt.Checked
    w.select_folder("")
    assert w.header.state == Qt.PartiallyChecked
    w._toggle_shown()
    assert len(w.model.selected_meshes()) == 3
    w._toggle_shown()  # all ticked -> untick all
    assert w.model.selected_meshes() == []
    assert w.model.data(w.model.index(2, C_TRIS)) == "?"  # unknown stat shows '?'


def test_folder_tree_counts(app, tmp_path):
    w = _window(tmp_path)
    _scanned(w, [MeshInfo("/Game/A/SM_1", "SM_1"), MeshInfo("/Game/A/Sub/SM_2", "SM_2"), MeshInfo("/Game/B/SM_3", "SM_3")])
    labels = {it.data(0, 0x0101): it.text(0) for it in w.folders._items.values()}
    assert labels[""] == "All meshes  (3)"
    assert labels["/Game"] == "Game  (3)" and labels["/Game/A"] == "A  (2)" and labels["/Game/A/Sub"] == "Sub  (1)"


def test_menus_hold_the_commands(app, tmp_path):
    w = _window(tmp_path)
    menus = {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions()}
    assert list(menus) == ["File", "Edit", "View", "Project", "Help"]
    texts = lambda m: [a.text() for a in m.actions() if a.text()]  # noqa: E731
    assert {"Open Project...", "Scan Project", "Export Ticked...", "Stop"} <= set(texts(menus["File"]))
    assert "Settings..." in texts(menus["Edit"])
    assert {"Folder Sidebar", "Preview", "Log", "Reset Layout"} <= set(texts(menus["View"]))
    assert "Enable Python Plugin..." in texts(menus["Project"])
    assert w.act_scan.shortcut().toString() and w.act_export.shortcut().toString()


def test_numeric_columns_sort_as_numbers(app, tmp_path):
    from PySide6.QtCore import Qt
    from ue_mesh_to_glb.ui.mesh_table import C_NAME, C_TRIS
    w = _window(tmp_path)
    _scanned(w, [MeshInfo("/Game/A", "A", 1000), MeshInfo("/Game/B", "B", 197), MeshInfo("/Game/C", "C", None),
                 MeshInfo("/Game/D", "D", 25)])
    w.table.sortByColumn(C_TRIS, Qt.AscendingOrder)
    names = [w.proxy.index(r, C_NAME).data() for r in range(4)]
    assert names == ["C", "D", "B", "A"]
    assert w.proxy.index(3, C_TRIS).data() == "1,000"


def test_result_column_merges_status_and_check(app, tmp_path):
    from PySide6.QtCore import Qt
    from ue_mesh_to_glb.ui.mesh_table import C_RESULT
    w = _window(tmp_path)
    _scanned(w, [MeshInfo("/Game/A", "A", 10), MeshInfo("/Game/B", "B", 10), MeshInfo("/Game/C", "C", 10)])
    w.model.set_status("/Game/A", "converted", "GLB written")
    w.model.set_verified("/Game/A", "Verified")
    w.model.set_status("/Game/B", "converted", "GLB written")
    w.model.set_verified("/Game/B", "Warning", "bounds differ")
    w.model.set_status("/Game/C", "failed", "Blender conversion failed: boom")
    res = [w.model.data(w.model.index(r, C_RESULT)) for r in range(3)]
    assert res == ["✓ Exported", "⚠ Warning", "✕ Failed"]
    assert "bounds differ" in w.model.data(w.model.index(1, C_RESULT), Qt.ToolTipRole)
    assert "boom" in w.model.data(w.model.index(2, C_RESULT), Qt.ToolTipRole)


def test_show_filter_problems_and_not_exported(app, tmp_path):
    w = _window(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    (out / "B.glb").write_bytes(b"x")
    w.set_output(str(out), Layout.FLAT, CollisionPolicy.SUFFIX)
    _scanned(w, [MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B"), MeshInfo("/Game/C", "C")])
    w.model.set_status("/Game/C", "failed", "boom")
    w.set_show("problems")
    assert w.proxy.shown_paths() == ["/Game/C"] and w.show_actions["problems"].isChecked()
    w.set_show("not_exported")
    assert sorted(w.proxy.shown_paths()) == ["/Game/A", "/Game/C"]
    w.set_show("all")
    assert w.proxy.rowCount() == 3


def test_commands_enable_only_when_they_can_run(app, tmp_path, fake_engine):
    w = _window(tmp_path)
    w.set_project(str(tmp_path / "nowhere"))
    assert not w.act_scan.isEnabled() and "Open" in w.act_scan.toolTip()
    assert w.pages.currentWidget() is w.welcome and w.welcome_btn.text() == "Open Project..."
    w.set_project(str(_proj(tmp_path)))
    assert w.act_scan.isEnabled() and w.welcome_btn.text() == "Scan Project"
    assert w.windowTitle().startswith("Proj")
    _scanned(w, [MeshInfo("/Game/A", "A", 10), MeshInfo("/Game/B", "B", 10)])
    assert not w.act_export.isEnabled() and not w.export_btn.isEnabled()
    w.set_shown_checked(True)
    assert w.act_export.isEnabled() and w.export_btn.text() == "Export 2 Meshes..."
    w._busy(True)
    assert not w.act_scan.isEnabled() and not w.act_export.isEnabled() and w.act_stop.isEnabled()
    assert w.export_btn.text() == "Stop" and w.export_btn.isEnabled()
    w._busy(False)
    assert w.export_btn.text() == "Export 2 Meshes..." and not w.act_stop.isEnabled()


def test_export_sheet(app, tmp_path):
    from ue_mesh_to_glb.ui.export_sheet import ExportSheet
    w = _window(tmp_path)
    meshes = [MeshInfo("/Game/D6/Meshes/SM_A", "SM_A")]
    sheet = ExportSheet(w, meshes, "", Layout.KEEP, CollisionPolicy.SUFFIX)
    assert not sheet.export_btn.isEnabled()  # no folder yet
    sheet.folder.setText(str(tmp_path / "out"))
    assert sheet.export_btn.isEnabled()
    assert sheet.example.text().endswith(os.path.join("D6", "Meshes", "SM_A.glb"))
    sheet.rb_flat.setChecked(True)
    assert sheet.example.text().endswith(os.sep + "SM_A.glb") and "Meshes" not in sheet.example.text()
    assert sheet.warning.isHidden()
    sheet.policy_box.setCurrentIndex(sheet.policy_box.findData("overwrite"))
    assert not sheet.warning.isHidden()
    assert (sheet.out_dir(), sheet.layout(), sheet.policy()) == (str(tmp_path / "out"), Layout.FLAT,
                                                                 CollisionPolicy.OVERWRITE)


def test_export_opens_the_sheet_with_remembered_values(app, tmp_path, monkeypatch):
    from ue_mesh_to_glb.ui import main_window
    w = _window(tmp_path)
    w.set_output(str(tmp_path / "out"), Layout.FLAT, CollisionPolicy.SKIP)
    _scanned(w, [MeshInfo("/Game/A", "A")])
    w.set_shown_checked(True)
    monkeypatch.setattr(main_window.ExportSheet, "open", lambda self: None)
    w.export()
    assert w.sheet.out_dir() == str(tmp_path / "out") and w.sheet.layout() == Layout.FLAT
    assert w.sheet.policy() == CollisionPolicy.SKIP
    started = []
    monkeypatch.setattr(w, "_start", lambda worker, label: started.append(label))
    w.sheet.folder.setText(str(tmp_path / "elsewhere"))
    w.sheet.accept()
    assert started == ["Exporting"] and w.out_dir == str(tmp_path / "elsewhere")
    assert w.qs.value("out_dir") == str(tmp_path / "elsewhere")
    assert "elsewhere" in w.out_link.text()


def test_space_ticks_selected_rows(app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = _window(tmp_path)
    _scanned(w, [MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B"), MeshInfo("/Game/C", "C")])
    w.table.selectAll()
    QTest.keyClick(w.table, Qt.Key_Space)
    assert len(w.model.selected_meshes()) == 3 and w.export_btn.text() == "Export 3 Meshes..."
    QTest.keyClick(w.table, Qt.Key_Space)
    assert w.model.selected_meshes() == []


def test_scan_warnings_are_shown(app, tmp_path):
    w = _window(tmp_path)
    w._scan_done(([MeshInfo("/Game/A", "A")], ["could not load /Game/X"]))
    assert "1 scan warning" in w.status_counts.text() and "/Game/X" in w.status_counts.toolTip()


def test_clicking_a_row_checkbox_toggles_it(app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ue_mesh_to_glb.ui.mesh_table import C_CHECK
    w = _window(tmp_path)
    w.resize(1200, 600); w.show()
    _scanned(w, [MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B")])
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
    w.set_output(str(out), Layout.KEEP, CollisionPolicy.SUFFIX)
    assert w.glb_for(keep) == str(out / "D6" / "Meshes" / "SM_Keep.glb")
    assert w.glb_for(flat) == str(out / "SM_Flat.glb")  # other layout is tried too
    assert w.glb_for(none) is None
    _scanned(w, [keep])
    w.model.glb[keep.asset_path] = "/session/SM_Keep.glb"  # this session's export wins
    assert w.glb_for(keep) == "/session/SM_Keep.glb"
    w.set_output("", Layout.KEEP, CollisionPolicy.SUFFIX)
    assert w.glb_for(flat) is None


def test_recent_projects(app, tmp_path, fake_engine):
    w = _window(tmp_path)
    a, b = _proj(tmp_path, name="A"), _proj(tmp_path, name="B")
    w.set_project(str(a)); w.set_project(str(b)); w.set_project(str(a))
    assert w.recent_projects() == [str(a), str(b)]
    assert w.recent_list.count() == 2
    menu_texts = [x.text() for x in w.recent_menu.actions() if x.text()]
    assert menu_texts[0].startswith("A") and menu_texts[-1] == "Clear Menu"
    w._clear_recent()
    assert w.recent_projects() == [] and not w.recent_menu.isEnabled()


def test_python_plugin_absent_needs_no_banner(app, tmp_path, fake_engine):
    w = _window(tmp_path)
    w.set_project(str(_proj(tmp_path, None)))
    assert w.project_ok and w.act_scan.isEnabled()
    assert w.banner.isHidden() and not w.act_enable_python.isEnabled()


def test_python_plugin_disabled_offers_enable(app, tmp_path, fake_engine, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    d = _proj(tmp_path, [{"Name": "PythonScriptPlugin", "Enabled": False}])
    w = _window(tmp_path)
    w.set_project(str(d))
    assert not w.project_ok and not w.act_scan.isEnabled() and "Python" in w.act_scan.toolTip()
    assert not w.banner.isHidden() and w.act_enable_python.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Cancel)
    w._enable_python()
    assert json.loads((d / "Proj.uproject").read_text())["Plugins"][0]["Enabled"] is False  # cancelled: untouched
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w._enable_python()
    assert json.loads((d / "Proj.uproject").read_text())["Plugins"][0]["Enabled"] is True
    assert (d / "Proj.uproject.bak").exists()
    assert w.project_ok and w.act_scan.isEnabled() and w.banner.isHidden()


def test_view_toggles_and_layout_persist(app, tmp_path):
    from ue_mesh_to_glb.ui.mesh_table import C_PATH
    w = _window(tmp_path)
    w.column_actions[C_PATH].setChecked(False)
    assert w.table.isColumnHidden(C_PATH)
    w.act_sidebar.setChecked(False)
    assert w.folders.isHidden()
    w.act_log.setChecked(True)
    w.close()
    w2 = _window(tmp_path)  # same settings file
    assert w2.table.isColumnHidden(C_PATH) and not w2.column_actions[C_PATH].isChecked()
    assert not w2.act_sidebar.isChecked() and w2.folders.isHidden()
    assert w2.log_dock.isHidden()  # the log always starts hidden
    w2.reset_layout()
    assert not w2.table.isColumnHidden(C_PATH) and not w2.folders.isHidden()


def test_switching_project_clears_the_list(app, tmp_path, fake_engine):
    w = _window(tmp_path)
    w.set_project(str(_proj(tmp_path, name="A")))
    _scanned(w, [MeshInfo("/Game/A", "A")])
    w.set_project(str(_proj(tmp_path, name="B")))
    assert w.model.meshes == [] and w.pages.currentWidget() is w.welcome


def test_export_sheet_default_button_is_export(app, tmp_path):
    from PySide6.QtWidgets import QPushButton
    from ue_mesh_to_glb.ui.export_sheet import ExportSheet
    w = _window(tmp_path)
    sheet = ExportSheet(w, [MeshInfo("/Game/A", "A")], str(tmp_path), Layout.KEEP, CollisionPolicy.SUFFIX)
    sheet.show()
    defaults = [b.text() for b in sheet.findChildren(QPushButton) if b.isDefault() or b.autoDefault()]
    assert defaults == ["Export"]
    sheet.close()
