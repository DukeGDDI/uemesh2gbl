"""The Export sheet: where the ticked meshes go and how name clashes are handled, confirmed at each export.
On macOS it slides down from the window's title bar; elsewhere it is a window-modal dialog."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QVBoxLayout)

from ..core.models import CollisionPolicy, Layout, MeshInfo
from ..core.outputs import relative_target

POLICIES = [(CollisionPolicy.SUFFIX, "Keep both (add a number to the new file)"),
            (CollisionPolicy.SKIP, "Skip that mesh"),
            (CollisionPolicy.OVERWRITE, "Replace the existing file")]


class ExportSheet(QDialog):
    def __init__(self, parent, meshes: list[MeshInfo], out_dir: str, layout: Layout, policy: CollisionPolicy):
        super().__init__(parent)
        self.meshes = meshes
        self.setWindowTitle("Export")
        self.setMinimumWidth(620)
        if sys.platform == "darwin":
            self.setWindowFlag(Qt.Sheet, True)
        self.setWindowModality(Qt.WindowModal)
        v = QVBoxLayout(self)
        n = len(meshes)
        title = QLabel(f"Export {n} mesh{'es' if n != 1 else ''} to GLB")
        title.setStyleSheet("font-weight: bold; font-size: 15px;")
        v.addWidget(title)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.folder = QLineEdit(out_dir)
        self.folder.setPlaceholderText("Folder for the .glb files (created if it does not exist)")
        browse = QPushButton("Browse...")
        browse.setAutoDefault(False)  # Return means Export, not Browse
        browse.clicked.connect(self._browse)
        row = QHBoxLayout(); row.addWidget(self.folder, 1); row.addWidget(browse)
        form.addRow("Save to:", row)

        self.rb_keep = QRadioButton("Keep the project's folder structure")
        self.rb_flat = QRadioButton("Put every file in this one folder")
        grp = QButtonGroup(self); grp.addButton(self.rb_keep); grp.addButton(self.rb_flat)
        (self.rb_flat if layout == Layout.FLAT else self.rb_keep).setChecked(True)
        col = QVBoxLayout(); col.setSpacing(2); col.addWidget(self.rb_keep); col.addWidget(self.rb_flat)
        form.addRow("Folders:", col)

        self.policy_box = QComboBox()
        for pol, label in POLICIES:
            self.policy_box.addItem(label, pol.value)
        self.policy_box.setCurrentIndex(max(0, self.policy_box.findData(policy.value)))
        form.addRow("If a file exists:", self.policy_box)
        v.addLayout(form)

        self.example = QLabel("")
        self.example.setStyleSheet("color: gray;")
        self.example.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.example)
        self.warning = QLabel("⚠ Existing .glb files with the same name will be replaced.")
        self.warning.setStyleSheet("color: #d08a00;")
        v.addWidget(self.warning)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.export_btn = self.buttons.addButton("Export", QDialogButtonBox.AcceptRole)
        for b in self.buttons.buttons():  # only Export may be the default: Return exports
            b.setAutoDefault(False)
        self.export_btn.setAutoDefault(True)
        self.export_btn.setDefault(True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)

        for sig in (self.folder.textChanged, self.rb_flat.toggled, self.policy_box.currentIndexChanged):
            sig.connect(self._update)
        self._update()

    def _browse(self):
        p = QFileDialog.getExistingDirectory(self, "Choose the output folder", self.folder.text())
        if p:
            self.folder.setText(p)

    # ---- values
    def out_dir(self) -> str:
        return self.folder.text().strip()

    def layout(self) -> Layout:
        return Layout.FLAT if self.rb_flat.isChecked() else Layout.KEEP

    def policy(self) -> CollisionPolicy:
        return CollisionPolicy(self.policy_box.currentData())

    def _update(self, *_):
        out = self.out_dir()
        self.export_btn.setEnabled(bool(out))
        self.export_btn.setToolTip("" if out else "Choose a folder to save to.")
        self.warning.setVisible(self.policy() == CollisionPolicy.OVERWRITE)
        if out and self.meshes:
            m = self.meshes[0]
            self.example.setText(f"For example: {Path(out) / relative_target(m, self.layout())}")
        else:
            self.example.setText("")
