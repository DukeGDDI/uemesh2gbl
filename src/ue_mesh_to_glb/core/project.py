"""Find and parse a .uproject file."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ProjectError


@dataclass
class Project:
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
        return self.plugins.get("PythonScriptPlugin", False)


def find_uproject(folder: str | Path) -> Path:
    p = Path(folder).expanduser()
    if p.is_file() and p.suffix.lower() == ".uproject":
        return p.resolve()
    if not p.is_dir():
        raise ProjectError(f"Project folder does not exist: {p}")
    found = sorted(p.glob("*.uproject"))
    if not found:
        raise ProjectError(f"No .uproject file found in {p}. Pick the folder that contains your .uproject file.")
    if len(found) > 1:
        names = ", ".join(f.name for f in found)
        raise ProjectError(f"More than one .uproject in {p} ({names}). Pick a single one.")
    return found[0].resolve()


def parse_uproject(path: str | Path) -> Project:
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
    return Project(
        uproject=path,
        engine_association=str(data.get("EngineAssociation", "") or ""),
        plugins=plugins,
    )


def load_project(folder: str | Path) -> Project:
    return parse_uproject(find_uproject(folder))


PYTHON_PLUGIN_HELP = (
    "This project does not have the 'Python Editor Script Plugin' enabled, which the tool needs to talk to "
    "Unreal. Open the project in Unreal, go to Edit > Plugins, enable 'Python Editor Script Plugin', restart, "
    "and try again (or add {\"Name\": \"PythonScriptPlugin\", \"Enabled\": true} to the Plugins list in the .uproject)."
)


def require_python_plugin(project: Project) -> None:
    if not project.python_plugin_enabled:
        raise ProjectError(PYTHON_PLUGIN_HELP)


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
