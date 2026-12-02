# Demo video

A narrated, captioned walk-through of the app (about 1:50, 1080p), built entirely from scripts so it can be
rebuilt after UI changes.

```bash
.venv/bin/python docs/video/make_video.py            # narrate, record, assemble (about 5 minutes)
.venv/bin/python docs/video/make_video.py assemble   # only re-caption and re-encode
```

The result is `docs/video/build/ue-mesh-to-glb-demo.mp4`, with captions burned in and also as
`ue-mesh-to-glb-demo.srt`.

| File | What it does |
|---|---|
| `script.py` | The words: one entry per scene. Captions show them; the voice reads them. |
| `narrate.py` | Speaks each sentence with macOS `say` (the first installed of Ava/Zoe Premium, …, Samantha). |
| `record.py` | Drives the real app: creates a project, runs a real scan and export, clicks through the preview and filters, and draws the cursor and title cards. Scenes wait for their narration. |
| `assemble.py` | Adds captions under the app, mixes the narration and encodes the MP4 with ffmpeg. |

**Before recording:** close the Unreal Editor, and keep the mouse off the app window while it records. The demo
exports `~/Workspace/D6scend` into `/Users/Shared/Demo/D6 Props`, which is deleted and recreated on each run.

**A better voice:** install a Premium voice (System Settings › Accessibility › Spoken Content › System voice ›
Manage Voices, for example *Ava (Premium)*) and rebuild; it is picked up automatically.
