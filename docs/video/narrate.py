"""Stage 1: synthesise the narration, one WAV per sentence, and record each one's length in narration.json."""
from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from script import SCENES, sentences, speech  # noqa: E402

# the first of these that is installed is used; install a Premium voice in System Settings > Accessibility >
# Spoken Content for a more natural read
VOICES = ["Ava (Premium)", "Zoe (Premium)", "Ava (Enhanced)", "Samantha (Enhanced)", "Samantha"]
RATE = 175  # words per minute
SAMPLE_RATE = 24000


def pick_voice() -> str:
    installed = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    names = {line.split("  ")[0].strip() for line in installed.splitlines()}
    return next((v for v in VOICES if v in names), "Samantha")


def say(args: list[str], tries: int = 3) -> None:
    """`say` occasionally hangs on the speech service; give each line a time limit and retry."""
    for attempt in range(tries):
        try:
            subprocess.run(["say", *args], check=True, timeout=60)
            return
        except subprocess.TimeoutExpired:
            print(f"say timed out, retrying ({attempt + 1}/{tries})", flush=True)
    raise SystemExit("say kept hanging; try again, or restart the speech service (killall speechsynthesisd)")


def main(build: Path) -> None:
    out = build / "voice"
    out.mkdir(parents=True, exist_ok=True)
    voice = pick_voice()
    result = {"voice": voice, "scenes": {}}
    for scene in SCENES:
        lines = []
        for i, text in enumerate(sentences(scene["text"])):
            wav = out / f"{scene['id']}_{i}.wav"
            say(["-v", voice, "-r", str(RATE), "-o", str(wav), "--file-format=WAVE",
                 f"--data-format=LEI16@{SAMPLE_RATE}", speech(text)])
            with wave.open(str(wav)) as w:
                lines.append({"text": text, "wav": str(wav), "seconds": w.getnframes() / w.getframerate()})
        result["scenes"][scene["id"]] = lines
    (build / "narration.json").write_text(json.dumps(result, indent=2))
    total = sum(x["seconds"] for v in result["scenes"].values() for x in v)
    print(f"narration: {voice}, {total:.1f} s of speech")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
