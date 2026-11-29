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
