// 3D preview of one GLB file. Loaded at runtime by Qt Quick 3D's RuntimeLoader (no extra dependencies).
// Python sets `source`; the scene frames the model from its bounds. Drag to orbit, scroll to zoom.
import QtQuick
import QtQuick3D
import QtQuick3D.Helpers
import QtQuick3D.AssetUtils

Item {
    id: root
    property url source: ""
    // "empty", "loading", "ready" or "error"; read by Python to show a message
    property string state3d: "empty"
    property string errorText: ""
    property real modelSize: 0

    View3D {
        id: view
        anchors.fill: parent
        environment: SceneEnvironment {
            backgroundMode: SceneEnvironment.Color
            clearColor: "#2b2f36"
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
        }

        Node {
            id: pivot
            eulerRotation: Qt.vector3d(-20, 35, 0)
            PerspectiveCamera {
                id: camera
                position: Qt.vector3d(0, 0, 3)
                clipNear: 0.001
                clipFar: 1000
            }
        }

        DirectionalLight { eulerRotation: Qt.vector3d(-35, -30, 0); brightness: 1.6 }
        DirectionalLight { eulerRotation: Qt.vector3d(25, 150, 0); brightness: 0.7 }
        DirectionalLight { eulerRotation: Qt.vector3d(80, 0, 0); brightness: 0.4 }

        RuntimeLoader {
            id: loader
            source: root.source
            onStatusChanged: root.updateState()
        }
    }

    OrbitCameraController {
        anchors.fill: parent
        origin: pivot
        camera: camera
    }

    function updateState() {
        if (root.source == "") { root.state3d = "empty"; return }
        if (loader.status === RuntimeLoader.Success) {
            pivot.eulerRotation = Qt.vector3d(-20, 35, 0)  // new model: start from the default 3/4 view
            root.state3d = "ready"; root.frame()
        }
        else if (loader.status === RuntimeLoader.Error) { root.state3d = "error"; root.errorText = loader.errorString }
        else root.state3d = "loading"
    }

    // Centre the model on the orbit pivot and back the camera off so it fits. Python passes the bounds
    // (read from the GLB itself), because RuntimeLoader.bounds stays empty for these files.
    property vector3d boundsMin: Qt.vector3d(0, 0, 0)
    property vector3d boundsMax: Qt.vector3d(0, 0, 0)
    function frame() {
        var mn = root.boundsMin, mx = root.boundsMax
        var size = Qt.vector3d(mx.x - mn.x, mx.y - mn.y, mx.z - mn.z)
        var radius = Math.max(0.0005, 0.5 * Math.sqrt(size.x * size.x + size.y * size.y + size.z * size.z))
        root.modelSize = 2 * radius
        loader.position = Qt.vector3d(-(mn.x + mx.x) / 2, -(mn.y + mx.y) / 2, -(mn.z + mx.z) / 2)
        // fit inside whichever field of view is narrower: vertical, or horizontal for a tall, narrow panel
        var vHalf = camera.fieldOfView * Math.PI / 360
        var aspect = view.height > 0 ? view.width / view.height : 1
        var hHalf = Math.atan(Math.tan(vHalf) * aspect)
        camera.position = Qt.vector3d(0, 0, 1.05 * radius / Math.sin(Math.min(vHalf, hHalf)))
        camera.clipNear = radius / 100
        camera.clipFar = radius * 100
    }

    onSourceChanged: updateState()
    onWidthChanged: if (root.state3d === "ready") frame()
    onHeightChanged: if (root.state3d === "ready") frame()
}
