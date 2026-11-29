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
from ..core.models import CollisionPolicy, Layout, Settings
from ..core.pipeline import export_meshes, format_summary, scan_project, summarize
from ..core.project import load_project
from .mesh_table import C_CHECK, MeshFilter, MeshModel
from .preview import GlbPreview
from .worker import Worker


class SettingsDialog(QDialog):
    def __init__(self, qs: QSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.qs = qs
        form = QFormLayout(self)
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
        self.setWindowTitle("ue-mesh-to-glb")
        self.resize(1200, 800)
        self.qs = qs if qs is not None else QSettings("ue-mesh-to-glb", "ue-mesh-to-glb")
        self.worker: Worker | None = None
        self.engine_override = self.qs.value("engine_override", "", str)

        root = QWidget(); self.setCentralWidget(root)
        v = QVBoxLayout(root)

        # 1. project + engine
        g1 = QGroupBox("1. Unreal project")
        f1 = QFormLayout(g1)
        self.project_edit = QLineEdit(self.qs.value("project_dir", "", str))
        self.project_edit.editingFinished.connect(self._refresh_engine)
        pb = QPushButton("Browse..."); pb.clicked.connect(self._pick_project)
        r = QHBoxLayout(); r.addWidget(self.project_edit); r.addWidget(pb)
        f1.addRow("Folder with the .uproject:", r)
        self.engine_label = QLabel("")
        self.engine_label.setWordWrap(True)
        ob = QPushButton("Override..."); ob.clicked.connect(self._pick_engine)
        r = QHBoxLayout(); r.addWidget(self.engine_label, 1); r.addWidget(ob)
        f1.addRow("Engine:", r)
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
        fr.addWidget(self.search, 2); fr.addWidget(QLabel("Folder:")); fr.addWidget(self.folder_combo, 1)
        self.sel_all = QPushButton("Select all"); self.sel_none = QPushButton("Select none")
        self.sel_filtered = QPushButton("Select filtered")
        for b in (self.sel_all, self.sel_none, self.sel_filtered):
            fr.addWidget(b)
        l2.addLayout(fr)
        self.model = MeshModel(self)
        self.proxy = MeshFilter(self); self.proxy.setSourceModel(self.model)
        self.table = QTableView(); self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        for i, w in enumerate([30, 170, 320, 220, 80, 80, 50, 170, 220, 80]):
            self.table.setColumnWidth(i, w)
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
        self.sel_all.clicked.connect(lambda: self._select(False, True))
        self.sel_none.clicked.connect(lambda: self._select(False, False))
        self.sel_filtered.clicked.connect(lambda: self._select(True, True))
        self.model.dataChanged.connect(lambda *_: self._update_counts())

        # 3. output
        g3 = QGroupBox("3. Output")
        f3 = QFormLayout(g3)
        self.out_edit = QLineEdit(self.qs.value("out_dir", "", str))
        ob2 = QPushButton("Browse..."); ob2.clicked.connect(self._pick_out)
        r = QHBoxLayout(); r.addWidget(self.out_edit); r.addWidget(ob2)
        f3.addRow("Output folder:", r)
        self.rb_keep = QRadioButton("Keep project organisation"); self.rb_flat = QRadioButton("Flat")
        (self.rb_flat if self.qs.value("layout", "keep", str) == "flat" else self.rb_keep).setChecked(True)
        r = QHBoxLayout(); r.addWidget(self.rb_keep); r.addWidget(self.rb_flat); r.addStretch(1)
        f3.addRow("Layout:", r)
        self.policy = QComboBox()
        self.policy.addItem("Add a numeric suffix", CollisionPolicy.SUFFIX.value)
        self.policy.addItem("Skip the duplicate", CollisionPolicy.SKIP.value)
        self.policy.addItem("Overwrite", CollisionPolicy.OVERWRITE.value)
        self.policy.setCurrentIndex(max(0, self.policy.findData(self.qs.value("policy", "suffix", str))))
        f3.addRow("If a file name already exists:", self.policy)
        self.export_btn = QPushButton("Export"); self.export_btn.clicked.connect(self.export)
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
        self._refresh_engine()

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
        if not txt:
            self.engine_label.setText("Pick a project folder.")
            return
        try:
            proj = load_project(txt)
            eng = resolve_engine(proj.engine_association, self.engine_override or None)
            msg = f"{proj.name}: UE {proj.engine_association or '?'}  ->  {eng.root} ({eng.source})"
            if not proj.python_plugin_enabled:
                msg += "\nWarning: Python Editor Script Plugin is not enabled in this project."
            self.engine_label.setText(msg)
        except ToolError as e:
            self.engine_label.setText(str(e))

    # ---- table helpers
    def _filters_changed(self):
        self.proxy.set_text(self.search.text())
        self.proxy.set_folder(self.folder_combo.currentData() or "")
        self._update_counts()

    def _select(self, filtered_only: bool, state: bool):
        self.model.beginResetModel()
        if filtered_only:
            for r in range(self.proxy.rowCount()):
                p = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
                (self.model.checked.add if state else self.model.checked.discard)(self.model.meshes[p].asset_path)
        elif state:
            self.model.checked = {m.asset_path for m in self.model.meshes}
        else:
            self.model.checked.clear()
        self.model.endResetModel()
        self._update_counts()

    def _update_counts(self):
        self.count_label.setText(
            f"{len(self.model.meshes)} meshes, {self.proxy.rowCount()} shown, {len(self.model.checked)} selected")

    def _preview_current(self, current, _previous=None):
        if not current.isValid():
            return
        mesh = self.model.meshes[self.proxy.mapToSource(current).row()]
        self.preview.set_glb(self.model.glb.get(mesh.asset_path) or "", mesh.name)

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
        for w in (self.scan_btn, self.export_btn, self.settings_btn):
            w.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)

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
        QMessageBox.critical(self, "Something went wrong", msg)

    def _cancel(self):
        if self.worker:
            self.log.appendPlainText("Cancelling...")
            self.worker.cancel()

    def scan(self):
        self._persist()
        s = self.current_settings()
        self.log.appendPlainText("--- Scan ---")
        w = Worker(lambda cb, ev: scan_project(s, cb, ev), self)
        w.result.connect(self._scan_done)
        self._start(w)

    def _scan_done(self, result):
        meshes, warnings = result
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
        w.status.connect(lambda p, st, msg: self.model.set_status(p, st + (f": {msg}" if msg else "")))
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
