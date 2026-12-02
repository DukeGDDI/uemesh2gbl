import json
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ue_mesh_to_glb.core.models import CollisionPolicy, Layout, MeshInfo  # noqa: E402
from ue_mesh_to_glb.core.project import PROJECT_FILE, Project, ProjectSettings  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def fake_engine(monkeypatch):
    from ue_mesh_to_glb.ui import main_window
    monkeypatch.setattr(main_window, "resolve_engine",
                        lambda *a, **k: type("E", (), {"root": "/ue", "source": "test"})())
    monkeypatch.setattr(main_window, "editor_running_on_project", lambda p: False)


def _qs(tmp_path):
    from PySide6.QtCore import QSettings
    return QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)  # never the user's settings


def _window(tmp_path, open_last=False):
    from ue_mesh_to_glb.ui.main_window import MainWindow
    return MainWindow(_qs(tmp_path), open_last=open_last)


def _source(tmp_path, plugins="enabled", name="Game"):
    d = tmp_path / name
    (d / "Content").mkdir(parents=True, exist_ok=True)
    doc = {"EngineAssociation": "5.4"}
    if plugins == "enabled":
        doc["Plugins"] = [{"Name": "PythonScriptPlugin", "Enabled": True}]
    elif plugins is not None:
        doc["Plugins"] = plugins
    (d / f"{name}.uproject").write_text(json.dumps(doc))
    return d


def _project(tmp_path, name="P", plugins="enabled", source="Game", settings=None):
    return Project.create(tmp_path / name, _source(tmp_path, plugins, source), settings)


def _opened(w, tmp_path, meshes=None, warnings=(), **kw):
    """Open a new project in *w*, and record a scan of *meshes* when given."""
    p = _project(tmp_path, **kw)
    assert w.open_project(str(p.folder))
    if meshes is not None:
        w._scan_done((meshes, list(warnings)))
    return w.proj


