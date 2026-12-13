import QtQuick
import QtQuick.Effects

Item {
    id: root
    property string wallpaperUrl: ""
    property bool onHome: true
    property bool tunnelUp: false
    property bool grayscaleOffline: false
    property real dimHome: 0.4
    property real dimScreens: 0.5
    property real blurAmount: 0.25
    property string dimTone: "AUTO"
    property bool darkTheme: true
    property real offsetX: 0.0
    property real offsetY: 0.0
    property real userScale: 1.0
    property var colors: chumpy.colors

    readonly property bool active: wallpaperUrl !== ""
    readonly property bool useDarkScrim: dimTone === "DARK" || (dimTone === "AUTO" && darkTheme)
    readonly property real targetDim: onHome ? dimHome : dimScreens
    readonly property real targetBlur: onHome ? 0.0 : blurAmount

    Image {
        id: wpImage
        visible: root.active
        anchors.centerIn: parent
        width: parent.width * Math.max(1.0, root.userScale)
        height: parent.height * Math.max(1.0, root.userScale)
        anchors.horizontalCenterOffset: root.offsetX * (width - parent.width) * 0.5
        anchors.verticalCenterOffset: root.offsetY * (height - parent.height) * 0.5
        source: root.wallpaperUrl
        fillMode: Image.PreserveAspectCrop
        smooth: true
    }

    MultiEffect {
        anchors.fill: wpImage
        source: wpImage
        visible: root.active
        blurEnabled: root.targetBlur > 0.01
        blurMax: 48
        blur: root.targetBlur
        saturation: (root.grayscaleOffline && !root.tunnelUp) ? -1.0 : 0.0

        Behavior on blur { NumberAnimation { duration: 280 } }
        Behavior on saturation { NumberAnimation { duration: 350 } }
    }

    Rectangle {
        anchors.fill: parent
        visible: root.active
        color: {
            var c = Qt.color(root.useDarkScrim ? "#0D0C10" : "#FAF8FD")
            return Qt.rgba(c.r, c.g, c.b, root.targetDim)
        }
        Behavior on color { ColorAnimation { duration: 250 } }
    }
}
