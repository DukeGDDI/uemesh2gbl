# Plan: ue-mesh-to-glb

Status: **draft for review. No code has been written.** Nothing here has been run against Unreal or Blender yet. Items marked **[Q]** are questions for you.

## 1. Approach in one paragraph

Build in this order: **core library + tests, then CLI, then UI**. The pipeline is Unreal (headless, Python script) to FBX, then Blender (headless) to GLB, then a pure-Python GLB verifier. Unreal's own glTF exporter is not used. Each stage talks to the next through JSON files, not stdout parsing, so the core can be tested with fake files and no Unreal or Blender.

## 2. Module layout

```
ue-mesh-to-glb/
  pyproject.toml            # pip install -e .  (deps: PySide6; dev: pytest)
  README.md  PLAN.md  PROMPT.md
  src/ue_mesh_to_glb/
    core/
      project.py            # find/parse .uproject, EngineAssociation, plugin check (PythonScriptPlugin)
      engine.py             # resolve UE install (version / GUID / $UE_ROOT / override), find UnrealEditor-Cmd
      blender.py            # auto-detect Blender (mac/win/linux), version check (3.6+)
      models.py             # dataclasses: MeshInfo, ExportJob, MeshResult, Layout, CollisionPolicy
      scan.py               # build command, run Unreal scan script, read scan.json
      exporter.py           # build job list, run Unreal export script, read export_result.json
      convert.py            # run Blender once for the batch, parse CONVERTED/FAILED lines
      outputs.py            # destination mapping (mirror / flat), collisions, "never leave out dir"
      verify.py             # GLB parser: header, chunks, index range, triangle count, bounds x100
      procs.py              # subprocess runner: timeouts, streamed output, kill whole process tree, cancel
      pipeline.py           # orchestrates scan / export+convert+verify, emits progress events
      settings.py           # QSettings-free settings dataclass (UI persists via QSettings)
    scripts/
      unreal_scan.py        # runs INSIDE Unreal (files, not strings)
      unreal_export.py      # runs INSIDE Unreal
      blender_fbx_to_glb.py # runs INSIDE Blender
    cli.py                  # `ue-mesh-to-glb scan | export` with flags
    ui/
      main_window.py  mesh_table.py  settings_dialog.py  worker.py   # thin PySide6 layer
  tests/                    # pytest; integration tests marked + env-var gated
```

Rules: `core` never imports PySide6. The UI calls `pipeline.py` from a worker `QThread`/`QProcess` and only reacts to events (progress, log line, per-mesh status).

## 3. Key design decisions

| Topic | Decision |
|---|---|
| Unreal to core data | Script writes JSON (`scan.json`, `export_result.json`); the tool reads the file. Stdout goes to the log only. |
| Unreal launch | `UnrealEditor-Cmd "<absolute .uproject>" -ExecCmds="py <script>" -unattended -nopause -nosplash -NullRHI -log -ABSLOG=<log>`; the path is made absolute with `Path.resolve()` in one place. |
| Finishing by itself | Script ends with `QUIT_EDITOR`. I will test both this and `-run=pythonscript -script=` and keep the reliable one (see section 5). |
| Asset Registry | Scan waits for completion (`scan_paths_synchronous` / wait for loading) before querying. |
| Scan stats | `get_assets_by_path('/Game', recursive=True)`, keep `StaticMesh`. Triangles, vertices, slots, bounds are each wrapped in try/except and fall back to `?`. |
| Export | One Unreal launch for the whole selection. `AssetExportTask` with `StaticMeshExporterFBX`, FBX named by a flat unique ID in a temp dir. Material slot names recorded per mesh. |
| Convert | One Blender launch for the batch: import FBX, delete `UCX_*` and non-mesh objects, require exactly one mesh, merge duplicate material slots (compute remap first), `transform_apply(rotation, scale)`, export GLB. Slot names kept exactly. |
| Verify | Own GLB parser. Checks header and chunk lengths, indices < vertex count, triangles == Unreal LOD0, bounds x100 vs Unreal cm within tolerance. Result: Verified / Mismatch. |
| Safety | Timeouts on every subprocess, Cancel kills the whole process tree (`psutil` is not allowed, so `taskkill /T` on Windows, process groups with `killpg` on macOS/Linux). Output paths are checked to stay inside the output folder. |
| Dependencies | Standard library + PySide6 only; pytest for tests. |

