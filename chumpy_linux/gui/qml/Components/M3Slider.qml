import QtQuick
import QtQuick.Controls

Slider {
    id: root
    property var colors: chumpy.colors
    implicitHeight: 30

    background: Rectangle {
        x: root.leftPadding
        y: root.topPadding + root.availableHeight / 2 - height / 2
        width: root.availableWidth
        height: 6
        radius: 3
        color: root.colors.surfaceContainerHighest

        Rectangle {
            width: root.visualPosition * parent.width
            height: parent.height
            radius: 3
            color: root.colors.primary
        }
    }

    handle: Rectangle {
        x: root.leftPadding + root.visualPosition * (root.availableWidth - width)
        y: root.topPadding + root.availableHeight / 2 - height / 2
        implicitWidth: 18
        implicitHeight: 18
        radius: 9
        color: root.pressed ? root.colors.primaryContainer : root.colors.primary
        border.width: 2
        border.color: root.colors.surfaceContainerHigh
    }
}
