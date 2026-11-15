# Checkpoint 1: Scope Lock, ue-mesh-to-glb

**Project:** ue-mesh-to-glb, a desktop tool that exports Static Meshes from an Unreal Engine project as verified `.glb` files (Unreal → FBX → Blender → GLB).
**Working:** individually. New project (not a midterm continuation).

## 1. Current work

Attached: four annotated screenshots of the tool's real window during a real scan and export of my Unreal project, D6scend (UE 5.7, 43 Static Meshes). They were captured from the app's own window rendering; nothing in them is mocked.

1. **Pick a project.** The tool reads the `.uproject` and finds the matching Unreal 5.7 install by itself.
2. **Scan.** Unreal runs headless (no editor window) with a Python script and reports all 43 meshes, with triangle count, vertex count, material slots and size.
3. **Filter and select.** Search and folder filters, and "Select filtered" to tick only the visible rows.
4. **Export.** One Unreal launch exports FBX files and one Blender launch converts them to GLB. My own GLB checker then verifies each file: **43 exported, 0 failed, 39 Verified, 4 Warning.**

**What works:**
- the full pipeline, run for real on Unreal 5.7 and Blender
- both output layouts: keep the project's folders, or flat
- live per-mesh status and log, and remembered settings
- a command-line version that does the same job
- 87 automated tests (fake Unreal and Blender stand-ins, so no editor is needed)

**Still incomplete or untested:**
- Cancel during a real Unreal or Blender run (tested only against fake programs)
- name-collision handling on real data (D6scend has no duplicate names)
- Blender given a broken FBX
- Windows and Linux (only tested on macOS)
- small UI polish: a button label is cut off in the summary dialog

## 2. Locked core scope

**Goal:** select Static Meshes from any Unreal project and get correct GLB files, with the tool proving each file is correct.

**Essential (all implemented; finishing means testing and hardening):**
- project and engine detection
- headless scan with mesh statistics
- multi-select with search and folder filter
- both layouts, plus three name-collision rules (number suffix, skip, overwrite)
- the Unreal → FBX → Blender → GLB export
- the GLB checker: file structure, out-of-range indices, triangle count, size
- clear error messages
- Cancel that never leaves a hung process

**Stretch goals:**
- include engine and plugin content in the scan (implemented, not yet tested on real data)
- keep the intermediate FBX files (done and tested)
- Windows and Linux testing

**Changed since the proposal:**
- **Material names:** GLB materials now use Unreal's *slot* names (for example `Lambert1SG`). The FBX carried different material names (`MM_Base`), and downstream users key on the slot names.
- **Nanite meshes:** a size difference on these is now a Warning, not a failure (see test below). The scan also records the full-detail triangle count.
- **Cut:** the folder *tree* became a folder dropdown filter.

## 3. First test and next steps

**Test: regression against known-good files.**
- **What I tried:** I exported the 37 meshes in D6scend's `Assets/Meshes` folder and compared them with 36 GLBs I had made by hand earlier.
- **What I expected:** every file to match and every file to be Verified.
- **What happened:** all 36 matched the reference files exactly on triangle count and size, but my checker flagged 3 meshes as size mismatches.
- **What I learned:** I investigated with a probe script inside Unreal. Unreal measures size on the *full-detail* mesh, but its FBX exporter writes the *simplified Nanite fallback* mesh. For example, `SM_BoosterCore` exports 673 triangles of its 4,736, and 19 of the 24 Nanite meshes are simplified the same way. The files are correct, so I changed the checker to report this case as a Warning. Real corruption, like bad indices or wrong triangle counts, still fails.
- **Also found:** the same test showed the material names were wrong, which I fixed.

**Biggest risk:** Unreal's headless launch is slow and fragile. It needs an absolute project path, the Python plugin, and the editor closed. Windows and Linux process handling is untested.

**Before Checkpoint 2:**
1. Test failure paths on real runs: Cancel mid-export, a project with the Python plugin off, and a broken FBX.
2. Build a small test project with duplicate mesh names to check the flat layout and all three collision rules for real.
3. Fix the summary-dialog layout and prepare the 10-minute demo flow.

## Credits and AI Use Statement

**Resources:**
- Unreal Engine Python API documentation
- Blender Python API documentation (FBX import, glTF export)
- the Khronos glTF 2.0 specification (GLB binary format)
- Qt for Python (PySide6) documentation
- my own earlier export and conversion scripts from the D6scend project

**AI Use Statement:** I used Claude Code (Anthropic) as a coding assistant. From my written specification it wrote most of the code, the in-engine scripts, the tests and the README. It also ran the tests and the real exports, investigated the Nanite size issue, produced the annotated screenshots, and drafted this update. I set the requirements and made the design decisions, including using Unreal's slot names and keeping the Nanite fallback. I reviewed the results and am responsible for the submission.
