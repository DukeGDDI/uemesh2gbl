"""Build the demo video: narration -> recording -> captions, audio and MP4.

    .venv/bin/python docs/video/make_video.py            # everything
    .venv/bin/python docs/video/make_video.py assemble   # re-caption and re-encode only (after editing captions
                                                         # that keep their length, or the caption style)

Needs: macOS (the `say` voice), ffmpeg, Unreal Engine and Blender (the recording runs a real scan and export of
~/Workspace/D6scend into /Users/Shared/Demo/D6 Props). Close the Unreal Editor first, and don't use the mouse
over the app window while it records (about 3 minutes).
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
BUILD = HERE / "build"
OUT = BUILD / "ue-mesh-to-glb-demo.mp4"
PY = sys.executable


def run(script: str, *args) -> None:
    subprocess.run([PY, str(HERE / script), *map(str, args)], check=True)


if __name__ == "__main__":
    stages = sys.argv[1:] or ["narrate", "record", "assemble"]
    if "narrate" in stages:
        run("narrate.py", BUILD)
    if "record" in stages:
        run("record.py", BUILD)
    if "assemble" in stages:
        run("assemble.py", BUILD, OUT)
