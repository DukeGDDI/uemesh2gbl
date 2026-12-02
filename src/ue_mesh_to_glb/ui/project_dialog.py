"""New Project and Project Settings: one form, two modes. On macOS both appear as sheets."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QVBoxLayout)

from ..core.errors import ProjectError
from ..core.models import CollisionPolicy, Layout
from ..core.project import PROJECT_FILE, Project, ProjectSettings, validate_export_folder
from ..core.uproject import find_uproject, parse_uproject
from .export_sheet import POLICIES


class ProjectDialog(QDialog):
    """mode "new": choose a project folder + source and create the project (self.project after accept).
    mode "edit": change an open project's source and settings (applied to *project* on accept, not saved)."""

    def __init__(self, parent, mode: str = "new", project: Project | None = None, source_hint: str = "",
                 settings: ProjectSettings | None = None):
        super().__init__(parent)
        assert mode in ("new", "edit")
        self.mode, self.project = mode, project
        self.setWindowTitle("New Project" if mode == "new" else "Project Settings")
        self.setMinimumWidth(640)
        if sys.platform == "darwin":
            self.setWindowFlag(Qt.Sheet, True)
        self.setWindowModality(Qt.WindowModal)
        s = project.settings if project is not None else (settings or ProjectSettings())

        v = QVBoxLayout(self)
        title = QLabel("New Project" if mode == "new" else f"Project Settings — {project.name}")
        title.setStyleSheet("font-weight: bold; font-size: 15px;")
        v.addWidget(title)
        if mode == "new":
            intro = QLabel("A project is a folder that remembers which Unreal project to export from, your "
                           f"settings, and the exported .glb files. It is saved as {PROJECT_FILE} in that folder.")
            intro.setWordWrap(True)
            intro.setStyleSheet("color: gray;")
            v.addWidget(intro)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.folder = QLineEdit()
        if mode == "new":
            self.folder.setPlaceholderText("Folder for the project and its exports (created if needed)")
            form.addRow("Project folder:", self._with_browse(self.folder, self._browse_folder))
        self.source = QLineEdit(source_hint if mode == "new" else (str(project.source_path() or
                                                                         project.source_label())))
        self.source.setPlaceholderText("The Unreal project: its folder or its .uproject file")
        form.addRow("Unreal project:", self._with_browse(self.source, self._browse_source))
        self.source_info = QLabel("")
        self.source_info.setStyleSheet("color: gray;")
        form.addRow("", self.source_info)

        self.export_folder = QLineEdit(s.export_folder)
        self.export_folder.setToolTip("A folder inside the project. Use '.' to export into the project folder itself.")
        form.addRow("Export folder:", self.export_folder)
        self.rb_keep = QRadioButton("Keep the Unreal project's folder structure")
        self.rb_flat = QRadioButton("Put every file in the export folder")
        grp = QButtonGroup(self); grp.addButton(self.rb_keep); grp.addButton(self.rb_flat)
        (self.rb_flat if s.layout == Layout.FLAT else self.rb_keep).setChecked(True)
        col = QVBoxLayout(); col.setSpacing(2); col.addWidget(self.rb_keep); col.addWidget(self.rb_flat)
        form.addRow("Folders:", col)
        self.policy_box = QComboBox()
        for pol, label in POLICIES:
            self.policy_box.addItem(label, pol.value)
        self.policy_box.setCurrentIndex(max(0, self.policy_box.findData(s.if_exists.value)))
        form.addRow("If a file exists:", self.policy_box)
        self.engine_content = QCheckBox("Include engine and plugin content when scanning")
        self.engine_content.setChecked(s.include_engine_content)
        form.addRow("", self.engine_content)
        self.keep_fbx = QCheckBox("Keep the intermediate FBX files (in the project's fbx folder)")
        self.keep_fbx.setChecked(s.keep_fbx)
        form.addRow("", self.keep_fbx)
        v.addLayout(form)

        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #d64545;")
        v.addWidget(self.error)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok_btn = self.buttons.addButton("Create Project" if mode == "new" else "Save", QDialogButtonBox.AcceptRole)
        for b in self.buttons.buttons():
            b.setAutoDefault(False)
        self.ok_btn.setAutoDefault(True)
        self.ok_btn.setDefault(True)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)
        for w in (self.folder, self.source, self.export_folder):
            w.textChanged.connect(self._validate)
        self._validate()

    def _with_browse(self, edit: QLineEdit, slot) -> QHBoxLayout:
        b = QPushButton("Choose...")
        b.setAutoDefault(False)
        b.clicked.connect(slot)
        row = QHBoxLayout(); row.addWidget(edit, 1); row.addWidget(b)
        return row

    def _browse_folder(self):
        p = QFileDialog.getExistingDirectory(self, "Choose or create the project folder", self.folder.text())
        if p:
            self.folder.setText(p)

    def _browse_source(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose the Unreal project", self.source.text(),
                                           "Unreal project (*.uproject)")
        if p:
            self.source.setText(p)

    # ---- values
    def project_settings(self) -> ProjectSettings:
        return ProjectSettings(export_folder=self.export_folder.text().strip() or "glb",
                               layout=Layout.FLAT if self.rb_flat.isChecked() else Layout.KEEP,
                               if_exists=CollisionPolicy(self.policy_box.currentData()),
                               include_engine_content=self.engine_content.isChecked(),
                               keep_fbx=self.keep_fbx.isChecked())

    def problem(self) -> str:
        """Why the form cannot be accepted yet ('' when it can)."""
        self.source_info.setText("")
        src = self.source.text().strip()
        if self.mode == "new":
            folder = self.folder.text().strip()
            if not folder:
                return "Choose a folder for the project."
            if (Path(folder).expanduser() / PROJECT_FILE).exists():
                return "That folder is already a project. Use Open Project instead."
        if not src:
            return "Choose the Unreal project to export from."
        try:
            up = parse_uproject(find_uproject(src))
            where = str(up.uproject).replace(str(Path.home()), "~", 1)
            self.source_info.setText(f"{up.name} · UE {up.engine_association or '?'} · {where}")
        except ProjectError as e:
            return str(e)
        base = Path(self.folder.text().strip()).expanduser() if self.mode == "new" else self.project.folder
        try:
            validate_export_folder(base, self.export_folder.text().strip() or "glb")
        except ProjectError as e:
            return str(e)
        return ""

    def _validate(self, *_):
        why = self.problem()
        self.error.setText(why if (self.folder.text() or self.source.text() or self.mode == "edit") else "")
        self.ok_btn.setEnabled(not why)

    def _accept(self):
        if self.problem():
            return
        try:
            if self.mode == "new":
                self.project = Project.create(self.folder.text().strip(), self.source.text().strip(),
                                              self.project_settings())
            else:
                self.project.set_source(self.source.text().strip())
                self.project.set_settings(self.project_settings())
        except ProjectError as e:
            self.error.setText(str(e))
            return
        self.accept()
