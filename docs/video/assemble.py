"""Stage 3: add captions and narration to the recorded frames and encode the MP4 (plus an .srt)."""
from __future__ import annotations

import array
import json
import subprocess
import sys
import wave
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter

sys.path.insert(0, str(Path(__file__).parent))
from record import APP_H, BAND, H, W  # noqa: E402
from script import SCENES, narration_plan  # noqa: E402

SAMPLE_RATE = 24000


def captions(timeline: list[dict], narration: dict) -> list[tuple[float, float, str]]:
    """[(start, end, text)] in video time."""
    out, t = [], 0.0
    for scene in SCENES:
        length = sum(e["dur"] for e in timeline if e["scene"] == scene["id"])
        lines = narration["scenes"][scene["id"]]
        times, _ = narration_plan(lines)
        for line, (a, b) in zip(lines, times):
            out.append((t + a, t + b + 0.25, line["text"]))
        t += length
    return out


def caption_frame(src: str, caption: str, out: Path) -> None:
    img = QImage(src)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    font = QFont("Helvetica Neue", 34, QFont.Medium)
    p.setFont(font)
    fm = QFontMetricsF(font)
    box = fm.boundingRect(QRectF(0, 0, 1500, 400), Qt.AlignCenter | Qt.TextWordWrap, caption)
    r = QRectF((W - box.width()) / 2 - 28, APP_H + (BAND - box.height()) / 2 - 12, box.width() + 56,
               box.height() + 24)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(0, 0, 0, 200))
    p.drawRoundedRect(r, 14, 14)
    p.setPen(QColor("white"))
    p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, caption)
    p.end()
    img.save(str(out))


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main(build: Path, out: Path) -> None:
    timeline = json.loads((build / "timeline.json").read_text())
    narration = json.loads((build / "narration.json").read_text())
    caps = captions(timeline, narration)
    final = build / "final"
    final.mkdir(exist_ok=True)
    for f in final.glob("*.png"):
        f.unlink()

    # ---- split frames at caption boundaries and burn the captions in
    def caption_at(t: float) -> str:
        return next((c for a, b, c in caps if a <= t < b), "")

    cuts = sorted({x for a, b, _ in caps for x in (a, b)})
    pieces, cache, t = [], {}, 0.0
    for e in timeline:
        start, end = t, t + e["dur"]
        points = [start] + [c for c in cuts if start < c < end] + [end]
        for a, b in zip(points, points[1:]):
            cap = caption_at((a + b) / 2)
            key = (e["file"], cap)
            if key not in cache:
                if cap:
                    f = final / f"{len(cache):05d}.png"
                    caption_frame(e["file"], cap, f)
                    cache[key] = str(f)
                else:
                    cache[key] = e["file"]
            pieces.append((cache[key], b - a))
        t = end
    total = t
    lst = build / "frames.txt"
    with lst.open("w") as fh:
        for f, d in pieces:
            fh.write(f"file '{f}'\nduration {d:.4f}\n")
        fh.write(f"file '{pieces[-1][0]}'\n")  # the concat demuxer needs the last file twice

    # ---- narration track
    track = array.array("h", bytes(2 * int(total * SAMPLE_RATE + SAMPLE_RATE)))
    t = 0.0
    for scene in SCENES:
        lines = narration["scenes"][scene["id"]]
        times, _ = narration_plan(lines)
        for line, (a, _) in zip(lines, times):
            with wave.open(line["wav"]) as w:
                assert w.getframerate() == SAMPLE_RATE and w.getnchannels() == 1
                samples = array.array("h", w.readframes(w.getnframes()))
            i = int((t + a) * SAMPLE_RATE)
            track[i:i + len(samples)] = samples
        t += sum(e["dur"] for e in timeline if e["scene"] == scene["id"])
    audio = build / "narration.wav"
    with wave.open(str(audio), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(track[:int(total * SAMPLE_RATE)].tobytes())

    # ---- encode
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-i", str(audio), "-vf", f"fps=30,scale={W}:{H},format=yuv420p", "-c:v", "libx264",
                    "-preset", "slow", "-crf", "18", "-tune", "stillimage", "-c:a", "aac", "-b:a", "160k",
                    "-movflags", "+faststart", "-shortest", str(out)], check=True)
    srt = out.with_suffix(".srt")
    srt.write_text("\n".join(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{c}\n" for i, (a, b, c) in enumerate(caps, 1)))
    print(f"{out} ({total:.1f} s), {srt}")


if __name__ == "__main__":
    app = QGuiApplication(sys.argv[:1])
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
