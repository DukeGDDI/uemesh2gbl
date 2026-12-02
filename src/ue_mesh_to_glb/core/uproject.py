"""Find and parse a .uproject file."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ProjectError


PYTHON_PLUGIN = "PythonScriptPlugin"


@dataclass
class UProject:
    uproject: Path  # always absolute
    engine_association: str
    plugins: dict[str, bool] = field(default_factory=dict)  # name -> enabled

    @property
    def root(self) -> Path:
        return self.uproject.parent

    @property
    def name(self) -> str:
        return self.uproject.stem

    @property
    def python_plugin_enabled(self) -> bool:
        return self.plugins.get(PYTHON_PLUGIN, False)

    @property
    def python_plugin_state(self) -> str:
        """'enabled', 'absent' (not listed: the tool turns it on for its own Unreal run with -EnablePlugins),
        or 'disabled' (listed with Enabled false: Unreal ignores -EnablePlugins, the .uproject must change)."""
        if PYTHON_PLUGIN not in self.plugins:
            return "absent"
        return "enabled" if self.plugins[PYTHON_PLUGIN] else "disabled"


def find_uproject(folder: str | Path) -> Path:
    p = Path(folder).expanduser()
    if p.is_file() and p.suffix.lower() == ".uproject":
        return p.resolve()
    if not p.is_dir():
        raise ProjectError(f"Unreal project folder does not exist: {p}")
    found = sorted(p.glob("*.uproject"))
    if not found:
        raise ProjectError(f"No .uproject file found in {p}. Pick the folder that contains your .uproject file.")
    if len(found) > 1:
        names = ", ".join(f.name for f in found)
        raise ProjectError(f"More than one .uproject in {p} ({names}). Pick a single one.")
    return found[0].resolve()


def parse_uproject(path: str | Path) -> UProject:
    path = Path(path).resolve()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as e:
        raise ProjectError(f"Cannot read {path}: {e}") from e
    except json.JSONDecodeError as e:
        raise ProjectError(f"{path.name} is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ProjectError(f"{path.name} does not look like a .uproject file.")
    plugins: dict[str, bool] = {}
    for p in data.get("Plugins") or []:
        if isinstance(p, dict) and "Name" in p:
            plugins[str(p["Name"])] = bool(p.get("Enabled", False))
    return UProject(
        uproject=path,
        engine_association=str(data.get("EngineAssociation", "") or ""),
        plugins=plugins,
    )


def load_uproject(folder: str | Path) -> UProject:
    return parse_uproject(find_uproject(folder))


PYTHON_PLUGIN_HELP = (
    "This project explicitly disables the 'Python Editor Script Plugin', which the tool needs to talk to Unreal. "
    "Use 'Enable in project...' in the app (or `ue-mesh-to-glb enable-python`), or in Unreal go to Edit > Plugins, "
    "enable 'Python Editor Script Plugin' and restart."
)


def require_python_plugin(project: UProject) -> None:
    """Only an explicitly disabled plugin stops us: an absent one is enabled for our own run on the command line."""
    if project.python_plugin_state == "disabled":
        raise ProjectError(PYTHON_PLUGIN_HELP)


def enable_python_plugin(project: UProject) -> Path:
    """Set PythonScriptPlugin to Enabled in the .uproject (as Unreal's Plugins window would), after copying the
    original next to it. Other content is kept; the file is rewritten tab-indented, like Unreal writes it.
    Returns the backup's path."""
    path = project.uproject
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ProjectError(f"{path.name} is not valid JSON: {e}") from e
    plugins = data.get("Plugins")
    if not isinstance(plugins, list):
        plugins = data["Plugins"] = []
    entry = next((p for p in plugins if isinstance(p, dict) and p.get("Name") == PYTHON_PLUGIN), None)
    if entry is None:
        plugins.append({"Name": PYTHON_PLUGIN, "Enabled": True})
    else:
        entry["Enabled"] = True
    backup = path.with_name(path.name + ".bak")
    n = 1
    while backup.exists():  # never overwrite an earlier backup
        backup = path.with_name(f"{path.name}.bak{n}")
        n += 1
    try:
        backup.write_bytes(raw)
        text = json.dumps(data, indent="\t", ensure_ascii=False) + "\n"
        path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    except OSError as e:
        raise ProjectError(f"Could not update {path}: {e}") from e
    project.plugins[PYTHON_PLUGIN] = True
    return backup


def command_line_mentions_project(command_lines: str, uproject: Path) -> bool:
    """True if any line of a process listing looks like an Unreal editor opened on *uproject*."""
    target = str(uproject).replace("\\", "/").lower()
    for line in command_lines.splitlines():
        low = line.replace("\\", "/").lower()
        if "unrealeditor" in low and target in low:
            return True
    return False


def editor_running_on_project(uproject: Path) -> bool:
    """Best effort: is an Unreal editor already running on this project? False if we cannot tell."""
    try:
        if sys.platform == "win32":
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | Select-Object -ExpandProperty CommandLine"],
                capture_output=True, text=True, timeout=20,
            ).stdout
        else:
            out = subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return False
    return command_line_mentions_project(out, uproject)
