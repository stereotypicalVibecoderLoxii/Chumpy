import QtQuick
import QtQuick.Effects

Item {
    id: root
    property string sourceName: ""
    property color tintColor: "#FFFFFF"
    property int iconSize: 24
    property real rotationAngle: 0

    implicitWidth: iconSize
    implicitHeight: iconSize
    width: iconSize
    height: iconSize

    Image {
        id: rawImg
        anchors.centerIn: parent
        width: root.iconSize
        height: root.iconSize
        source: root.sourceName ? (assetsDirUrl + "/icons/" + root.sourceName + ".svg") : ""
        sourceSize.width: root.iconSize * 2
        sourceSize.height: root.iconSize * 2
        fillMode: Image.PreserveAspectFit
        visible: false
        smooth: true
    }

    MultiEffect {
        anchors.fill: rawImg
        source: rawImg
        colorization: 1.0
        colorizationColor: root.tintColor
        rotation: root.rotationAngle
        visible: root.sourceName !== ""
    }
}
