"""Thin PySide6 front end over ue_mesh_to_glb.core.

The window works on one project at a time: a folder with a uemesh2glb.json (the source Unreal project, settings,
last scan, ticks and export record) and the exported GLBs. Menus and a slim toolbar hold the commands, the status bar
holds state and progress, the log is a hidden panel, and the rest of the window is for finding, ticking and
previewing meshes (folder sidebar | mesh table | 3D preview).
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSplitter, QStackedWidget,
                               QTableView, QToolBar, QVBoxLayout, QWidget)

from ..core.engine import resolve_engine
from ..core.errors import ToolError
from ..core.models import MeshInfo, Settings
from ..core.pipeline import export_meshes, format_summary, scan_project, summarize
from ..core.project import Project, ProjectConflict, is_project
from ..core.uproject import editor_running_on_project, enable_python_plugin
from .export_sheet import ExportSheet
from .folder_tree import FolderTree
from .mesh_table import (C_CHECK, C_NAME, COLUMNS, CheckDelegate, CheckHeader, MeshFilter, MeshModel,
                         MeshTableView)
from .preview import GlbPreview
from .project_dialog import ProjectDialog
from .settings_dialog import SettingsDialog
from .worker import Worker

README = Path(__file__).resolve().parents[3] / "README.md"
MAX_RECENT = 8
STATE_VERSION = 2  # bump when the window's docks / columns change, so stale saved layouts are ignored
COLUMN_WIDTHS = [34, 190, 110, 80, 80, 50, 150, 300]
SHOW_ALL, SHOW_PROBLEMS, SHOW_NOT_EXPORTED = "all", "problems", "not_exported"
PROBLEM_KEYS = {"Warning", "Mismatch", "failed"}
WARN, INFO = "warn", "info"


def _list(v) -> list[str]:
    """QSettings returns a str for a one-item list and None for none."""
    if not v:
        return []
    return [v] if isinstance(v, str) else [str(x) for x in v]


def ago(when: datetime | None) -> str:
    if when is None:
        return "never"
    s = (datetime.now(when.tzinfo) - when).total_seconds()
    for limit, div, unit in ((90, 1, "second"), (5400, 60, "minute"), (129600, 3600, "hour"), (1e12, 86400, "day")):
        if s < limit:
            n = max(0, int(s // div))
            return "just now" if unit == "second" else f"{n} {unit}{'s' if n != 1 else ''} ago"
    return when.isoformat(timespec="minutes")


class MainWindow(QMainWindow):
    def __init__(self, qs: QSettings | None = None, open_last: bool = True):
        super().__init__()
        self.setWindowTitle("UE Mesh to GLB")
        self.resize(1400, 860)
        self.qs = qs if qs is not None else QSettings("ue-mesh-to-glb", "ue-mesh-to-glb")
        self.worker: Worker | None = None
        self._running = False
        self.proj: Project | None = None
        self.source = None  # the project's UProject, when it can be read
        self.source_error = ""
        self.engine_text = self.engine_tip = ""
        self.scan_warnings: list[str] = []
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)  # batch rapid ticking into one write
        self._save_timer.timeout.connect(self._save_ticks)

        self._build_actions()
        self._build_toolbar()
        self._build_central()
        self._build_status_bar()
        self._build_log_dock()
        self._build_menus()
        self._restore_layout()

        last = self.qs.value("last_project", "", str)
        if open_last and last and is_project(last):
            self.open_project(last, quiet=True)
        self._refresh()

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
        self.act_new = A("New Project...", self.new_project, QKeySequence.New,
                         tip="Create a project for an Unreal project")
        self.act_open = A("Open Project...", self._pick_project, QKeySequence.Open, tip="Open a project folder")
        self.act_close_project = A("Close Project", self.close_project)
        self.act_scan = A("Scan Source", self.scan, "Ctrl+R", tip="List the Unreal project's Static Meshes")
        self.act_export = A("Export Ticked...", self.export, "Ctrl+E", tip="Export the ticked meshes to GLB")
        self.act_stop = A("Stop", self._cancel, [QKeySequence("Ctrl+."), QKeySequence(Qt.Key_Escape)],
                          tip="Stop the running scan or export")
        self.act_reveal_project = A("Reveal Project Folder", lambda: self._reveal(self.proj and self.proj.folder))
        self.act_reveal_out = A("Reveal Export Folder", self._open_out, "Ctrl+Shift+R")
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
        self.act_reset = A("Reset Layout", self.reset_layout)
        self.act_project_settings = A("Project Settings...", self.edit_project, "Ctrl+;",
                                      tip="The Unreal project, export folder and export choices")
        self.act_reveal_source = A("Reveal Unreal Project", lambda: self._reveal(self.source and self.source.root))
        self.act_engine = A("Engine for This Machine...", self._pick_engine,
                            tip="Use a different Unreal Engine install on this computer")
        self.act_engine_reset = A("Use the Default Engine", self._reset_engine)
        self.act_enable_python = A("Enable Python Plugin...", self._enable_python)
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
        lead = QWidget(); lead.setFixedWidth(6)
        tb.addWidget(lead)
        self.scan_btn = QPushButton("Scan")  # a real button, so it reads as clickable
        self.scan_btn.setMinimumWidth(90)
        self.scan_btn.clicked.connect(self.act_scan.trigger)
        tb.addWidget(self.scan_btn)
        gap = QWidget(); gap.setFixedWidth(8)
        tb.addWidget(gap)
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
        trail = QWidget(); trail.setFixedWidth(6)
        tb.addWidget(trail)
        self.toolbar = tb

    def _build_central(self):
        # banner: only when something needs the user's attention
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        bl = QHBoxLayout(self.banner); bl.setContentsMargins(10, 6, 10, 6)
        self.banner_text = QLabel("")
        self.banner_text.setWordWrap(True)
        self.banner_btn = QPushButton("")
        self.banner_btn.clicked.connect(lambda: self._banner_action and self._banner_action())
        self._banner_action = None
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
        self.model.dataChanged.connect(self._model_changed)
        self.model.modelReset.connect(self._update_counts)

        self.folders = FolderTree()
        self.folders.folder_chosen.connect(self._folder_chosen)
        self.preview = GlbPreview(self)
        self.preview.open_btn.hide()  # File > Open GLB in Preview...
        self.preview.setMinimumWidth(300)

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
        self.welcome_btn.setMinimumWidth(200)
        self.welcome_btn.clicked.connect(lambda: self._welcome_actions[0] and self._welcome_actions[0]())
        self.welcome_btn2 = QPushButton("")
        self.welcome_btn2.setMinimumWidth(200)
        self.welcome_btn2.clicked.connect(lambda: self._welcome_actions[1] and self._welcome_actions[1]())
        self._welcome_actions = (None, None)
        self.recent_label = QLabel("Recent projects")
        self.recent_label.setAlignment(Qt.AlignCenter)
        self.recent_label.setStyleSheet("color: gray; margin-top: 16px;")
        self.recent_list = QListWidget()
        self.recent_list.setMaximumWidth(620)
        self.recent_list.setFrameShape(QFrame.NoFrame)
        self.recent_list.setStyleSheet("QListWidget { background: transparent; } "
                                       "QListWidget::item { padding: 5px 8px; border-radius: 5px; }")
        self.recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_list.setTextElideMode(Qt.ElideMiddle)
        self.recent_list.setUniformItemSizes(True)
        self.recent_list.setCursor(Qt.PointingHandCursor)
        self.recent_list.itemClicked.connect(lambda it: self.open_project(it.data(Qt.UserRole)))
        for w in (self.welcome_title, self.welcome_text):
            wl.addWidget(w)
        bh = QHBoxLayout(); bh.addStretch(1); bh.addWidget(self.welcome_btn); bh.addWidget(self.welcome_btn2)
        bh.addStretch(1)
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
        self.status_counts.setContentsMargins(18, 0, 0, 0)
        sb.addWidget(self.status_project)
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
        f.addAction(self.act_new)
        f.addAction(self.act_open)
        self.recent_menu = f.addMenu("Open Recent")
        f.addAction(self.act_close_project)
        f.addSeparator()
        for a in (self.act_scan, self.act_export, self.act_stop):
            f.addAction(a)
        f.addSeparator()
        for a in (self.act_reveal_project, self.act_reveal_out, self.act_open_glb):
            f.addAction(a)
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
        vm.addSeparator()
        vm.addAction(self.act_reset)

        p = mb.addMenu("&Project")
        p.addAction(self.act_project_settings)
        p.addSeparator()
        for a in (self.act_reveal_source, self.act_engine, self.act_engine_reset, self.act_enable_python):
            p.addAction(a)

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

    # ================================================================= projects
    def new_project(self):
        legacy = "" if self.recent_projects() else self.qs.value("project_dir", "", str)  # from before projects
        dlg = ProjectDialog(self, "new", source_hint=legacy)
        dlg.accepted.connect(lambda: self.open_project(str(dlg.project.folder)))
        self._dialog = dlg
        dlg.open()

    def edit_project(self):
        if self.proj is None:
            return
        old_source = self.proj.source_path()
        dlg = ProjectDialog(self, "edit", project=self.proj)

        def done():
            if self.save_project():
                if self.proj.source_path() != old_source:
                    self.log.appendPlainText(f"Project source changed to {self.proj.source_path()}; scan it again.")
                self.open_project(str(self.proj.folder))
        dlg.accepted.connect(done)
        self._dialog = dlg
        dlg.open()

    def _pick_project(self):
        start = str(self.proj.folder.parent) if self.proj else ""
        p = QFileDialog.getExistingDirectory(self, "Open a project folder (it contains uemesh2glb.json)", start)
        if p:
            self.open_project(p)

    def open_project(self, folder: str, quiet: bool = False) -> bool:
        if self.is_busy():
            return False
        try:
            p = Project.open(folder)
        except ToolError as e:
            if not quiet:
                QMessageBox.warning(self, "Cannot open the project", str(e))
            return False
        self._flush_ticks()
        self.proj = p
        self.qs.setValue("last_project", str(p.folder))
        self._add_recent(str(p.folder))
        self._load_source()
        meshes = p.scan_meshes
        self.scan_warnings = p.scan_warnings
        self.model.set_meshes(meshes)
        known = {m.asset_path for m in meshes}
        self.model.set_checked([t for t in p.ticked if t in known], True)
        self._save_timer.stop()  # loading ticks is not a change to save
        self.model.set_results({m.asset_path: r for m in meshes if (r := p.result_for(m.asset_path))})
        self.folders.set_meshes(meshes)
        self.preview.set_glb(None)
        self._apply_show()
        self._refresh()
        return True

    def close_project(self):
        if self.is_busy():
            return
        self._flush_ticks()
        self.proj, self.source, self.source_error = None, None, ""
        self.qs.setValue("last_project", "")
        self.scan_warnings = []
        self.model.set_meshes([])
        self.folders.set_meshes([])
        self.preview.set_glb(None)
        self._refresh()

    def save_project(self) -> bool:
        """Save the project file; on a conflict with changes made elsewhere, ask what to keep."""
        if self.proj is None:
            return False
        try:
            self.proj.save()
            return True
        except ProjectConflict as e:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Project changed elsewhere")
            box.setText(str(e))
            keep_mine = box.addButton("Save My Changes", QMessageBox.AcceptRole)
            box.addButton("Reload", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is keep_mine:
                self.proj.save(force=True)
                return True
            self.open_project(str(self.proj.folder))
            return False
        except ToolError as e:
            QMessageBox.critical(self, "Could not save the project", str(e))
            return False

    def _model_changed(self, _tl=None, _br=None, roles=()):
        if Qt.CheckStateRole in (roles or ()) and self.proj is not None:
            self._save_timer.start()
        self._update_counts()

    def _save_ticks(self):
        if self.proj is not None:
            self.proj.set_ticked(self.model.checked)
            self.save_project()

    def _flush_ticks(self):
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._save_ticks()

    def _load_source(self):
        """Read the project's Unreal project and find its engine on this machine."""
        self.source, self.source_error, self.engine_text, self.engine_tip = None, "", "", ""
        if self.proj is None:
            return
        try:
            up = self.proj.load_source()
            eng = resolve_engine(up.engine_association, self._engine_override(up) or None)
            self.source = up
            self.engine_text = f"UE {up.engine_association or '?'}"
            self.engine_tip = f"{up.uproject}\nEngine: {eng.root} ({eng.source})"
        except ToolError as e:
            self.source_error = str(e)

    def _engine_override(self, up=None) -> str:
        up = up or self.source
        return self.qs.value(f"engines/{up.engine_association}", "", str) if up is not None else ""

    def can_scan(self) -> bool:
        return self.source is not None and self.source.python_plugin_state != "disabled"

    # ---- recent projects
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
            a.triggered.connect(lambda _=False, f=folder: self.open_project(f))
            it = QListWidgetItem(f"{name}   —   {folder.replace(str(Path.home()), '~', 1)}")
            it.setData(Qt.UserRole, folder)
            it.setToolTip(folder)
            self.recent_list.addItem(it)
        row = self.recent_list.sizeHintForRow(0) if recent else 0
        self.recent_list.setFixedHeight(max(row, self.recent_list.fontMetrics().height() + 12) * max(1, len(recent))
                                        + 4)
        if recent:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear Menu", self._clear_recent)
        self.recent_menu.setEnabled(bool(recent))

    def _clear_recent(self):
        self.qs.setValue("recent_projects", [])
        self._rebuild_recent()
        self._refresh()

    # ---- engine / plugin
    def _pick_engine(self):
        if self.source is None:
            return
        p = QFileDialog.getExistingDirectory(
            self, f"Choose the Unreal Engine {self.source.engine_association} folder on this computer "
                  "(it contains 'Engine')", self._engine_override())
        if p:
            self.qs.setValue(f"engines/{self.source.engine_association}", p)
            self._load_source()
            self._refresh()

    def _reset_engine(self):
        if self.source is not None:
            self.qs.remove(f"engines/{self.source.engine_association}")
            self._load_source()
            self._refresh()

    def _reveal(self, path):
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _enable_python(self):
        up = self.source
        if up is None or up.python_plugin_state != "disabled":
            return
        if editor_running_on_project(up.uproject):
            QMessageBox.warning(self, "Close Unreal first",
                                f"The Unreal Editor appears to be open on {up.name}. Close it, then try again, "
                                "so it does not overwrite the change.")
            return
        answer = QMessageBox.question(
            self, "Enable the Python plugin?",
            f"Turn on the Python Editor Script Plugin in {up.uproject.name}?\n\n"
            "This is the same change as enabling it in Unreal's Plugins window. The plugin will then also load when "
            "you open the project in Unreal. The current file is kept as a backup next to it.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
        if answer != QMessageBox.Yes:
            return
        try:
            backup = enable_python_plugin(up)
        except ToolError as e:
            QMessageBox.critical(self, "Could not enable the plugin", str(e))
            return
        self.log.appendPlainText(f"Enabled the Python Editor Script Plugin in {up.uproject} "
                                 f"(original saved as {backup.name}).")
        self._load_source()
        self._refresh()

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

    def _untick_all(self):
        self.model.set_checked(list(self.model.checked), False)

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

    # ================================================================= status / banner / welcome
    def _refresh(self):
        self._update_title_status()
        self._update_banner()
        self._update_counts()

    def _update_title_status(self):
        p = self.proj
        self.setWindowTitle(f"{p.name} — UE Mesh to GLB" if p else "UE Mesh to GLB")
        if p is None:
            self.status_project.setText("")
            self.out_link.setText("")
            self.out_link.hide()
            return
        src = f"{self.source.name} ({self.engine_text})" if self.source else "Unreal project not found"
        scanned = f" · scanned {ago(p.scanned_at)}" if p.scanned_at else " · not scanned yet"
        self.status_project.setText(f"{p.name} · {src}{scanned}")
        self.status_project.setToolTip(f"Project: {p.folder}\n" + (self.engine_tip or self.source_error))
        try:
            rel = p.export_dir.relative_to(p.folder).as_posix()
            self.out_link.setText(f"Exports: {rel if rel != '.' else p.name}/")
            self.out_link.setToolTip(f"{p.export_dir}\nClick to reveal it.")
        except (ValueError, ToolError):
            self.out_link.setText("")
        self.out_link.show()

    def _set_banner(self, text: str = "", button: str = "", action=None, level: str = WARN):
        self.banner_text.setText(text)
        self.banner_btn.setText(button)
        self.banner_btn.setVisible(bool(button))
        self._banner_action = action
        colour = "rgba(208, 138, 0, 0.16)" if level == WARN else "rgba(80, 140, 230, 0.14)"
        self.banner.setStyleSheet(f"#banner {{ background: {colour}; border-radius: 6px; }}")
        self.banner.setVisible(bool(text))

    def _update_banner(self):
        p = self.proj
        if p is None:
            self._set_banner()
        elif self.source is None:
            self._set_banner(f"⚠ {self.source_error}", "Project Settings...", self.edit_project)
        elif self.source.python_plugin_state == "disabled":
            self._set_banner(f"⚠ {self.source.name} disables the Python Editor Script Plugin, which the tool needs "
                             "to scan and export.", "Enable...", self._enable_python)
        elif p.scanned_at is not None and p.content_changed_since_scan():
            self._set_banner(f"ⓘ {self.source.name}'s content has changed since the last scan "
                             f"({ago(p.scanned_at)}).", "Rescan", self.scan, INFO)
        else:
            self._set_banner()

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

    def _set_welcome(self, title, text, b1=("", None), b2=("", None), recent=False):
        self.welcome_title.setText(title)
        self.welcome_text.setText(text)
        for btn, (label, _) in ((self.welcome_btn, b1), (self.welcome_btn2, b2)):
            btn.setText(label)
            btn.setVisible(bool(label))
        self._welcome_actions = (b1[1], b2[1])
        show_recent = recent and bool(self.recent_projects())
        self.recent_label.setVisible(show_recent)
        self.recent_list.setVisible(show_recent)

    def _update_welcome(self):
        has_meshes = bool(self.model.meshes)
        self.search.setEnabled(has_meshes)  # nothing to search or filter yet
        self.show_box.setEnabled(has_meshes)
        self.pages.setCurrentWidget(self.split if has_meshes else self.welcome)
        if has_meshes:
            return
        p = self.proj
        if self.is_busy():
            self._set_welcome(f"Scanning {self.source.name if self.source else ''}...",
                              "Unreal is starting in the background. The first scan of a project can take a few "
                              "minutes while shaders and caches load.")
        elif p is None:
            self._set_welcome("UE Mesh to GLB",
                              "A project remembers which Unreal project to export from, your settings, and the "
                              "exported .glb files.\nCreate one, or open an existing project folder.",
                              ("New Project...", self.new_project), ("Open Project...", self._pick_project),
                              recent=True)
        elif self.source is None:
            self._set_welcome(p.name, self.source_error, ("Project Settings...", self.edit_project))
        elif not self.can_scan():
            self._set_welcome(p.name, "Enable the Python Editor Script Plugin (banner above) to scan "
                                      f"{self.source.name}.")
        elif p.scanned_at is not None:
            self._set_welcome(p.name, f"The last scan of {self.source.name} found no Static Meshes.",
                              ("Scan Again", self.scan))
        else:
            self._set_welcome(p.name, f"Scan {self.source.name} ({self.engine_text}) to list its Static Meshes.\n"
                                      f"Exports go to the project's {self.out_link.text()[9:] or 'export folder'}.",
                              ("Scan Source", self.scan))

    def is_busy(self) -> bool:
        return self._running

    def _update_actions(self):
        """Enable each command only when it can run, and say why not in its tooltip."""
        if not hasattr(self, "export_btn"):
            return  # still building the window
        busy, has = self.is_busy(), self.proj is not None
        self.act_new.setEnabled(not busy)
        self.act_open.setEnabled(not busy)
        self.act_close_project.setEnabled(has and not busy)
        self.act_project_settings.setEnabled(has and not busy)
        self.act_reveal_project.setEnabled(has)
        self.act_reveal_out.setEnabled(has)
        self.act_reveal_source.setEnabled(self.source is not None)
        self.act_engine.setEnabled(self.source is not None and not busy)
        self.act_engine_reset.setEnabled(bool(self._engine_override()))
        self.act_enable_python.setEnabled(self.source is not None and self.source.python_plugin_state == "disabled")
        self.act_scan.setEnabled(self.can_scan() and not busy)
        self.act_scan.setToolTip("List the Unreal project's Static Meshes" if self.can_scan() else
                                 "Open a project first." if not has else
                                 "Choose the Unreal project in Project Settings." if self.source is None else
                                 "Enable the Python Editor Script Plugin first.")
        self.scan_btn.setEnabled(self.act_scan.isEnabled())
        self.scan_btn.setToolTip(f"{self.act_scan.toolTip()} "
                                 f"({self.act_scan.shortcut().toString(QKeySequence.NativeText)})" if self.act_scan.isEnabled() else
                                 self.act_scan.toolTip())
        n = len(self.model.checked)
        self.act_export.setEnabled(bool(n) and self.can_scan() and not busy)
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
            self.export_btn.setEnabled(self.act_export.isEnabled())
            self.export_btn.setToolTip("" if n else "Tick the meshes to export first.")

    # ================================================================= preview
    def _preview_current(self, current, _previous=None):
        if not current.isValid():
            return
        mesh = self.model.meshes[self.proxy.mapToSource(current).row()]
        self.preview.set_glb(self.glb_for(mesh) or "", mesh.name)

    def glb_for(self, mesh: MeshInfo) -> str | None:
        return self.proj.glb_for(mesh.asset_path) if self.proj is not None else None

    def _open_out(self):
        if self.proj is None:
            return
        d = self.proj.export_dir
        if d.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))
        else:
            QMessageBox.information(self, "Export folder", "The export folder does not exist yet. It is created by "
                                                           "the first export.")

    # ================================================================= jobs
    def current_settings(self) -> Settings:
        return self.proj.pipeline_settings(blender_path=self.qs.value("blender_path", "", str),
                                           engine_override=self._engine_override())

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
        if not self.can_scan() or self.is_busy():
            return
        s = self.current_settings()
        self.log.appendPlainText(f"--- Scan {self.source.name} ---")
        w = Worker(lambda cb, ev: scan_project(s, cb, ev), self)
        w.kind = "scan"
        w.result.connect(self._scan_done)
        self._start(w, "Scanning")

    def _scan_done(self, result):
        meshes, warnings = result
        p = self.proj
        p.record_scan(meshes, warnings)
        adopted = p.adopt_existing(meshes)
        if adopted:
            self.log.appendPlainText(f"Found {adopted} GLB(s) from earlier exports in {p.export_dir}.")
        self.save_project()
        self._running = False  # the worker is done with its result; reopening must not see it as busy
        self.open_project(str(p.folder))  # reload everything from the saved project

    def export(self):
        meshes = self.model.selected_meshes()
        if not meshes or self.is_busy() or self.proj is None:
            return
        s = self.proj.settings
        self.sheet = ExportSheet(self, meshes, self.proj.export_dir, s.layout, s.if_exists)
        self.sheet.accepted.connect(lambda: self.run_export(self.sheet))
        self.sheet.open()  # a sheet on macOS; the window stays visible behind it

    def run_export(self, sheet: ExportSheet):
        s = self.proj.settings
        s.layout, s.if_exists = sheet.layout(), sheet.policy()
        self.proj.set_settings(s)
        self._save_timer.stop()
        self.proj.set_ticked(self.model.checked)
        if not self.save_project():
            return
        meshes = sheet.meshes
        settings = self.current_settings()
        self.model.clear_results_for(m.asset_path for m in meshes)
        self.log.appendPlainText(f"--- Export {len(meshes)} mesh(es) to {settings.out_dir} ---")
        w = Worker(lambda cb, ev: export_meshes(settings, meshes, cb, ev), self)
        w.kind = "export"
        w.status.connect(self.model.set_status)
        w.verified.connect(self.model.set_verified)
        w.result.connect(self._export_done)
        self._start(w, "Exporting")

    def _export_done(self, results):
        self.proj.record_export(results)
        self.save_project()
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
        open_b = box.addButton("Reveal Export Folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is open_b:
            self._open_out()

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(15000)
        self._flush_ticks()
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
