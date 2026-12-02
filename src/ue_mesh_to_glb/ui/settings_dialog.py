"""App Settings (macOS: the app menu's Settings..., Cmd+,): this machine's tool paths. Everything about a project
lives in its uemesh2glb.json instead (Project > Project Settings...)."""
from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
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
        b = QPushButton("Choose...")
        b.clicked.connect(self._pick_file)
        row = QHBoxLayout(); row.addWidget(self.blender); row.addWidget(b)
        form.addRow("Blender:", row)
        note = QLabel("Unreal Engine installs are found automatically. To use a different one for a project, choose "
                      "Project › Engine for This Machine...")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        form.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _pick_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose the Blender application or executable", self.blender.text())
        if p:
            self.blender.setText(p)

    def _save(self):
        self.qs.setValue("blender_path", self.blender.text().strip())
        self.accept()