def test_window_builds_and_filters(app, tmp_path):
    from PySide6.QtCore import Qt
    from ue_mesh_to_glb.ui.mesh_table import C_TRIS
    w = _window(tmp_path)
    _opened(w, tmp_path, [MeshInfo("/Game/A/SM_One", "SM_One", 12, 24, 1, (1, 2, 3)),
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
    _opened(w, tmp_path, [MeshInfo("/Game/A/SM_1", "SM_1"), MeshInfo("/Game/A/Sub/SM_2", "SM_2"),
                          MeshInfo("/Game/B/SM_3", "SM_3")])
    labels = {it.data(0, 0x0101): it.text(0) for it in w.folders._items.values()}
    assert labels[""] == "All meshes  (3)"
    assert labels["/Game"] == "Game  (3)" and labels["/Game/A"] == "A  (2)" and labels["/Game/A/Sub"] == "Sub  (1)"


def test_menus_hold_the_commands(app, tmp_path):
    w = _window(tmp_path)
    menus = {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions()}
    assert list(menus) == ["File", "Edit", "View", "Project", "Help"]
    texts = lambda m: [a.text() for a in m.actions() if a.text()]  # noqa: E731
    assert {"New Project...", "Open Project...", "Close Project", "Scan Source", "Export Ticked...",
            "Stop", "Reveal Export Folder"} <= set(texts(menus["File"]))
    assert "Settings..." in texts(menus["Edit"])
    assert {"Folder Sidebar", "Preview", "Log", "Reset Layout"} <= set(texts(menus["View"]))
    assert {"Project Settings...", "Engine for This Machine...", "Enable Python Plugin..."} <= \
        set(texts(menus["Project"]))
    assert w.act_scan.shortcut().toString() and w.act_export.shortcut().toString()


def test_numeric_columns_sort_as_numbers(app, tmp_path):
    from PySide6.QtCore import Qt
    from ue_mesh_to_glb.ui.mesh_table import C_NAME, C_TRIS
    w = _window(tmp_path)
    _opened(w, tmp_path, [MeshInfo("/Game/A", "A", 1000), MeshInfo("/Game/B", "B", 197), MeshInfo("/Game/C", "C"),
                          MeshInfo("/Game/D", "D", 25)])
    w.table.sortByColumn(C_TRIS, Qt.AscendingOrder)
    names = [w.proxy.index(r, C_NAME).data() for r in range(4)]
    assert names == ["C", "D", "B", "A"]
    assert w.proxy.index(3, C_TRIS).data() == "1,000"


def test_result_column_merges_status_and_check(app, tmp_path):
    from PySide6.QtCore import Qt
    from ue_mesh_to_glb.ui.mesh_table import C_RESULT
    w = _window(tmp_path)
    _opened(w, tmp_path, [MeshInfo("/Game/A", "A", 10), MeshInfo("/Game/B", "B", 10), MeshInfo("/Game/C", "C", 10)])
    w.model.set_status("/Game/A", "converted", "GLB written")
    w.model.set_verified("/Game/A", "Verified")
    w.model.set_status("/Game/B", "converted", "GLB written")
    w.model.set_verified("/Game/B", "Warning", "bounds differ")
    w.model.set_status("/Game/C", "failed", "Blender conversion failed: boom")
    res = [w.model.data(w.model.index(r, C_RESULT)) for r in range(3)]
    assert res == ["✓ Exported", "⚠ Warning", "✕ Failed"]
    assert "bounds differ" in w.model.data(w.model.index(1, C_RESULT), Qt.ToolTipRole)
    assert "boom" in w.model.data(w.model.index(2, C_RESULT), Qt.ToolTipRole)


def test_welcome_without_a_project(app, tmp_path):
    w = _window(tmp_path)
    assert w.proj is None and w.pages.currentWidget() is w.welcome
    assert (w.welcome_btn.text(), w.welcome_btn2.text()) == ("New Project...", "Open Project...")
    assert not w.act_scan.isEnabled() and "Open a project" in w.act_scan.toolTip()
    assert not w.scan_btn.isEnabled() and not w.search.isEnabled()
    assert not w.act_project_settings.isEnabled() and not w.act_close_project.isEnabled()
    assert w.windowTitle() == "UE Mesh to GLB"


def test_commands_enable_only_when_they_can_run(app, tmp_path):
    w = _window(tmp_path)
    p = _opened(w, tmp_path)
    assert w.act_scan.isEnabled() and w.welcome_btn.text() == "Scan Source"
    assert w.scan_btn.isEnabled() and [x.text() for x in w.toolbar.actions() if x.text()] == []  # buttons only
    assert w.windowTitle().startswith("P —") and "Game" in w.status_project.text()
    assert w.out_link.text() == "Exports: glb/"
    w._scan_done(([MeshInfo("/Game/A", "A", 10), MeshInfo("/Game/B", "B", 10)], []))
    assert p.folder == w.proj.folder and "scanned just now" in w.status_project.text()
    assert not w.act_export.isEnabled() and not w.export_btn.isEnabled()
    w.set_shown_checked(True)
    assert w.act_export.isEnabled() and w.export_btn.text() == "Export 2 Meshes..."
    w._busy(True)
    assert not w.act_scan.isEnabled() and not w.act_export.isEnabled() and w.act_stop.isEnabled()
    assert not w.scan_btn.isEnabled()
    assert w.export_btn.text() == "Stop" and w.export_btn.isEnabled()
    assert not w.act_new.isEnabled() and not w.act_project_settings.isEnabled()
    w._busy(False)
    assert w.export_btn.text() == "Export 2 Meshes..." and not w.act_stop.isEnabled()


def test_ticks_and_scan_are_saved_in_the_project(app, tmp_path):
    w = _window(tmp_path)
    p = _opened(w, tmp_path, [MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B")])
    w.model.set_checked(["/Game/B"], True)
    assert w._save_timer.isActive()
    w._flush_ticks()
    data = json.loads((p.folder / PROJECT_FILE).read_text())
    assert data["ticked"] == ["/Game/B"] and len(data["scan"]["meshes"]) == 2
    w.close()
    w2 = _window(tmp_path, open_last=True)  # reopens the last project, with its ticks
    assert w2.proj is not None and w2.proj.folder == p.folder
    assert [m.name for m in w2.model.selected_meshes()] == ["B"] and not w2._save_timer.isActive()


def test_show_filter_problems_and_not_exported(app, tmp_path):
    w = _window(tmp_path)
    out = tmp_path / "P" / "glb"
    out.mkdir(parents=True)
    (out / "B.glb").write_bytes(b"x")
    _opened(w, tmp_path, [MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B"), MeshInfo("/Game/C", "C")],
            settings=ProjectSettings(layout=Layout.FLAT))
    assert w.proj.result_for("/Game/B")[0] == "found"  # adopted from before the project existed
    w.model.set_status("/Game/C", "failed", "boom")
    w.set_show("problems")
    assert w.proxy.shown_paths() == ["/Game/C"] and w.show_actions["problems"].isChecked()
    w.set_show("not_exported")
    assert sorted(w.proxy.shown_paths()) == ["/Game/A", "/Game/C"]
    w.set_show("all")
    assert w.proxy.rowCount() == 3


def test_export_sheet(app, tmp_path):
    from ue_mesh_to_glb.ui.export_sheet import ExportSheet
    w = _window(tmp_path)
    meshes = [MeshInfo("/Game/D6/Meshes/SM_A", "SM_A")]
    sheet = ExportSheet(w, meshes, tmp_path / "out", Layout.KEEP, CollisionPolicy.SUFFIX)
    assert sheet.dest.text() == str(tmp_path / "out") and sheet.export_btn.isEnabled()
    assert sheet.example.text().endswith(os.path.join("D6", "Meshes", "SM_A.glb"))
    sheet.rb_flat.setChecked(True)
    assert sheet.example.text().endswith(os.sep + "SM_A.glb") and "Meshes" not in sheet.example.text()
    assert sheet.warning.isHidden()
    sheet.policy_box.setCurrentIndex(sheet.policy_box.findData("overwrite"))
    assert not sheet.warning.isHidden()
    assert (sheet.layout(), sheet.policy()) == (Layout.FLAT, CollisionPolicy.OVERWRITE)


def test_export_uses_and_saves_the_project_choices(app, tmp_path, monkeypatch):
    from ue_mesh_to_glb.ui import main_window
    w = _window(tmp_path)
    p = _opened(w, tmp_path, [MeshInfo("/Game/A", "A")],
                settings=ProjectSettings(layout=Layout.FLAT, if_exists=CollisionPolicy.SKIP))
    w.set_shown_checked(True)
    monkeypatch.setattr(main_window.ExportSheet, "open", lambda self: None)
    w.export()
    assert w.sheet.dest.text() == str(p.folder / "glb")
    assert (w.sheet.layout(), w.sheet.policy()) == (Layout.FLAT, CollisionPolicy.SKIP)
    started = []
    monkeypatch.setattr(w, "_start", lambda worker, label: started.append(label))
    w.sheet.rb_keep.setChecked(True)
    w.sheet.accept()
    assert started == ["Exporting"]
    data = json.loads((p.folder / PROJECT_FILE).read_text())
    assert data["settings"]["layout"] == "keep" and data["ticked"] == ["/Game/A"]
    assert w.current_settings().out_dir == str(p.folder / "glb")


def test_export_results_are_recorded(app, tmp_path):
    from ue_mesh_to_glb.core.models import MeshResult, VerifyResult, VerifyStatus
    w = _window(tmp_path)
    p = _opened(w, tmp_path, [MeshInfo("/Game/A", "A")])
    glb = p.folder / "glb" / "A.glb"
    glb.parent.mkdir(parents=True)
    glb.write_bytes(b"x")
    from PySide6.QtWidgets import QMessageBox
    import unittest.mock as um
    with um.patch.object(QMessageBox, "exec", lambda self: 0):
        w._export_done([MeshResult(MeshInfo("/Game/A", "A"), "converted", "", str(glb),
                                    VerifyResult(VerifyStatus.VERIFIED))])
    assert Project.open(p.folder).result_for("/Game/A")[0] == "Verified"
    assert w.glb_for(MeshInfo("/Game/A", "A")) == str(glb)


def test_space_ticks_selected_rows(app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = _window(tmp_path)
    _opened(w, tmp_path, [MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B"), MeshInfo("/Game/C", "C")])
    w.table.selectAll()
    QTest.keyClick(w.table, Qt.Key_Space)
    assert len(w.model.selected_meshes()) == 3 and w.export_btn.text() == "Export 3 Meshes..."
    QTest.keyClick(w.table, Qt.Key_Space)
    assert w.model.selected_meshes() == []


def test_scan_warnings_are_shown(app, tmp_path):
    w = _window(tmp_path)
    _opened(w, tmp_path, [MeshInfo("/Game/A", "A")], ["could not load /Game/X"])
    assert "1 scan warning" in w.status_counts.text() and "/Game/X" in w.status_counts.toolTip()


def test_clicking_a_row_checkbox_toggles_it(app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ue_mesh_to_glb.ui.mesh_table import C_CHECK
    w = _window(tmp_path)
    w.resize(1200, 600); w.show()
    _opened(w, tmp_path, [MeshInfo("/Game/A", "A"), MeshInfo("/Game/B", "B")])
    rect = w.table.visualRect(w.proxy.index(1, C_CHECK))
    QTest.mouseClick(w.table.viewport(), Qt.LeftButton, pos=rect.center())
    assert [m.name for m in w.model.selected_meshes()] == ["B"]
    QTest.mouseClick(w.table.viewport(), Qt.LeftButton, pos=rect.center())
    assert w.model.selected_meshes() == []
    w.close()


def test_recent_projects(app, tmp_path):
    w = _window(tmp_path)
    a, b = _project(tmp_path, "A"), _project(tmp_path, "B")
    w.open_project(str(a.folder)); w.open_project(str(b.folder)); w.open_project(str(a.folder))
    assert w.recent_projects() == [str(a.folder), str(b.folder)]
    assert w.recent_list.count() == 2
    menu_texts = [x.text() for x in w.recent_menu.actions() if x.text()]
    assert menu_texts[0].startswith("A") and menu_texts[-1] == "Clear Menu"
    w.close_project()
    assert w.proj is None and not w.recent_list.isHidden()
    w._clear_recent()
    assert w.recent_projects() == [] and not w.recent_menu.isEnabled() and w.recent_list.isHidden()


def test_missing_source_points_to_project_settings(app, tmp_path):
    import shutil
    w = _window(tmp_path)
    p = _project(tmp_path)
    shutil.rmtree(tmp_path / "Game")
    w.open_project(str(p.folder))
    assert w.source is None and not w.act_scan.isEnabled()
    assert not w.banner.isHidden() and w.banner_btn.text() == "Project Settings..."
    assert w.welcome_btn.text() == "Project Settings..."


def test_python_plugin_absent_needs_no_banner(app, tmp_path):
    w = _window(tmp_path)
    _opened(w, tmp_path, plugins=None)
    assert w.can_scan() and w.act_scan.isEnabled()
    assert w.banner.isHidden() and not w.act_enable_python.isEnabled()


def test_python_plugin_disabled_offers_enable(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    w = _window(tmp_path)
    _opened(w, tmp_path, plugins=[{"Name": "PythonScriptPlugin", "Enabled": False}])
    up = tmp_path / "Game" / "Game.uproject"
    assert not w.can_scan() and not w.act_scan.isEnabled() and "Python" in w.act_scan.toolTip()
    assert not w.banner.isHidden() and w.act_enable_python.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Cancel)
    w._enable_python()
    assert json.loads(up.read_text())["Plugins"][0]["Enabled"] is False  # cancelled: untouched
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w._enable_python()
    assert json.loads(up.read_text())["Plugins"][0]["Enabled"] is True
    assert up.with_suffix(".uproject.bak").exists()
    assert w.can_scan() and w.act_scan.isEnabled() and w.banner.isHidden()


def test_engine_override_is_per_machine(app, tmp_path):
    w = _window(tmp_path)
    _opened(w, tmp_path)
    assert not w.act_engine_reset.isEnabled()
    w.qs.setValue("engines/5.4", "/custom/UE")
    w._update_actions()
    assert w.act_engine_reset.isEnabled() and w.current_settings().engine_override == "/custom/UE"
    w._reset_engine()
    assert not w.act_engine_reset.isEnabled() and w.current_settings().engine_override == ""
    assert "engine" not in json.loads((w.proj.folder / PROJECT_FILE).read_text())["settings"]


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


def test_switching_project_replaces_the_list(app, tmp_path):
    w = _window(tmp_path)
    _opened(w, tmp_path, [MeshInfo("/Game/A", "A")], name="A")
    b = _project(tmp_path, "B")
    w.open_project(str(b.folder))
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


# ---- the project dialog
def test_new_project_dialog_validates_and_creates(app, tmp_path):
    from ue_mesh_to_glb.ui.project_dialog import ProjectDialog
    src = _source(tmp_path)
    dlg = ProjectDialog(None, "new")
    assert not dlg.ok_btn.isEnabled() and dlg.error.text() == ""  # untouched form: no scolding
    dlg.folder.setText(str(tmp_path / "New"))
    assert "Unreal project" in dlg.error.text()
    dlg.source.setText(str(src / "Content" / "Sub"))
    assert not dlg.ok_btn.isEnabled()
    dlg.source.setText(str(src))
    assert dlg.ok_btn.isEnabled() and "UE 5.4" in dlg.source_info.text()
    dlg.export_folder.setText("../outside")
    assert not dlg.ok_btn.isEnabled() and dlg.error.text()
    dlg.export_folder.setText("exports")
    dlg.rb_flat.setChecked(True)
    dlg._accept()
    assert dlg.result() and dlg.project is not None
    p = Project.open(tmp_path / "New")
    assert p.export_dir == tmp_path / "New" / "exports" and p.settings.layout == Layout.FLAT
    dlg2 = ProjectDialog(None, "new")
    dlg2.folder.setText(str(tmp_path / "New"))
    assert "already a project" in dlg2.problem()


def test_project_settings_dialog_edits_without_saving(app, tmp_path):
    from ue_mesh_to_glb.ui.project_dialog import ProjectDialog
    p = _project(tmp_path)
    other = _source(tmp_path, name="Other")
    dlg = ProjectDialog(None, "edit", project=p)
    assert dlg.ok_btn.text() == "Save" and dlg.ok_btn.isEnabled()
    assert dlg.source.text().endswith("Game.uproject")
    dlg.source.setText(str(other))
    dlg.keep_fbx.setChecked(True)
    dlg._accept()
    assert p.source_path().name == "Other.uproject" and p.settings.keep_fbx
    assert "Game.uproject" in (p.folder / PROJECT_FILE).read_text()  # the window saves it, not the dialog


def test_new_project_offers_the_old_unreal_project(app, tmp_path, monkeypatch):
    from ue_mesh_to_glb.ui import main_window
    w = _window(tmp_path)
    w.qs.setValue("project_dir", "/old/Game")
    monkeypatch.setattr(main_window.ProjectDialog, "open", lambda self: None)
    w.new_project()
    assert w._dialog.source.text() == "/old/Game"