## 4. Build order and milestones

1. **Skeleton:** `pyproject.toml`, package, pytest wiring.
2. **Core, test-first** (no Unreal/Blender needed):
   - `.uproject` parsing, engine resolution, Blender detection logic
   - output mapping: both layouts, collisions, 3 policies, path-escape protection
   - command-line construction (absolute path asserted)
   - parsers for scan JSON, export JSON, Blender `CONVERTED`/`FAILED` lines
   - GLB verifier on hand-built GLBs: valid, out-of-range index, truncated
3. **Scripts:** adapt the two reference scripts (read-only) into `scripts/`.
4. **CLI** wired to the pipeline; dry-run mode that prints the commands without launching anything.
5. **Headless-shape check on this machine** (section 5). Needs your OK.
6. **UI:** table with search, folder filter, checkboxes, Select all / none / filtered, progress, per-mesh status, log, Cancel, summary, Open folder, QSettings.
7. **README update** and honest final report (real test counts, what was and wasn't run).

## 5. How I will verify the headless script shape

Done in stages so nothing launches the editor without your approval:

1. **No-engine checks first:** run the whole core test suite, and a CLI dry run that prints the exact Unreal and Blender commands.
2. **Ask you, then run the smallest real check:** a trivial script (writes a JSON with the Unreal version, then quits) with `-ExecCmds` and, separately, with `-run=pythonscript`. Record which one exits cleanly, how long it takes, and whether PythonScriptPlugin is needed.
3. **Scan on your D6scend project** (read-only use; Unreal will still write to its `Saved` and `Intermediate` folders, which I will say in the README).
4. **End-to-end regression** against the 36 known-good GLBs: compare triangle counts, slot order, and bounds. Never modify the project or the reference files.

## 6. Risks

| Risk | Mitigation |
|---|---|
| Editor already open on the project | Detect (lock/process check) and stop with a clear message. |
| First launch is very slow (shaders/DDC) | Indeterminate progress, live log, generous but finite timeout. |
| PythonScriptPlugin not enabled | Check the `.uproject` plugins list before launching; report clearly. |
| Unreal Python API differs between versions | Per-field fallback to `?`; log what was unavailable. |
| Nanite meshes: FBX contains fallback data, so triangle counts may differ | Log a warning; mark Mismatch with a note rather than hiding it. |
| Several UV sets / more than one render mesh in an FBX | Several UV sets: log. More than one render mesh: fail that mesh with a clear message. |
| Dead or hung subprocess | Timeouts plus process-tree kill. |
| Cross-platform process handling untested on Windows/Linux | Unit-test command construction on all platforms; real runs only on this Mac. State that in the report. |

## 7. Out of scope

Materials editing, textures (including the alpha-icon feature of the reference Blender script), scene export, network access, telemetry.

## 8. Questions for your review

- **[Q] Folder name:** your folder is `ue-mesh-to-gbl` but the tool is `ue-mesh-to-glb`. Rename the folder, or keep it and use `glb` for the package name?
- **[Q] Repository:** build inside this folder (it only holds docs so far)?
- **[Q] Tolerances:** OK to start with bounds tolerance of 0.1% or 1 mm, whichever is larger?
- **[Q] Real launches:** may I run the small engine "shape" test from section 5 once the core and CLI are done? I will ask again before the D6scend end-to-end run.
- **[Q] Nanite:** should a triangle-count difference on a Nanite mesh count as Mismatch (failing) or as a warning?
