# ue-mesh-to-glb

**A small desktop tool that pulls 3D models out of an Unreal Engine project and saves them as `.glb` files that can be used anywhere.**

### ▶ [Watch the demo video](https://youtu.be/rUunvoHXqoQ)

<a href="https://youtu.be/rUunvoHXqoQ"><img src="docs/breakdown/img/video_thumbnail.jpg" alt="Demo video: Technical Art Final, UE Mesh 2 GBL, presented by Rodney Aiglstorfer" width="480"></a>

![The main window: the Unreal project's folders, its Static Meshes with their export results, and a 3D preview of the selected GLB with each material slot in its own colour](docs/breakdown/img/02_preview.jpg)

*An Unreal 5.8 project with 282 Static Meshes. The selected bridge has been exported and checked; the preview colours each of its four material slots.*

---

## The problem in plain language

Unreal Engine is a popular program for building games and interactive 3D experiences. A project made in Unreal stores its 3D models (called **Static Meshes**, such as a chair, a rock, or a building) in a private, binary format that other programs can't open.

If you want to reuse those models in a web page, an AR app, a 3D viewer, or another game engine, you have to export them one at a time by hand through Unreal's editor. That is slow and easy to get wrong when a project has dozens or hundreds of models.

## What this tool does

You create a **project** for an Unreal project, tick the models you want, and press **Export**. It produces one `.glb` file per model. (GLB is a widely supported, single-file 3D format, sometimes called "the JPEG of 3D".)

It does **only** this. It doesn't edit materials, export textures, or export whole scenes.

## Projects

A project is a folder you choose. It holds:

- **`uemesh2glb.json`:** which Unreal project to export from, the export choices, the last scan, which models are ticked, and a record of every export and its check result. The file is plain, readable JSON and is saved automatically as you work.
- **The exported `.glb` files**, in the project's export folder (`glb/` unless you choose another one). Exports always stay inside the project folder.
- **`fbx/`**, only if you choose to keep the intermediate FBX files.

```
My Props/                  <- the project folder
├── uemesh2glb.json
└── glb/
    └── Meshes/Furniture/SM_Chair.glb
```

The Unreal project is stored by a path relative to the project folder, so you can move both together, or put the project folder in version control. You can have several projects for the same Unreal project, for example one per client or one per set of models.

Things that depend on the computer rather than the project stay in the app's own settings: where Blender is installed, and which Unreal Engine install to use if it isn't the one the Unreal project names.

If you open a project folder that already contains `.glb` files where an export would put them (for example from before you used projects), the next scan lists them as **On disk**, so they show in the preview and aren't counted as "not yet exported".

## What using it looks like

1. **Create a project.** Choose **New Project...**, pick (or create) a folder for it and the Unreal project to export from (its folder or its `.uproject`). The tool reads which Unreal Engine version the project uses and finds it.
2. **Scan.** The tool lists every Static Mesh in the Unreal project with its name, location, triangle count, vertex count, number of material slots, and size. A search box, a folder sidebar and a **Show** filter (all, problems only, not yet exported) help you find models; tick the ones you want.
3. **Export.** The Export sheet shows where the files go and lets you choose one of two layouts:
   - **Keep the Unreal project's folder structure:** `/Game/Meshes/Furniture/SM_Chair` becomes `glb/Meshes/Furniture/SM_Chair.glb`.
   - **Put every file in the export folder:** if two models share a name, you decide whether to keep both (adding a number), skip, or replace.

   A progress bar in the status bar and a log (View › Log) show what's happening, with a result for each model. You can stop at any time. When it finishes you get a summary and a button to reveal the export folder.
4. **Preview.** Click any exported model in the list to see its GLB in 3D beside the list (drag to orbit, scroll to zoom), with its size in centimetres and each material slot in its own colour. **File › Open GLB in Preview...** previews any other GLB file.

The window never freezes while the work runs in the background. Everything about the project is saved in it, so reopening the project brings back the list, your ticks and the export results.

A **command-line version** works on the same project folders, which is useful for scripting and automation.

## How it works

The tool chains together programs you already have installed:

```
Unreal Engine  ──►  FBX file  ──►  Blender  ──►  GLB file
 (runs hidden,      (temporary)    (runs hidden,    (your result)
  exports models)                   converts them)
```

1. **Unreal Engine** is launched in the background (no window) to list the models and export each one as an intermediate `.fbx` file.
2. **Blender** is launched in the background to convert all those FBX files into `.glb` in one go. During this step it removes Unreal's collision shapes, merges duplicate materials, and makes sure the model has the correct real-world size and orientation.
3. **The tool checks its own work** (see below).

### Why not just use Unreal's built-in glTF exporter?

In testing with Unreal Engine 5.7.4, Unreal's own glTF exporter produced **corrupt or truncated geometry for some models**. Its FBX exporter does not have this problem, so this tool uses FBX as a reliable middle step and lets Blender do the final conversion.

### Built-in verification

After conversion, the tool opens each `.glb` and checks it without needing any graphics hardware:

- The file structure is valid and not truncated.
- Every triangle refers to a vertex that actually exists (the exact kind of corruption described above).
- The triangle count matches what Unreal reported.
- The model's dimensions match Unreal's, after converting centimetres to metres.

Each model gets a **Verified** or **Mismatch** result, and any mismatches are listed in the final summary.

## Requirements

- **Unreal Engine** installed (the tool uses the version your project specifies). The tool uses Unreal's *Python Editor Script* plugin. It turns it on for its own runs when the Unreal project doesn't mention it; if the project turns it off, the tool offers to turn it on (keeping a backup of the `.uproject`).
- **Blender 3.6 or newer.** The tool looks for it in the usual places on macOS, Windows, and Linux, and you can set the path manually.
- **Python 3.11+** and **PySide6** (the Qt toolkit for Python) for the window. The 3D preview uses Qt Quick 3D, which comes with PySide6 and draws with Metal on macOS, Direct3D on Windows and Vulkan or OpenGL on Linux.
- Works on macOS, Windows, and Linux. Needs no internet connection and sends no data anywhere.

## Installation and use

### 1. Install (once)

You need Python 3.11 or newer (`python3 --version` to check). From the project folder, create a private Python environment and install the tool into it:

```bash
cd /path/to/ue-mesh-to-glb
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

On Windows, use `py -m venv .venv` and `.venv\Scripts\pip install -e ".[dev]"`.

This installs PySide6 (the window toolkit) and pytest. Unreal Engine and Blender are installed separately (see Requirements).

### 2. Launch the app

```bash
.venv/bin/ue-mesh-to-glb-gui
```

On Windows: `.venv\Scripts\ue-mesh-to-glb-gui`. If you prefer, activate the environment first (`source .venv/bin/activate` on macOS/Linux, `.venv\Scripts\activate` on Windows); then plain `ue-mesh-to-glb-gui` works.

The first window offers **New Project...**, **Open Project...** and your recent projects. The app reopens the last project when it starts.

- **File:** New, Open, Open Recent and Close Project; **Scan Source** (Cmd/Ctrl+R; the first scan of an Unreal project can take a few minutes, later ones about 30 seconds); **Export Ticked...** (Cmd/Ctrl+E); Stop (Esc); reveal the project or export folder.
- **Edit:** copy asset paths, find, and tick or untick rows (Space ticks the selected rows).
- **View:** the folder sidebar, preview and log; the Show filter; which columns to show; Reset Layout.
- **Project:** **Project Settings...** (the Unreal project, export folder, layout, what to do when a file exists, engine and plugin content, keeping FBX files); reveal the Unreal project; **Engine for This Machine...** to use a different Unreal install on this computer; **Enable Python Plugin...** when the Unreal project turns that plugin off.
- **Settings...** (in the app menu on macOS) holds the Blender path, found automatically in the usual places.

A banner above the list appears only when something needs attention: the Unreal project can't be found, its Python plugin is turned off, or its content has changed since the last scan. Close the Unreal project in the Unreal Editor before scanning or exporting.

**macOS: add it to the Dock.** This builds a small launcher app in `~/Applications` and pins it to the Dock:

```bash
.venv/bin/python packaging/make_macos_app.py --add-to-dock
```

The launcher runs this checkout's `.venv`, so code changes take effect without rebuilding it. Rebuild it if you move the project folder, recreate the `.venv` or upgrade Python. Leave out `--add-to-dock` to only build the app; you can then drag it to the Dock yourself. If it fails to start, look in `~/Library/Logs/ue-mesh-to-glb.log`.

### 3. Or use the command line

The same projects, without the window:

```bash
# create a project for an Unreal project
ue-mesh-to-glb new ./MyProps --source /path/to/UnrealProject

# list the Unreal project's Static Meshes (saved in the project)
ue-mesh-to-glb scan ./MyProps

# export the meshes ticked in the app (the default), every mesh, or by pattern
ue-mesh-to-glb export ./MyProps
ue-mesh-to-glb export ./MyProps --all
ue-mesh-to-glb export ./MyProps --select "SM_Number*" "/Game/Props/*"

# what the project holds: source, settings, last scan, export results
ue-mesh-to-glb info ./MyProps

# show the exact commands without launching Unreal or Blender
ue-mesh-to-glb export ./MyProps --all --dry-run
```

`new` takes the same choices as Project Settings: `--export-folder`, `--layout keep|flat`, `--if-exists suffix|skip|overwrite`, `--include-engine-content`, `--keep-fbx`. Options for this computer: `--engine DIR` (Unreal root; otherwise `$UE_ROOT`, then the version in the `.uproject`) and `--blender PATH` (otherwise `$BLENDER_PATH`, then the usual places). `export --rescan` scans first; `enable-python DIR` turns on the Unreal project's Python plugin. Exports are recorded in the project, so the app shows them too. The process exits with 0 when no mesh failed and no GLB was a Mismatch (Warnings are allowed). With the environment not activated, prefix the commands with `.venv/bin/` (Windows: `.venv\Scripts\`).

### 4. Run the tests

None of them launch Unreal or Blender:

```bash
.venv/bin/pytest
```

Tests that do launch the real programs are marked `integration` and only run with `UE_MESH_TO_GLB_INTEGRATION=1`.

## Things to be aware of

- **Don't have the same project open in the Unreal Editor** while scanning or exporting. The tool will warn you if it detects this.
- **The first run is slow.** Unreal needs to prepare shaders and caches. The log shows progress so you know it hasn't stalled.
- **Unreal writes to the Unreal project's folder.** Launching the engine, even in the background, creates or updates files in the project's `Saved` and `Intermediate` folders. The tool never changes your models or content.
- **Known limitations** (logged by the tool rather than solved):
  - *Nanite* meshes: Unreal's FBX exporter writes the Nanite **fallback** mesh, which Unreal often simplifies (in one test project, 19 of 24 Nanite meshes had fewer triangles than their source, for example 1,515 instead of 20,480). Those GLBs are lower-detail than what Unreal shows. Unreal reports bounds from the full-detail source mesh, so a bounds difference on a simplified fallback is shown as a **Warning**, not a Mismatch. The scan records both triangle counts.
  - Models with several UV sets (texture-mapping layers).
  - Models whose FBX contains more than one visible mesh; these are reported as failures with a clear message.

## Project status

The core library, command-line tool and window are covered by automated tests that use **fake** Unreal and Blender programs, and the tool has been run end to end against Unreal Engine 5.7 and 5.8 with Blender. See [PLAN.md](PLAN.md) and the specification in [PROMPT.md](PROMPT.md).

## Design principles

- **Separated layers:** a core library with no user interface, a command-line tool, and a thin window on top.
- **Minimal dependencies:** only Python's standard library and PySide6 (plus `pytest` for tests).
- **Safe by design:** never hangs on a stuck process (timeouts, and Cancel stops everything), never writes outside the project folder, and gives a clear message for every failure a user might hit.
- **Tested:** automated tests cover the logic that doesn't need Unreal or Blender; the slow tests that launch them are opt-in.
