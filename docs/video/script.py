"""The demo video's script: one entry per scene. Captions show `text`; the synthetic voice reads `speech` (the same
words, spelled so the voice says them right). Edit here, then rebuild with make_video.py."""

SCENES = [
    dict(id="problem", text="Your Unreal project is full of 3D models. But outside Unreal, nothing can open them."),
    dict(id="promise", text="UE Mesh to GLB exports them as GLB files that work almost anywhere. "
                            "And it checks every file it makes."),
    dict(id="project", text="Start with a project: a folder that remembers which Unreal project to export from, "
                            "your choices, and every file you export. "
                            "The tool reads the engine version and finds Unreal for you."),
    dict(id="scan", text="Scan runs Unreal in the background and lists every Static Mesh, "
                         "with its triangles, vertices, material slots and size."),
    dict(id="find", text="Find models by name or path, or browse the Unreal project's folders."),
    dict(id="tick", text="Tick the ones you want. The Export button always tells you how many."),
    dict(id="export", text="Exports always go into the project's own folder, mirroring Unreal's folders or all in "
                           "one place. Each file is checked against Unreal's numbers: the triangle count, the size, "
                           "and that the geometry isn't corrupt."),
    dict(id="preview", text="Click any exported model to inspect it in 3D. Each material slot gets its own colour, "
                            "so you can see exactly how the model is split up."),
    dict(id="problems", text="Anything that doesn't match Unreal is flagged, with the reason. "
                             "Here, Unreal exported a simplified Nanite mesh. "
                             "You can also list only what you haven't exported yet."),
    dict(id="remembers", text="Close it and come back tomorrow. Everything is still there, "
                              "saved in one readable file in the project."),
    dict(id="cli", text="And the same projects work from the command line, for scripts and automation."),
    dict(id="end", text=""),
]

# words the voice would otherwise mispronounce
SAY_AS = {"UE Mesh to GLB": "U E Mesh to G L B", "GLB": "G L B", "3D": "3 D"}


# narration timing inside a scene (seconds): start, gap between sentences, and the pause after the last one
LEAD, GAP, TAIL = 0.6, 0.35, 0.9


def narration_plan(lines: list[dict]) -> tuple[list[tuple[float, float]], float]:
    """[(start, end)] of each sentence within its scene, and the shortest the scene may be."""
    t, out = LEAD, []
    for line in lines:
        out.append((t, t + line["seconds"]))
        t += line["seconds"] + GAP
    return out, (t - GAP + TAIL) if lines else 2.5


def sentences(text: str) -> list[str]:
    """Split a scene's text into caption-sized sentences (one caption each)."""
    out, cur = [], []
    for word in text.split():
        cur.append(word)
        if word.endswith((".", "?", "!")):
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def speech(text: str) -> str:
    for k in sorted(SAY_AS, key=len, reverse=True):
        text = text.replace(k, SAY_AS[k])
    return text
