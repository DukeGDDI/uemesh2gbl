"""3D preview: the QML scene compiles against this PySide6, and the widget handles paths. No GPU rendering checked here."""
import os

import pytest

pytest.importorskip("PySide6.QtQuick3D")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from glbbuilder import POS, TRIS, build_glb  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_qml_scene_compiles(app):
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from ue_mesh_to_glb.ui.preview import QML_FILE
    engine = QQmlEngine()
    comp = QQmlComponent(engine, QUrl.fromLocalFile(str(QML_FILE)))
    assert comp.status() == QQmlComponent.Ready, [e.toString() for e in comp.errors()]


def test_qml_file_is_packaged():
    from ue_mesh_to_glb.ui.preview import QML_FILE
    assert QML_FILE.is_file()


def test_preview_paths(app, tmp_path):
    from ue_mesh_to_glb.ui.preview import GlbPreview
    w = GlbPreview()
    w.set_glb(None)
    assert w.current() is None
    w.set_glb(str(tmp_path / "missing.glb"), "SM_Missing")
    assert w.current() is None and "No GLB" in w.info.text() and "SM_Missing" in w.title.text()
    glb = tmp_path / "SM_Box.glb"
    glb.write_bytes(build_glb(POS, TRIS))
    w.set_glb(str(glb), "SM_Box")
    assert w.current() == str(glb) and "SM_Box" in w.title.text()


def test_app_icon_draws(app):
    from ue_mesh_to_glb.ui.icon import app_icon, icon_image
    img = icon_image(128)
    assert img.width() == 128 and img.pixelColor(64, 64).alpha() == 255  # tile is opaque in the middle
    assert img.pixelColor(1, 1).alpha() == 0  # transparent corner
    assert not app_icon().isNull()


def _with_materials(names):
    """build_glb's box with one primitive per material name (same triangles, enough for these checks)."""
    from ue_mesh_to_glb.core.verify import parse_glb
    import json, struct
    doc, blob = parse_glb(build_glb(POS, TRIS))
    doc["materials"] = [{"name": n, "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}} for n in names]
    doc["meshes"][0]["primitives"] = [{"attributes": {"POSITION": 0}, "indices": 1, "material": i}
                                      for i in range(len(names))]
    js = json.dumps(doc).encode()
    js += b" " * ((-len(js)) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(blob), 0x004E4942) + blob
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body


def test_tint_slots_gives_each_material_its_own_colour():
    from ue_mesh_to_glb.core.verify import parse_glb
    from ue_mesh_to_glb.ui.preview import slot_color, tint_slots
    src = _with_materials(["Body", "Glass", "Trim"])
    data, legend = tint_slots(src)
    assert legend == [("Body", slot_color(0)), ("Glass", slot_color(1)), ("Trim", slot_color(2))]
    doc, blob = parse_glb(data)
    assert blob == parse_glb(src)[1]  # geometry untouched
    colours = [tuple(m["pbrMetallicRoughness"]["baseColorFactor"]) for m in doc["materials"]]
    assert len(set(colours)) == 3
    assert all("baseColorTexture" not in m["pbrMetallicRoughness"] for m in doc["materials"])
    assert [m["name"] for m in doc["materials"]] == ["Body", "Glass", "Trim"]


def test_slot_colours_stay_distinct_past_the_palette():
    from ue_mesh_to_glb.ui.preview import slot_color
    assert len({slot_color(i) for i in range(40)}) == 40


def test_preview_uses_tinted_copy_and_leaves_glb_alone(app, tmp_path):
    from PySide6.QtCore import QUrl
    from ue_mesh_to_glb.ui.preview import GlbPreview
    glb = tmp_path / "SM_Car.glb"
    src = _with_materials(["Body", "Glass"])
    glb.write_bytes(src)
    w = GlbPreview()
    w.set_glb(str(glb), "SM_Car")
    assert [n for n, _ in w.legend()] == ["Body", "Glass"]
    if w.root is not None:
        shown = w.root.property("source").toLocalFile()
        assert shown != str(glb) and shown.endswith("SM_Car.glb")
    assert glb.read_bytes() == src
    w.color_slots.setChecked(False)
    assert w.legend() == []
    if w.root is not None:
        assert w.root.property("source") == QUrl.fromLocalFile(str(glb))
