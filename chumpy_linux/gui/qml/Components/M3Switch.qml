import QtQuick
import QtQuick.Controls

Switch {
    id: root
    property var colors: chumpy.colors
    implicitWidth: 48
    implicitHeight: 28

    indicator: Rectangle {
        implicitWidth: 48
        implicitHeight: 28
        radius: 14
        x: root.leftPadding
        y: parent.height / 2 - height / 2
        color: root.checked ? root.colors.primary : root.colors.surfaceContainerHighest
        border.width: root.checked ? 0 : 1.5
        border.color: root.colors.outline

        Behavior on color { ColorAnimation { duration: 140 } }

        Rectangle {
            width: root.checked ? 20 : 16
            height: root.checked ? 20 : 16
            radius: width / 2
            anchors.verticalCenter: parent.verticalCenter
            x: root.checked ? 24 : 5
            color: root.checked ? root.colors.onPrimary : root.colors.outline
            Behavior on x { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
        }
    }
}
