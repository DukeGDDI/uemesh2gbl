"""Thin PySide6 front end over ue_mesh_to_glb.core."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QSplitter,
                               QTableView, QVBoxLayout, QWidget)

from ..core import blender as blender_mod
from ..core.engine import resolve_engine
from ..core.errors import ToolError
from ..core.models import CollisionPolicy, Layout, MeshInfo, Settings
from ..core.outputs import relative_target
from ..core.pipeline import export_meshes, format_summary, scan_project, summarize
from ..core.project import editor_running_on_project, enable_python_plugin, load_project
from .mesh_table import C_CHECK, C_NAME, CheckDelegate, CheckHeader, MeshFilter, MeshModel, MeshTableView
from .preview import GlbPreview
from .worker import Worker


class SettingsDialog(QDialog):
    def __init__(self, qs: QSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.qs = qs
        form = QFormLayout(self)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.blender = QLineEdit(qs.value("blender_path", "", str))
        detected = blender_mod.autodetect_blender()
        self.blender.setPlaceholderText(detected or "Path to Blender (not auto-detected)")
        b = QPushButton("Browse...")
        b.clicked.connect(lambda: self._pick_file(self.blender))
        row = QHBoxLayout(); row.addWidget(self.blender); row.addWidget(b)
        form.addRow("Blender:", row)
        self.engine_content = QCheckBox("Include engine and plugin content in scans")
        self.engine_content.setChecked(qs.value("include_engine", False, bool))
        form.addRow(self.engine_content)
        self.keep = QCheckBox("Keep the intermediate FBX files")
        self.keep.setChecked(qs.value("keep_fbx", False, bool))
        form.addRow(self.keep)
        self.fbx_dir = QLineEdit(qs.value("fbx_dir", "", str))
        fb = QPushButton("Browse...")
        fb.clicked.connect(lambda: self._pick_dir(self.fbx_dir))
        row2 = QHBoxLayout(); row2.addWidget(self.fbx_dir); row2.addWidget(fb)
        form.addRow("FBX folder:", row2)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _pick_file(self, edit):
        p, _ = QFileDialog.getOpenFileName(self, "Select Blender executable", edit.text())
        if p:
            edit.setText(p)

    def _pick_dir(self, edit):
        p = QFileDialog.getExistingDirectory(self, "Select folder", edit.text())
        if p:
            edit.setText(p)

    def _save(self):
        self.qs.setValue("blender_path", self.blender.text().strip())
        self.qs.setValue("include_engine", self.engine_content.isChecked())
        self.qs.setValue("keep_fbx", self.keep.isChecked())
        self.qs.setValue("fbx_dir", self.fbx_dir.text().strip())
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self, qs: QSettings | None = None):
        super().__init__()
        self.setWindowTitle("UE Mesh to GLB")
        self.resize(1200, 800)
        self.qs = qs if qs is not None else QSettings("ue-mesh-to-glb", "ue-mesh-to-glb")
        self.worker: Worker | None = None
        self.engine_override = self.qs.value("engine_override", "", str)

        root = QWidget(); self.setCentralWidget(root)
        v = QVBoxLayout(root)

        # 1. project + engine
        g1 = QGroupBox("1. Unreal project")
        f1 = QFormLayout(g1)
        f1.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.project_edit = QLineEdit(self.qs.value("project_dir", "", str))
        self.project_edit.textChanged.connect(self._refresh_engine)
        pb = QPushButton("Browse..."); pb.clicked.connect(self._pick_project)
        r = QHBoxLayout(); r.addWidget(self.project_edit); r.addWidget(pb)
        f1.addRow("Folder with the .uproject:", r)
        self.engine_label = QLabel("")
        self.engine_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ob = QPushButton("Override..."); ob.clicked.connect(self._pick_engine)
        r = QHBoxLayout(); r.addWidget(self.engine_label, 1); r.addWidget(ob)
        f1.addRow("Engine:", r)
        self.project_warning = QLabel("")
        self.project_warning.setWordWrap(True)
        self.enable_python_btn = QPushButton("Enable in project...")
        self.enable_python_btn.setToolTip("Turn on the Python Editor Script Plugin in the .uproject "
                                          "(the original file is kept as .uproject.bak)")
        self.enable_python_btn.clicked.connect(self._enable_python)
        r = QHBoxLayout(); r.setContentsMargins(0, 0, 0, 0)
        r.addWidget(self.project_warning, 1); r.addWidget(self.enable_python_btn)
        self.project_warning_row = QWidget(); self.project_warning_row.setLayout(r)
        self.project_warning_row.hide()
        f1.addRow("", self.project_warning_row)
        self.scan_btn = QPushButton("Scan"); self.scan_btn.clicked.connect(self.scan)
        self.settings_btn = QPushButton("Settings..."); self.settings_btn.clicked.connect(self.open_settings)
        r = QHBoxLayout(); r.addWidget(self.scan_btn); r.addWidget(self.settings_btn); r.addStretch(1)
        f1.addRow(r)
        v.addWidget(g1)

        # 2. list
        g2 = QGroupBox("2. Static Meshes")
        l2 = QVBoxLayout(g2)
        fr = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText("Search by name or path...")
        self.folder_combo = QComboBox(); self.folder_combo.setMinimumWidth(260)
        self.search.setClearButtonEnabled(True)
        fr.addWidget(self.search, 2); fr.addWidget(QLabel("Folder:")); fr.addWidget(self.folder_combo, 1)
        l2.addLayout(fr)
        self.model = MeshModel(self)
        self.proxy = MeshFilter(self); self.proxy.setSourceModel(self.model)
        self.table = MeshTableView()
        self.header = CheckHeader(self.table)
        self.table.setHorizontalHeader(self.header)
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(C_NAME, Qt.AscendingOrder)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setTextElideMode(Qt.ElideMiddle)  # long /Game paths keep their start and the asset name
        self.header.setSectionResizeMode(QHeaderView.Interactive)
        self.header.setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        for i, w in enumerate([34, 190, 110, 80, 80, 50, 150, 300]):
            self.table.setColumnWidth(i, w)
        self.table.setItemDelegateForColumn(C_CHECK, CheckDelegate(self.table))
        self.header.toggled.connect(self._toggle_shown)
        self.count_label = QLabel("")
        # table on the left, 3D preview of the selected row's GLB on the right
        self.preview = GlbPreview(self)
        self.table_split = QSplitter(Qt.Horizontal)
        self.table_split.addWidget(self.table)
        self.table_split.addWidget(self.preview)
        self.table_split.setStretchFactor(0, 3)
        self.table_split.setStretchFactor(1, 1)
        self.table_split.setSizes([900, 360])
        self.table.selectionModel().currentRowChanged.connect(self._preview_current)
        l2.addWidget(self.table_split); l2.addWidget(self.count_label)
        self.search.textChanged.connect(self._filters_changed)
        self.folder_combo.currentIndexChanged.connect(self._filters_changed)
        self.model.dataChanged.connect(lambda *_: self._update_counts())
        self.model.modelReset.connect(self._update_counts)
        self.scan_warnings: list[str] = []

        # 3. output
        g3 = QGroupBox("3. Output")
        f3 = QFormLayout(g3)
        f3.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.out_edit = QLineEdit(self.qs.value("out_dir", "", str))
        self.out_edit.setPlaceholderText("Folder for the .glb files (created if it does not exist)")
        self.out_edit.textChanged.connect(lambda *_: (self._update_actions(), self._refresh_preview()))
        ob2 = QPushButton("Browse..."); ob2.clicked.connect(self._pick_out)
        r = QHBoxLayout(); r.addWidget(self.out_edit); r.addWidget(ob2)
        f3.addRow("Output folder:", r)
        self.rb_keep = QRadioButton("Keep project organisation"); self.rb_flat = QRadioButton("Flat")
        (self.rb_flat if self.qs.value("layout", "keep", str) == "flat" else self.rb_keep).setChecked(True)
        self.rb_flat.toggled.connect(lambda *_: self._refresh_preview())
        r = QHBoxLayout(); r.addWidget(self.rb_keep); r.addWidget(self.rb_flat); r.addStretch(1)
        f3.addRow("Layout:", r)
        self.policy = QComboBox()
        self.policy.addItem("Add a numeric suffix", CollisionPolicy.SUFFIX.value)
        self.policy.addItem("Skip the duplicate", CollisionPolicy.SKIP.value)
        self.policy.addItem("Overwrite", CollisionPolicy.OVERWRITE.value)
        self.policy.setCurrentIndex(max(0, self.policy.findData(self.qs.value("policy", "suffix", str))))
        f3.addRow("If a file name already exists:", self.policy)
        self.export_btn = QPushButton("Export"); self.export_btn.clicked.connect(self.export)
        self.export_btn.setDefault(True)  # the primary action: drawn in the accent colour
        self.export_btn.setMinimumWidth(170)
        self.cancel_btn = QPushButton("Cancel"); self.cancel_btn.setEnabled(False); self.cancel_btn.clicked.connect(self._cancel)
        self.open_btn = QPushButton("Open output folder"); self.open_btn.clicked.connect(self._open_out)
        r = QHBoxLayout(); r.addWidget(self.export_btn); r.addWidget(self.cancel_btn); r.addWidget(self.open_btn); r.addStretch(1)
        f3.addRow(r)

        self.progress = QProgressBar(); self.progress.setRange(0, 1); self.progress.setValue(0)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(5000)
        self.log.setPlaceholderText("Log output from Unreal and Blender appears here.")

        split = QSplitter(Qt.Vertical)
        top = QWidget(); tl = QVBoxLayout(top); tl.setContentsMargins(0, 0, 0, 0); tl.addWidget(g2)
        bottom = QWidget(); bl = QVBoxLayout(bottom); bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(g3); bl.addWidget(self.progress); bl.addWidget(self.log)
        split.addWidget(top); split.addWidget(bottom); split.setStretchFactor(0, 3); split.setStretchFactor(1, 2)
        v.addWidget(split, 1)
        self.project_ok = False
        self.project = None
        self._refresh_engine()
        self._update_counts()

    # ---- settings -> core
    def current_settings(self) -> Settings:
        return Settings(
            project_dir=self.project_edit.text().strip(),
            engine_override=self.engine_override,
            blender_path=self.qs.value("blender_path", "", str),
            include_engine_content=self.qs.value("include_engine", False, bool),
            out_dir=self.out_edit.text().strip(),
            layout=Layout.FLAT if self.rb_flat.isChecked() else Layout.KEEP,
            policy=CollisionPolicy(self.policy.currentData()),
            keep_fbx=self.qs.value("keep_fbx", False, bool),
            fbx_dir=self.qs.value("fbx_dir", "", str),
        )

    def _persist(self) -> None:
        s = self.current_settings()
        self.qs.setValue("project_dir", s.project_dir)
        self.qs.setValue("out_dir", s.out_dir)
        self.qs.setValue("layout", s.layout.value)
        self.qs.setValue("policy", s.policy.value)
        self.qs.setValue("engine_override", s.engine_override)

    # ---- pickers
    def _pick_project(self):
        p = QFileDialog.getExistingDirectory(self, "Select the folder containing the .uproject", self.project_edit.text())
        if p:
            self.project_edit.setText(p)
            self._refresh_engine()

    def _enable_python(self):
        proj = self.project
        if proj is None:
            return
        if editor_running_on_project(proj.uproject):
            QMessageBox.warning(self, "Close Unreal first",
                                f"The Unreal Editor appears to be open on {proj.name}. Close it, then try again, "
                                "so it does not overwrite the change.")
            return
        answer = QMessageBox.question(
            self, "Enable the Python plugin?",
            f"Turn on the Python Editor Script Plugin in {proj.uproject.name}?\n\n"
            "This is the same change as enabling it in Unreal's Plugins window. The plugin will then also load when "
            "you open the project in Unreal. The current file is kept as a backup next to it.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
        if answer != QMessageBox.Yes:
            return
        try:
            backup = enable_python_plugin(proj)
        except ToolError as e:
            QMessageBox.critical(self, "Could not enable the plugin", str(e))
            return
        self.log.appendPlainText(f"Enabled the Python Editor Script Plugin in {proj.uproject} "
                                 f"(original saved as {backup.name}).")
        self._refresh_engine()

    def _pick_engine(self):
        p = QFileDialog.getExistingDirectory(self, "Select the Unreal Engine root (contains 'Engine')", self.engine_override)
        if p:
            self.engine_override = p
            self._refresh_engine()

    def _pick_out(self):
        p = QFileDialog.getExistingDirectory(self, "Select output folder", self.out_edit.text())
        if p:
            self.out_edit.setText(p)

    def _open_out(self):
        p = self.out_edit.text().strip()
        if p and Path(p).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            QMessageBox.information(self, "Output folder", "The output folder does not exist yet.")

    def open_settings(self):
        SettingsDialog(self.qs, self).exec()

    def _refresh_engine(self):
        txt = self.project_edit.text().strip()
        self.project_ok = False
        self.project = None
        warning, colour, show_enable = "", "", False
        if not txt:
            self.engine_label.setText("Choose the folder that contains your .uproject file.")
        else:
            try:
                proj = load_project(txt)
                eng = resolve_engine(proj.engine_association, self.engine_override or None)
                self.engine_label.setText(f"{proj.name}  ·  UE {proj.engine_association or '?'}  ·  {eng.root}  "
                                          f"({eng.source})")
                self.engine_label.setToolTip(str(eng.root))
                self.project = proj
                state = proj.python_plugin_state
                self.project_ok = state != "disabled"
                if state == "absent":
                    warning, colour = ("ⓘ This project does not list the Python Editor Script Plugin. The tool turns it "
                                       "on for its own Unreal runs only; your .uproject is not changed."), "gray"
                elif state == "disabled":
                    warning, colour, show_enable = ("⚠ This project disables the Python Editor Script Plugin, which "
                                                    "the tool needs. Enable it to scan and export."), "#d08a00", True
            except ToolError as e:
                self.engine_label.setText(f"⚠ {e}")
        self.setWindowTitle(f"{proj.name} — UE Mesh to GLB" if self.project_ok else "UE Mesh to GLB")
        self.project_warning.setText(warning)
        self.project_warning.setStyleSheet(f"color: {colour};" if colour else "")
        self.enable_python_btn.setVisible(show_enable)
        self.project_warning_row.setVisible(bool(warning))
        self._update_actions()

    # ---- table helpers
    def _filters_changed(self):
        self.proxy.set_text(self.search.text())
        self.proxy.set_folder(self.folder_combo.currentData() or "")
        self._update_counts()

    def _toggle_shown(self):
        """Header checkbox: tick every shown row, or untick them all if they are all ticked already."""
        self.set_shown_checked(self.proxy.shown_check_state() != Qt.Checked)

    def set_shown_checked(self, state: bool):
        self.model.set_checked(self.proxy.shown_paths(), state)
        self._update_counts()

    def _update_counts(self):
        total, shown, ticked = len(self.model.meshes), self.proxy.rowCount(), len(self.model.checked)
        if not total:
            text = "No meshes yet. Choose a project and press Scan."
        else:
            text = f"{total} meshes  ·  {shown} shown  ·  {ticked} to export"
            if self.scan_warnings:
                n = len(self.scan_warnings)
                text += f"  ·  ⚠ {n} scan warning{'s' if n != 1 else ''} (see the log)"
        self.count_label.setText(text)
        self.count_label.setToolTip("\n".join(self.scan_warnings))
        self.header.set_state(self.proxy.shown_check_state())
        self._update_actions()

    def _preview_current(self, current, _previous=None):
        if not current.isValid():
            return
        mesh = self.model.meshes[self.proxy.mapToSource(current).row()]
        self.preview.set_glb(self.glb_for(mesh) or "", mesh.name)

    def glb_for(self, mesh: MeshInfo) -> str | None:
        """The GLB to preview: the one this session exported, else one already in the output folder from an
        earlier export (where the chosen layout puts it, then where the other layout would)."""
        if mesh.asset_path in self.model.glb:
            return self.model.glb[mesh.asset_path]
        out = self.out_edit.text().strip()
        if not out:
            return None
        first = Layout.FLAT if self.rb_flat.isChecked() else Layout.KEEP
        for layout in (first, Layout.KEEP if first == Layout.FLAT else Layout.FLAT):
            p = Path(out) / relative_target(mesh, layout)
            if p.is_file():
                return str(p)
        return None

    def _refresh_preview(self):
        if hasattr(self, "table"):
            self._preview_current(self.table.currentIndex())

    def _populate_folders(self):
        self.folder_combo.blockSignals(True)
        self.folder_combo.clear()
        self.folder_combo.addItem("All folders", "")
        for f in sorted({m.folder for m in self.model.meshes}):
            self.folder_combo.addItem(f, f)
        self.folder_combo.blockSignals(False)
        self._filters_changed()

    # ---- jobs
    def _busy(self, busy: bool):
        self._running = busy
        self.settings_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)
        self._update_actions()

    def is_busy(self) -> bool:
        return getattr(self, "_running", False)

    def _update_actions(self):
        """Enable Scan / Export only when they can run, and say why not in their tooltips."""
        if not hasattr(self, "export_btn"):
            return  # still building the window
        busy = self.is_busy()
        self.scan_btn.setEnabled(self.project_ok and not busy)
        self.scan_btn.setToolTip(
            "" if self.project_ok else
            "Enable the Python Editor Script Plugin first." if self.project is not None else
            "Choose a folder that contains a .uproject file first.")
        n = len(self.model.checked)
        self.export_btn.setText(f"Export {n} mesh{'es' if n != 1 else ''}" if n else "Export")
        why = ("Tick at least one mesh to export." if not n else
               "Choose an output folder first." if not self.out_edit.text().strip() else "")
        self.export_btn.setEnabled(not why and not busy)
        self.export_btn.setToolTip(why)

    def _start(self, worker: Worker):
        self.worker = worker
        worker.log.connect(self.log.appendPlainText)
        worker.progress.connect(lambda d, t: (self.progress.setRange(0, t), self.progress.setValue(d)))
        worker.failed.connect(self._failed)
        worker.cancelled.connect(lambda: self.log.appendPlainText("Cancelled."))
        worker.finished.connect(lambda: self._busy(False))
        self._busy(True)
        worker.start()

    def _failed(self, msg: str):
        self.log.appendPlainText("ERROR: " + msg)
        title = "Export failed" if getattr(self.worker, "kind", "") == "export" else "Scan failed"
        QMessageBox.critical(self, title, msg + "\n\nThe log at the bottom of the window has the details.")

    def _cancel(self):
        if self.worker:
            self.log.appendPlainText("Cancelling...")
            self.worker.cancel()

    def scan(self):
        self._persist()
        s = self.current_settings()
        self.log.appendPlainText("--- Scan ---")
        w = Worker(lambda cb, ev: scan_project(s, cb, ev), self)
        w.kind = "scan"
        w.result.connect(self._scan_done)
        self._start(w)

    def _scan_done(self, result):
        meshes, warnings = result
        self.scan_warnings = list(warnings)
        self.model.set_meshes(meshes)
        self._populate_folders()

    def export(self):
        self._persist()
        meshes = self.model.selected_meshes()
        if not meshes:
            QMessageBox.information(self, "Nothing selected", "Tick at least one mesh first.")
            return
        s = self.current_settings()
        if not s.out_dir:
            QMessageBox.information(self, "Output folder", "Choose an output folder first.")
            return
        self.model.clear_results()
        self.log.appendPlainText(f"--- Export {len(meshes)} mesh(es) ---")
        w = Worker(lambda cb, ev: export_meshes(s, meshes, cb, ev), self)
        w.kind = "export"
        w.status.connect(self.model.set_status)
        w.verified.connect(self.model.set_verified)
        w.result.connect(self._export_done)
        self._start(w)

    def _export_done(self, results):
        for r in results:
            if r.status == "converted" and r.glb_path:
                self.model.glb[r.mesh.asset_path] = r.glb_path
        self._preview_current(self.table.currentIndex())
        text = format_summary(results)
        self.log.appendPlainText("\n" + text)
        s = summarize(results)
        box = QMessageBox(self)
        box.setWindowTitle("Export finished")
        box.setIcon(QMessageBox.Information if not (s["failed"] or s["mismatches"]) else QMessageBox.Warning)
        box.setText(f"{s['succeeded']} succeeded, {s['failed']} failed, {s['skipped']} skipped.")
        box.setDetailedText(text)
        open_b = box.addButton("Open output folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is open_b:
            self._open_out()

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(15000)
        self._persist()
        super().closeEvent(e)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("UE Mesh to GLB")
    app.setApplicationDisplayName("UE Mesh to GLB")
    from .icon import app_icon
    app.setWindowIcon(app_icon())  # also the Dock / taskbar icon while running
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
