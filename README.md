# ue-mesh-to-glb

**A small desktop tool that pulls 3D models out of an Unreal Engine project and saves them as `.glb` files that can be used anywhere.**

---

## The problem in plain language

Unreal Engine is a popular program for building games and interactive 3D experiences. A project made in Unreal stores its 3D models (called **Static Meshes**, such as a chair, a rock, or a building) in a private, binary format that other programs can't open.

If you want to reuse those models in a web page, an AR app, a 3D viewer, or another game engine, you have to export them one at a time by hand through Unreal's editor. That is slow and easy to get wrong when a project has dozens or hundreds of models.

## What this tool does

You point it at an Unreal project, tick the models you want, choose where to save them, and press **Export**. It produces one `.glb` file per model. (GLB is a widely supported, single-file 3D format, sometimes called "the JPEG of 3D".)

It does **only** this. It doesn't edit materials, export textures, or export whole scenes.

## What using it looks like

1. **Choose a project.** Select the folder containing your Unreal project's `.uproject` file. The tool finds it and works out which installed version of Unreal Engine the project uses. You can override this if needed.
2. **Scan.** The tool lists every Static Mesh in the project with its name, location, triangle count, vertex count, number of material slots, and size. A search box and folder filter help you find models, and checkboxes (with Select all / none / filtered) let you pick them.
3. **Choose where the files go.** Pick an output folder and one of two layouts:
   - **Keep project organisation:** mirrors the project's own folders. For example, `/Game/Meshes/Furniture/SM_Chair` becomes `<output>/Meshes/Furniture/SM_Chair.glb`.
   - **Flat:** every file goes into one folder. If two models share a name, you decide whether to add a number, skip, or overwrite.
4. **Export.** A progress bar and a live log show what's happening, with a status for each model (queued, exported, converted, or failed with the reason). You can cancel at any time. When it finishes you get a summary and a button to open the output folder.
5. **Preview.** Click any exported model in the list to see its GLB in 3D beside the list (drag to orbit, scroll to zoom), with its size in centimetres. **Open .glb...** previews any other GLB file.

The window never freezes while the work runs in the background, and the tool remembers your last settings.

A **command-line version** does the same job without the window, which is useful for scripting and automation.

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

- **Unreal Engine** installed (the tool uses the version your project specifies). The project must have Unreal's *Python Editor Script* plugin enabled; the tool tells you clearly if it doesn't.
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

The window opens with three sections:

1. **Unreal project:** click **Browse...** and pick the folder that contains your `.uproject`. The Engine line should show the Unreal install it found; use **Override...** if it is wrong. Then click **Scan** (the first scan of a project can take a few minutes; later ones take about 30 seconds).
2. **Static Meshes:** tick the meshes to export, or use the search box, the Folder filter and **Select filtered**.
3. **Output:** choose an output folder and a layout, then click **Export**. Watch the Status and Verified columns and the log; a summary appears at the end.
4. **3D preview:** click an exported mesh's row to see its GLB in the panel to the right of the table. Drag to orbit, scroll to zoom; **Open .glb...** loads any GLB from disk.

**Settings...** holds the Blender path (found automatically in the usual places) and the option to keep the intermediate FBX files. The app remembers your choices between runs. Close the project in the Unreal Editor before scanning or exporting.

**macOS: add it to the Dock.** This builds a small launcher app in `~/Applications` and pins it to the Dock:

```bash
.venv/bin/python packaging/make_macos_app.py --add-to-dock
```

The launcher runs this checkout's `.venv`, so code changes take effect without rebuilding it. Rebuild it if you move the project folder, recreate the `.venv` or upgrade Python. Leave out `--add-to-dock` to only build the app; you can then drag it to the Dock yourself. If it fails to start, look in `~/Library/Logs/ue-mesh-to-glb.log`.

### 3. Or use the command line

The same job, without the window:

```bash
# list the Static Meshes in a project (optionally save the result)
ue-mesh-to-glb scan --project /path/to/ProjectFolder --json scan.json

# export everything, keeping the project's folder structure
ue-mesh-to-glb export --project /path/to/ProjectFolder --out ./glb --all

# export some meshes, flat, adding a number if two names collide
ue-mesh-to-glb export --project /path/to/ProjectFolder --out ./glb \
    --select "SM_Number*" "/Game/Props/*" --layout flat --policy suffix

# show the exact commands without launching Unreal or Blender
ue-mesh-to-glb export --project ... --out ./glb --all --scan-json scan.json --dry-run
```

Other useful options: `--engine DIR` (Unreal root; otherwise `$UE_ROOT`, then the version in the `.uproject`), `--blender PATH`, `--keep-fbx DIR`, `--include-engine-content`. The process exits with 0 when no mesh failed and no GLB was a Mismatch (Warnings are allowed). With the environment not activated, prefix the commands with `.venv/bin/` (Windows: `.venv\Scripts\`).

### 4. Run the tests

None of them launch Unreal or Blender:

```bash
.venv/bin/pytest
```

Tests that do launch the real programs are marked `integration` and only run with `UE_MESH_TO_GLB_INTEGRATION=1`.

## Things to be aware of

- **Don't have the same project open in the Unreal Editor** while scanning or exporting. The tool will warn you if it detects this.
- **The first run is slow.** Unreal needs to prepare shaders and caches. The log shows progress so you know it hasn't stalled.
- **Unreal writes to the project folder.** Launching the engine, even in the background, creates or updates files in the project's `Saved` and `Intermediate` folders. The tool never changes your models or content.
- **Known limitations** (logged by the tool rather than solved):
  - *Nanite* meshes: Unreal's FBX exporter writes the Nanite **fallback** mesh, which Unreal often simplifies (in one test project, 19 of 24 Nanite meshes had fewer triangles than their source, for example 1,515 instead of 20,480). Those GLBs are lower-detail than what Unreal shows. Unreal reports bounds from the full-detail source mesh, so a bounds difference on a simplified fallback is shown as a **Warning**, not a Mismatch. The scan records both triangle counts.
  - Models with several UV sets (texture-mapping layers).
  - Models whose FBX contains more than one visible mesh; these are reported as failures with a clear message.

## Project status

The core library, command-line tool and graphical interface are written and covered by automated tests that use **fake** Unreal and Blender programs. **The tool has not yet been run against a real Unreal Engine or Blender.** The first real run will confirm details that can only be checked on an installed engine (for example which Unreal Python functions report triangle counts, and whether the editor quits by itself). See [PLAN.md](PLAN.md) and the specification in [PROMPT.md](PROMPT.md).

## Design principles

- **Separated layers:** a core library with no user interface, a command-line tool, and a thin window on top.
- **Minimal dependencies:** only Python's standard library and PySide6 (plus `pytest` for tests).
- **Safe by design:** never hangs on a stuck process (timeouts, and Cancel stops everything), never writes outside the chosen output folder, and gives a clear message for every failure a user might hit.
- **Tested:** automated tests cover the logic that doesn't need Unreal or Blender; the slow tests that launch them are opt-in.
