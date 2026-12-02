"""Thin PySide6 front end over ue_mesh_to_glb.core.

Layout: menus and a slim toolbar for commands, a status bar for state and progress, a hidden-by-default log panel,
and the rest of the window for finding, ticking and previewing meshes (folder sidebar | mesh table | 3D preview).
Where the GLBs go is confirmed in the Export sheet at each export.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSplitter, QStackedWidget,
                               QTableView, QToolBar, QVBoxLayout, QWidget)

from ..core.engine import resolve_engine
from ..core.errors import ToolError
from ..core.models import CollisionPolicy, Layout, MeshInfo, Settings
from ..core.outputs import relative_target
from ..core.pipeline import export_meshes, format_summary, scan_project, summarize
from ..core.project import editor_running_on_project, enable_python_plugin, load_project
from .export_sheet import ExportSheet
from .folder_tree import FolderTree
from .mesh_table import (C_CHECK, C_NAME, COLUMNS, CheckDelegate, CheckHeader, MeshFilter, MeshModel,
                         MeshTableView)
from .preview import GlbPreview
from .settings_dialog import SettingsDialog
from .worker import Worker

README = Path(__file__).resolve().parents[3] / "README.md"
MAX_RECENT = 8
STATE_VERSION = 2  # bump when the window's docks / columns change, so stale saved layouts are ignored
COLUMN_WIDTHS = [34, 190, 110, 80, 80, 50, 150, 300]
SHOW_ALL, SHOW_PROBLEMS, SHOW_NOT_EXPORTED = "all", "problems", "not_exported"
PROBLEM_KEYS = {"Warning", "Mismatch", "failed"}


def _list(v) -> list[str]:
    """QSettings returns a str for a one-item list and None for none."""
    if not v:
        return []
    return [v] if isinstance(v, str) else [str(x) for x in v]


class MainWindow(QMainWindow):
    def __init__(self, qs: QSettings | None = None):
        super().__init__()
        self.setWindowTitle("UE Mesh to GLB")
        self.resize(1400, 860)
        self.qs = qs if qs is not None else QSettings("ue-mesh-to-glb", "ue-mesh-to-glb")
        self.worker: Worker | None = None
        self._running = False
        self.project = None
        self.project_ok = False
        self.scan_warnings: list[str] = []
        self.project_dir = self.qs.value("project_dir", "", str)
        self.engine_override = self.qs.value("engine_override", "", str)
        self.out_dir = self.qs.value("out_dir", "", str)
        self.layout = Layout(self.qs.value("layout", "keep", str) or "keep")
        self.policy = CollisionPolicy(self.qs.value("policy", "suffix", str) or "suffix")

        self._build_actions()
        self._build_toolbar()
        self._build_central()
        self._build_status_bar()
        self._build_log_dock()
        self._build_menus()
        self._restore_layout()

        self.set_project(self.project_dir)
        self._update_counts()

    # ================================================================= construction
    def _act(self, text: str, slot=None, shortcut=None, checkable=False, tip: str = "") -> QAction:
        a = QAction(text, self)
        if shortcut is not None:
            a.setShortcuts(shortcut if isinstance(shortcut, list) else [QKeySequence(shortcut)])
        if checkable:
            a.setCheckable(True)
        if tip:
            a.setToolTip(tip)
        if slot is not None:
            (a.toggled if checkable else a.triggered).connect(slot)
        self.addAction(a)  # shortcuts work even while the menu bar is hidden (e.g. full screen)
        return a

    def _build_actions(self):
        A = self._act
        self.act_open = A("Open Project...", self._pick_project, QKeySequence.Open, tip="Open an Unreal project folder")
        self.act_scan = A("Scan Project", self.scan, "Ctrl+R", tip="List every Static Mesh in the project")
        self.act_export = A("Export Ticked...", self.export, "Ctrl+E", tip="Export the ticked meshes to GLB")
        self.act_stop = A("Stop", self._cancel, [QKeySequence("Ctrl+."), QKeySequence(Qt.Key_Escape)],
                          tip="Stop the running scan or export")
        self.act_reveal_out = A("Reveal Output Folder", self._open_out, "Ctrl+Shift+R")
        self.act_open_glb = A("Open GLB in Preview...", lambda: self.preview._open(), "Ctrl+Shift+O")
        self.act_close = A("Close Window", self.close, QKeySequence.Close)
        self.act_settings = A("Settings...", self.open_settings, QKeySequence.Preferences)
        self.act_settings.setMenuRole(QAction.PreferencesRole)
        self.act_find = A("Find", self._focus_search, QKeySequence.Find)
        self.act_tick_sel = A("Tick Selected Rows (Space)", self._tick_selected)
        self.act_tick_all = A("Tick All Shown", lambda: self.set_shown_checked(True), "Ctrl+Shift+A")
        self.act_untick_all = A("Untick All", self._untick_all, "Ctrl+Alt+A")
        self.act_copy_path = A("Copy Asset Path", self._copy_paths, QKeySequence.Copy)
        self.act_sidebar = A("Folder Sidebar", lambda on: self.folders.setVisible(on), "Ctrl+Meta+S", True)
        self.act_preview = A("Preview", lambda on: self.preview.setVisible(on), "Ctrl+Alt+P", True)
        self.act_log = A("Log", lambda on: self.log_dock.setVisible(on), "Ctrl+Alt+L", True)
        self.act_colour = A("Colour Material Slots", lambda on: self.preview.color_slots.setChecked(on),
                            checkable=True)
        self.act_reset = A("Reset Layout", self.reset_layout)
        self.act_engine = A("Choose Engine...", self._pick_engine,
                            tip="Use a different Unreal Engine install than the .uproject asks for")
        self.act_engine_reset = A("Use the Project's Engine", self._reset_engine)
        self.act_enable_python = A("Enable Python Plugin...", self._enable_python)
        self.act_reveal_project = A("Reveal Project", self._reveal_project)
        self.act_readme = A("UE Mesh to GLB Help", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(README))))
        self.act_about = A("About UE Mesh to GLB", self._about)
        self.act_about.setMenuRole(QAction.AboutRole)
        self.act_stop.setEnabled(False)

    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setObjectName("toolbar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        tb.setIconSize(QSize(16, 16))
        self.addToolBar(Qt.TopToolBarArea, tb)
        tb.addAction(self.act_open)
        tb.addAction(self.act_scan)
        tb.addSeparator()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name or path")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(220)
        self.search.setMaximumWidth(420)
        self.search.textChanged.connect(self._filters_changed)
        tb.addWidget(self.search)
        tb.addWidget(QLabel("  Show: "))
        self.show_box = QComboBox()
        self.show_box.addItem("All meshes", SHOW_ALL)
        self.show_box.addItem("Problems only", SHOW_PROBLEMS)
        self.show_box.addItem("Not yet exported", SHOW_NOT_EXPORTED)
        self.show_box.currentIndexChanged.connect(lambda *_: self._apply_show())
        tb.addWidget(self.show_box)
        spacer = QWidget(); spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        self.export_btn = QPushButton("Export...")
        self.export_btn.setDefault(True)  # the primary action: accent colour
        self.export_btn.setMinimumWidth(150)
        self.export_btn.clicked.connect(lambda: self._cancel() if self.is_busy() else self.export())
        tb.addWidget(self.export_btn)
        self.toolbar = tb

    def _build_central(self):
        # plugin banner (only when the user must act)
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        self.banner.setStyleSheet("#banner { background: rgba(208, 138, 0, 0.16); border-radius: 6px; }")
        bl = QHBoxLayout(self.banner); bl.setContentsMargins(10, 6, 10, 6)
        self.banner_text = QLabel("")
        self.banner_text.setWordWrap(True)
        self.banner_btn = QPushButton("Enable...")
        self.banner_btn.clicked.connect(self._enable_python)
        bl.addWidget(self.banner_text, 1); bl.addWidget(self.banner_btn)
        self.banner.hide()

        # mesh list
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
        self.table.setFrameShape(QFrame.NoFrame)
        self.header.setSectionResizeMode(QHeaderView.Interactive)
        self.header.setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        for i, w in enumerate(COLUMN_WIDTHS):
            self.table.setColumnWidth(i, w)
        self.table.setItemDelegateForColumn(C_CHECK, CheckDelegate(self.table))
        self.header.toggled.connect(self._toggle_shown)
        self.table.selectionModel().currentRowChanged.connect(self._preview_current)
        self.model.dataChanged.connect(lambda *_: self._update_counts())
        self.model.modelReset.connect(self._update_counts)

        self.folders = FolderTree()
        self.folders.folder_chosen.connect(self._folder_chosen)
        self.preview = GlbPreview(self)
        self.preview.open_btn.hide()  # File > Open GLB in Preview...
        self.preview.setMinimumWidth(300)
        self.preview.color_slots.toggled.connect(lambda on: self.act_colour.setChecked(on))
        self.act_colour.setChecked(self.preview.color_slots.isChecked())

        self.split = QSplitter(Qt.Horizontal)
        self.split.setObjectName("split")
        self.split.addWidget(self.folders)
        self.split.addWidget(self.table)
        self.split.addWidget(self.preview)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 3)
        self.split.setStretchFactor(2, 2)
        self.split.setChildrenCollapsible(False)

        # empty state: no project / not scanned yet / scanning
        self.welcome = QWidget()
        wl = QVBoxLayout(self.welcome)
        wl.addStretch(1)
        self.welcome_title = QLabel("")
        self.welcome_title.setAlignment(Qt.AlignCenter)
        self.welcome_title.setStyleSheet("font-size: 20px; font-weight: bold;")
        self.welcome_text = QLabel("")
        self.welcome_text.setAlignment(Qt.AlignCenter)
        self.welcome_text.setWordWrap(True)
        self.welcome_text.setStyleSheet("color: gray;")
        self.welcome_btn = QPushButton("")
        self.welcome_btn.setDefault(True)
        self.welcome_btn.setMinimumWidth(220)
        self.welcome_btn.clicked.connect(lambda: self.scan() if self.project_ok else self._pick_project())
        self.recent_label = QLabel("Recent projects")
        self.recent_label.setAlignment(Qt.AlignCenter)
        self.recent_label.setStyleSheet("color: gray; margin-top: 16px;")
        self.recent_list = QListWidget()
        self.recent_list.setMaximumWidth(560)
        self.recent_list.setFrameShape(QFrame.NoFrame)
        self.recent_list.setStyleSheet("QListWidget { background: transparent; }")
        self.recent_list.setCursor(Qt.PointingHandCursor)
        self.recent_list.itemActivated.connect(lambda it: self.set_project(it.data(Qt.UserRole)))
        self.recent_list.itemClicked.connect(lambda it: self.set_project(it.data(Qt.UserRole)))
        for w in (self.welcome_title, self.welcome_text):
            wl.addWidget(w)
        bh = QHBoxLayout(); bh.addStretch(1); bh.addWidget(self.welcome_btn); bh.addStretch(1)
        wl.addLayout(bh)
        wl.addWidget(self.recent_label)
        rh = QHBoxLayout(); rh.addStretch(1); rh.addWidget(self.recent_list, 1); rh.addStretch(1)
        wl.addLayout(rh)
        wl.addStretch(2)

        self.pages = QStackedWidget()
        self.pages.addWidget(self.welcome)
        self.pages.addWidget(self.split)

        root = QWidget()
        v = QVBoxLayout(root)
        v.setContentsMargins(8, 6, 8, 0)
        v.addWidget(self.banner)
        v.addWidget(self.pages, 1)
        self.setCentralWidget(root)

    def _build_status_bar(self):
        sb = self.statusBar()
        self.status_project = QLabel("")
        self.status_counts = QLabel("")
        sb.addWidget(self.status_project)
        self.status_counts.setContentsMargins(18, 0, 0, 0)
        sb.addWidget(self.status_counts, 1)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(300)
        self.progress.setTextVisible(True)
        self.progress.hide()
        sb.addPermanentWidget(self.progress)
        self.out_link = QPushButton("")
        self.out_link.setFlat(True)
        self.out_link.setCursor(Qt.PointingHandCursor)
        self.out_link.clicked.connect(self._open_out)
        sb.addPermanentWidget(self.out_link)

    def _build_log_dock(self):
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setPlaceholderText("Log output from Unreal and Blender appears here.")
        self.log_dock = QDockWidget("Log", self)
        self.log_dock.setObjectName("log")
        self.log_dock.setWidget(self.log)
        self.log_dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.log_dock)
        self.log_dock.visibilityChanged.connect(lambda on: self.act_log.setChecked(on))
        self.log_dock.hide()

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("&File")
        f.addAction(self.act_open)
        self.recent_menu = f.addMenu("Open Recent")
        f.addSeparator()
        for a in (self.act_scan, self.act_export, self.act_stop):
            f.addAction(a)
        f.addSeparator()
        f.addAction(self.act_reveal_out)
        f.addAction(self.act_open_glb)
        f.addSeparator()
        f.addAction(self.act_close)

        e = mb.addMenu("&Edit")
        e.addAction(self.act_copy_path)
        e.addAction(self.act_find)
        e.addSeparator()
        for a in (self.act_tick_sel, self.act_tick_all, self.act_untick_all):
            e.addAction(a)
        e.addSeparator()
        e.addAction(self.act_settings)  # macOS moves it to the app menu

        vm = mb.addMenu("&View")
        for a in (self.act_sidebar, self.act_preview, self.act_log):
            vm.addAction(a)
        vm.addSeparator()
        show = vm.addMenu("Show")
        self.show_group = QActionGroup(self)
        self.show_actions = {}
        for i in range(self.show_box.count()):
            a = QAction(self.show_box.itemText(i), self, checkable=True)
            key = self.show_box.itemData(i)
            a.triggered.connect(lambda _=False, k=key: self.set_show(k))
            self.show_group.addAction(a)
            show.addAction(a)
            self.show_actions[key] = a
        self.show_actions[SHOW_ALL].setChecked(True)
        cols = vm.addMenu("Columns")
        self.column_actions = {}
        for c, name in enumerate(COLUMNS):
            if c in (C_CHECK, C_NAME):
                continue
            a = QAction(name, self, checkable=True)
            a.setChecked(True)
            a.toggled.connect(lambda on, c=c: self.table.setColumnHidden(c, not on))
            cols.addAction(a)
            self.column_actions[c] = a
        vm.addAction(self.act_colour)
        vm.addSeparator()
        vm.addAction(self.act_reset)

        p = mb.addMenu("&Project")
        for a in (self.act_engine, self.act_engine_reset):
            p.addAction(a)
        p.addSeparator()
        p.addAction(self.act_enable_python)
        p.addAction(self.act_reveal_project)

        h = mb.addMenu("&Help")
        h.addAction(self.act_readme)
        h.addAction(self.act_about)
        self._rebuild_recent()

    # ================================================================= layout state
    def reset_layout(self):
        self.act_sidebar.setChecked(True); self.folders.show()
        self.act_preview.setChecked(True); self.preview.show()
        self.act_log.setChecked(False); self.log_dock.hide()
        for a in self.column_actions.values():
            a.setChecked(True)
        for i, w in enumerate(COLUMN_WIDTHS):
            self.table.setColumnWidth(i, w)
        total = max(self.split.width(), 1200)
        self.split.setSizes([int(total * 0.16), int(total * 0.52), int(total * 0.32)])

    def _restore_layout(self):
        self.reset_layout()
        if self.qs.value("state_version", 0, int) != STATE_VERSION:
            return
        geo = self.qs.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        for key, obj in (("window_state", self), ("split_state", self.split), ("header_state", self.header)):
            st = self.qs.value(key)
            if st is not None:
                obj.restoreState(st)
        self.act_sidebar.setChecked(self.qs.value("show_sidebar", True, bool))
        self.act_preview.setChecked(self.qs.value("show_preview", True, bool))
        for c, a in self.column_actions.items():
            a.setChecked(not self.table.isColumnHidden(c))
        self.log_dock.hide()  # opens itself when something needs reading

    def _save_layout(self):
        self.qs.setValue("state_version", STATE_VERSION)
        self.qs.setValue("geometry", self.saveGeometry())
        self.qs.setValue("window_state", self.saveState())
        self.qs.setValue("split_state", self.split.saveState())
        self.qs.setValue("header_state", self.header.saveState())
        self.qs.setValue("show_sidebar", self.act_sidebar.isChecked())
        self.qs.setValue("show_preview", self.act_preview.isChecked())

    # ================================================================= settings -> core
    def current_settings(self) -> Settings:
        return Settings(
            project_dir=self.project_dir,
            engine_override=self.engine_override,
            blender_path=self.qs.value("blender_path", "", str),
            include_engine_content=self.qs.value("include_engine", False, bool),
            out_dir=self.out_dir,
            layout=self.layout,
            policy=self.policy,
            keep_fbx=self.qs.value("keep_fbx", False, bool),
            fbx_dir=self.qs.value("fbx_dir", "", str),
        )

    def _persist(self) -> None:
        self.qs.setValue("project_dir", self.project_dir)
        self.qs.setValue("out_dir", self.out_dir)
        self.qs.setValue("layout", self.layout.value)
        self.qs.setValue("policy", self.policy.value)
        self.qs.setValue("engine_override", self.engine_override)

    def set_output(self, out_dir: str, layout: Layout, policy: CollisionPolicy) -> None:
        self.out_dir, self.layout, self.policy = out_dir, layout, policy
        self._persist()
        self._update_status()
        self._apply_show()
        self._refresh_preview()

    # ================================================================= project
    def set_project(self, folder: str) -> None:
        """Make *folder* the current project (validates it, updates title, status, banner and menus)."""
        folder = (folder or "").strip()
        changed = folder != self.project_dir
        self.project_dir = folder
        self.project, self.project_ok = None, False
        self.engine_text, self.engine_tip, self.project_error = "", "", ""
        banner = ""
        if folder:
            try:
                proj = load_project(folder)
                eng = resolve_engine(proj.engine_association, self.engine_override or None)
                self.project = proj
                self.engine_text = f"UE {proj.engine_association or '?'}"
                self.engine_tip = f"{eng.root} ({eng.source})"
                state = proj.python_plugin_state
                self.project_ok = state != "disabled"
                if state == "disabled":
                    banner = (f"⚠ {proj.name} disables the Python Editor Script Plugin, which the tool needs to scan "
                              "and export.")
                self._add_recent(folder)
            except ToolError as e:
                self.project_error = str(e)
        self.banner_text.setText(banner)
        self.banner.setVisible(bool(banner))
        self.setWindowTitle(f"{self.project.name} — UE Mesh to GLB" if self.project else "UE Mesh to GLB")
        self.act_enable_python.setEnabled(bool(self.project) and self.project.python_plugin_state == "disabled")
        self.act_reveal_project.setEnabled(self.project is not None)
        self.act_engine_reset.setEnabled(bool(self.engine_override))
        if changed:
            self.scan_warnings = []
            self.model.set_meshes([])
            self.folders.set_meshes([])
            self.preview.set_glb(None)
        self._persist()
        self._update_status()
        self._update_counts()

    def _add_recent(self, folder: str) -> None:
        recent = [r for r in _list(self.qs.value("recent_projects")) if r != folder]
        recent.insert(0, folder)
        self.qs.setValue("recent_projects", recent[:MAX_RECENT])
        self._rebuild_recent()

    def recent_projects(self) -> list[str]:
        return _list(self.qs.value("recent_projects"))

    def _rebuild_recent(self) -> None:
        if not hasattr(self, "recent_menu"):
            return
        self.recent_menu.clear()
        self.recent_list.clear()
        recent = self.recent_projects()
        for folder in recent:
            name = Path(folder).name or folder
            a = self.recent_menu.addAction(f"{name}  —  {folder}")
            a.triggered.connect(lambda _=False, f=folder: self.set_project(f))
            it = QListWidgetItem(f"{name}    {folder}")
            it.setData(Qt.UserRole, folder)
            it.setToolTip(folder)
            self.recent_list.addItem(it)
        rows = max(1, len(recent))
        self.recent_list.setFixedHeight(rows * (self.recent_list.sizeHintForRow(0) if recent else 20) + 6)
        if recent:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear Menu", self._clear_recent)
        self.recent_menu.setEnabled(bool(recent))

    def _clear_recent(self):
        self.qs.setValue("recent_projects", [])
        self._rebuild_recent()
        self._update_counts()

    def _pick_project(self):
        p = QFileDialog.getExistingDirectory(self, "Open the folder that contains the .uproject", self.project_dir)
        if p:
            self.set_project(p)

    def _pick_engine(self):
        p = QFileDialog.getExistingDirectory(self, "Choose the Unreal Engine folder (it contains 'Engine')",
                                             self.engine_override)
        if p:
            self.engine_override = p
            self.set_project(self.project_dir)

    def _reset_engine(self):
        self.engine_override = ""
        self.set_project(self.project_dir)

    def _reveal_project(self):
        if self.project is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.root)))

    def _enable_python(self):
        proj = self.project
        if proj is None or proj.python_plugin_state != "disabled":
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
        self.set_project(self.project_dir)

    def open_settings(self):
        SettingsDialog(self.qs, self).exec()

    def _about(self):
        QMessageBox.about(self, "About UE Mesh to GLB",
                          "UE Mesh to GLB\n\nExports Unreal Engine Static Meshes to .glb files "
                          "(Unreal → FBX → Blender → GLB) and checks each result against Unreal's numbers.")

    # ================================================================= filtering / ticking
    def _focus_search(self):
        self.search.setFocus(Qt.ShortcutFocusReason)
        self.search.selectAll()

    def _filters_changed(self):
        self.proxy.set_text(self.search.text())
        self._update_counts()

    def _folder_chosen(self, folder: str):
        self.proxy.set_folder(folder)
        self._update_counts()

    def select_folder(self, folder: str) -> bool:
        return self.folders.select_folder(folder)

    def set_show(self, key: str) -> None:
        i = self.show_box.findData(key)
        if i >= 0:
            self.show_box.setCurrentIndex(i)

    def _apply_show(self):
        key = self.show_box.currentData()
        if hasattr(self, "show_actions") and key in self.show_actions:
            self.show_actions[key].setChecked(True)
        if key == SHOW_PROBLEMS:
            self.proxy.set_predicate(lambda m: self.model.result_key(m.asset_path) in PROBLEM_KEYS)
        elif key == SHOW_NOT_EXPORTED:
            self.proxy.set_predicate(lambda m: self.glb_for(m) is None)
        else:
            self.proxy.set_predicate(None)
        self._update_counts()

    def _toggle_shown(self):
        """Header checkbox: tick every shown row, or untick them all if they are all ticked already."""
        self.set_shown_checked(self.proxy.shown_check_state() != Qt.Checked)

    def set_shown_checked(self, state: bool):
        self.model.set_checked(self.proxy.shown_paths(), state)
        self._update_counts()

    def _untick_all(self):
        self.model.set_checked(list(self.model.checked), False)
        self._update_counts()

    def _selected_paths(self) -> list[str]:
        rows = {self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()}
        return [self.model.meshes[r].asset_path for r in sorted(rows)]

    def _tick_selected(self):
        paths = self._selected_paths()
        if paths:
            self.model.set_checked(paths, not all(p in self.model.checked for p in paths))

    def _copy_paths(self):
        paths = self._selected_paths()
        if paths:
            QApplication.clipboard().setText("\n".join(paths))

    # ================================================================= status
    def _update_status(self):
        if self.project:
            self.status_project.setText(f"{self.project.name} · {self.engine_text}")
            self.status_project.setToolTip(self.engine_tip)
        else:
            self.status_project.setText("")
        if self.out_dir:
            self.out_link.setText(f"Output: {self._short(self.out_dir)}")
            self.out_link.setToolTip(f"{self.out_dir}\nClick to reveal it.")
        else:
            self.out_link.setText("Output: not chosen")
            self.out_link.setToolTip("Chosen when you export.")
        self._update_actions()

    @staticmethod
    def _short(path: str, keep: int = 2) -> str:
        parts = Path(path).parts
        return path if len(parts) <= keep + 1 else "…/" + "/".join(parts[-keep:])

    def _update_counts(self):
        total, shown, ticked = len(self.model.meshes), self.proxy.rowCount(), len(self.model.checked)
        if total:
            text = f"{total} meshes · {shown} shown · {ticked} to export"
            if self.scan_warnings:
                n = len(self.scan_warnings)
                text += f" · ⚠ {n} scan warning{'s' if n != 1 else ''} (see View › Log)"
        else:
            text = ""
        self.status_counts.setText(text)
        self.status_counts.setToolTip("\n".join(self.scan_warnings))
        self.header.set_state(self.proxy.shown_check_state())
        self._update_welcome()
        self._update_actions()

    def _update_welcome(self):
        has_meshes = bool(self.model.meshes)
        self.pages.setCurrentWidget(self.split if has_meshes else self.welcome)
        if has_meshes:
            return
        recent = self.recent_projects()
        show_recent = bool(recent) and not self.is_busy()
        self.recent_label.setVisible(show_recent)
        self.recent_list.setVisible(show_recent)
        self.welcome_btn.setVisible(not self.is_busy())
        if self.is_busy():
            self.welcome_title.setText(f"Scanning {self.project.name}..." if self.project else "Working...")
            self.welcome_text.setText("Unreal is starting in the background. The first scan of a project can take "
                                      "a few minutes while shaders and caches load.")
        elif self.project_ok:
            self.welcome_title.setText(self.project.name)
            self.welcome_text.setText(f"{self.engine_text} · {self.project.root}\n"
                                      "Scan the project to list its Static Meshes.")
            self.welcome_btn.setText("Scan Project")
        elif self.project is not None:
            self.welcome_title.setText(self.project.name)
            self.welcome_text.setText("Enable the Python Editor Script Plugin (banner above) to scan this project.")
            self.welcome_btn.setText("Open Another Project...")
        else:
            self.welcome_title.setText("UE Mesh to GLB")
            self.welcome_text.setText(self.project_error or
                                      "Open an Unreal project to list its Static Meshes and export them to .glb.")
            self.welcome_btn.setText("Open Project...")

    def is_busy(self) -> bool:
        return self._running

    def _update_actions(self):
        """Enable each command only when it can run, and say why not in its tooltip."""
        if not hasattr(self, "export_btn"):
            return  # still building the window
        busy = self.is_busy()
        self.act_scan.setEnabled(self.project_ok and not busy)
        self.act_scan.setToolTip("Scan the project for Static Meshes" if self.project_ok else
                                 "Enable the Python Editor Script Plugin first." if self.project is not None else
                                 "Open an Unreal project first.")
        self.act_open.setEnabled(not busy)
        n = len(self.model.checked)
        self.act_export.setEnabled(bool(n) and not busy)
        self.act_stop.setEnabled(busy)
        self.act_settings.setEnabled(not busy)
        if busy:
            self.export_btn.setText("Stop")
            self.export_btn.setDefault(False)
            self.export_btn.setEnabled(True)
            self.export_btn.setToolTip("Stop the running job (Esc)")
        else:
            self.export_btn.setText(f"Export {n} Mesh{'es' if n != 1 else ''}..." if n else "Export...")
            self.export_btn.setDefault(True)
            self.export_btn.setEnabled(bool(n))
            self.export_btn.setToolTip("" if n else "Tick the meshes to export first.")
        self.act_reveal_out.setEnabled(bool(self.out_dir))

    # ================================================================= preview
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
        if not self.out_dir:
            return None
        first = self.layout
        for layout in (first, Layout.KEEP if first == Layout.FLAT else Layout.FLAT):
            p = Path(self.out_dir) / relative_target(mesh, layout)
            if p.is_file():
                return str(p)
        return None

    def _refresh_preview(self):
        if hasattr(self, "table"):
            self._preview_current(self.table.currentIndex())

    def _open_out(self):
        if self.out_dir and Path(self.out_dir).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.out_dir))
        else:
            QMessageBox.information(self, "Output folder", "The output folder does not exist yet. "
                                                           "It is created by the first export.")

    # ================================================================= jobs
    def _busy(self, busy: bool):
        self._running = busy
        if not busy:
            self.progress.hide()
        self._update_counts()

    def _start(self, worker: Worker, label: str):
        self.worker = worker
        worker.log.connect(self.log.appendPlainText)
        self.progress.setRange(0, 0)  # busy indicator until the first real count arrives
        self.progress.setFormat(label)
        self.progress.show()
        worker.progress.connect(lambda d, t: (self.progress.setRange(0, max(t, 1)), self.progress.setValue(d),
                                              self.progress.setFormat(f"{label} %v of %m")))
        worker.failed.connect(self._failed)
        worker.cancelled.connect(lambda: self.log.appendPlainText("Cancelled."))
        worker.finished.connect(lambda: self._busy(False))
        self._busy(True)
        worker.start()

    def _failed(self, msg: str):
        self.log.appendPlainText("ERROR: " + msg)
        self.log_dock.show()
        title = "Export failed" if getattr(self.worker, "kind", "") == "export" else "Scan failed"
        QMessageBox.critical(self, title, msg + "\n\nThe log (View › Log) has the details.")

    def _cancel(self):
        if self.worker and self.is_busy():
            self.log.appendPlainText("Cancelling...")
            self.progress.setFormat("Stopping...")
            self.worker.cancel()

    def scan(self):
        if not self.project_ok or self.is_busy():
            return
        self._persist()
        s = self.current_settings()
        self.log.appendPlainText("--- Scan ---")
        w = Worker(lambda cb, ev: scan_project(s, cb, ev), self)
        w.kind = "scan"
        w.result.connect(self._scan_done)
        self._start(w, "Scanning")

    def _scan_done(self, result):
        meshes, warnings = result
        self.scan_warnings = list(warnings)
        self.model.set_meshes(meshes)
        self.folders.set_meshes(meshes)
        self._apply_show()

    def export(self):
        meshes = self.model.selected_meshes()
        if not meshes or self.is_busy():
            return
        self.sheet = ExportSheet(self, meshes, self.out_dir, self.layout, self.policy)
        self.sheet.accepted.connect(lambda: self.run_export(self.sheet))
        self.sheet.open()  # a sheet on macOS; the window stays visible behind it

    def run_export(self, sheet: ExportSheet):
        self.set_output(sheet.out_dir(), sheet.layout(), sheet.policy())
        meshes = sheet.meshes
        s = self.current_settings()
        self.model.clear_results()
        self.log.appendPlainText(f"--- Export {len(meshes)} mesh(es) to {s.out_dir} ---")
        w = Worker(lambda cb, ev: export_meshes(s, meshes, cb, ev), self)
        w.kind = "export"
        w.status.connect(self.model.set_status)
        w.verified.connect(self.model.set_verified)
        w.result.connect(self._export_done)
        self._start(w, "Exporting")

    def _export_done(self, results):
        for r in results:
            if r.status == "converted" and r.glb_path:
                self.model.glb[r.mesh.asset_path] = r.glb_path
        self._preview_current(self.table.currentIndex())
        self._apply_show()
        text = format_summary(results)
        self.log.appendPlainText("\n" + text)
        s = summarize(results)
        box = QMessageBox(self)
        box.setWindowTitle("Export finished")
        box.setIcon(QMessageBox.Information if not (s["failed"] or s["mismatches"]) else QMessageBox.Warning)
        box.setText(f"{s['succeeded']} succeeded, {s['failed']} failed, {s['skipped']} skipped.")
        if s["failed"] or s["mismatches"] or s["warnings"]:
            box.setInformativeText("Choose View › Show › Problems only to list them.")
        box.setDetailedText(text)
        open_b = box.addButton("Reveal Output Folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is open_b:
            self._open_out()

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(15000)
        self._persist()
        self._save_layout()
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
