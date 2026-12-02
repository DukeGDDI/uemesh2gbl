"""Settings (macOS: the app menu's Settings..., Cmd+,): rarely changed tool settings."""
from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
                               QPushButton)

from ..core import blender as blender_mod


class SettingsDialog(QDialog):
    def __init__(self, qs: QSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(560)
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
        self.keep.toggled.connect(lambda on: (self.fbx_dir.setEnabled(on), fb.setEnabled(on)))
        self.fbx_dir.setEnabled(self.keep.isChecked()); fb.setEnabled(self.keep.isChecked())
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
