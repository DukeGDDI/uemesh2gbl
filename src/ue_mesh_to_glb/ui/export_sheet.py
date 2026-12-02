"""The Export sheet: confirms where the ticked meshes go (the project's export folder) and how name clashes are
handled, at each export. On macOS it slides down from the window's title bar; elsewhere it is window-modal."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QRadioButton,
                               QVBoxLayout)

from ..core.models import CollisionPolicy, Layout, MeshInfo
from ..core.outputs import relative_target

POLICIES = [(CollisionPolicy.SUFFIX, "Keep both (add a number to the new file)"),
            (CollisionPolicy.SKIP, "Skip that mesh"),
            (CollisionPolicy.OVERWRITE, "Replace the existing file")]


class ExportSheet(QDialog):
    def __init__(self, parent, meshes: list[MeshInfo], export_dir: str | Path, layout: Layout,
                 policy: CollisionPolicy):
        super().__init__(parent)
        self.meshes = meshes
        self.export_dir = Path(export_dir)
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
        self.dest = QLabel(str(self.export_dir))
        self.dest.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.dest.setToolTip("The project's export folder (change it in Project Settings)")
        form.addRow("Save to:", self.dest)
        self.rb_keep = QRadioButton("Keep the Unreal project's folder structure")
        self.rb_flat = QRadioButton("Put every file in the export folder")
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
        note = QLabel("These choices are saved in the project.")
        note.setStyleSheet("color: gray;")
        v.addWidget(note)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.export_btn = self.buttons.addButton("Export", QDialogButtonBox.AcceptRole)
        for b in self.buttons.buttons():  # only Export may be the default: Return exports
            b.setAutoDefault(False)
        self.export_btn.setAutoDefault(True)
        self.export_btn.setDefault(True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)

        for sig in (self.rb_flat.toggled, self.policy_box.currentIndexChanged):
            sig.connect(self._update)
        self._update()

    # ---- values
    def layout(self) -> Layout:
        return Layout.FLAT if self.rb_flat.isChecked() else Layout.KEEP

    def policy(self) -> CollisionPolicy:
        return CollisionPolicy(self.policy_box.currentData())

    def _update(self, *_):
        self.warning.setVisible(self.policy() == CollisionPolicy.OVERWRITE)
        if self.meshes:
            self.example.setText(f"For example: {self.export_dir / relative_target(self.meshes[0], self.layout())}")
