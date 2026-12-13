import QtQuick
import QtQuick.Controls

Button {
    id: root
    property var colors: chumpy.colors
    property bool tonal: false

    implicitHeight: 38
    implicitWidth: Math.max(84, lbl.implicitWidth + 28)
    opacity: enabled ? 1.0 : 0.45

    contentItem: Text {
        id: lbl
        text: root.text
        color: root.tonal ? root.colors.onSecondaryContainer : root.colors.onPrimary
        font.pixelSize: 13
        font.weight: Font.Medium
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    background: Rectangle {
        radius: 19
        color: {
            var base = root.tonal ? root.colors.secondaryContainer : root.colors.primary
            if (!root.enabled) return root.colors.surfaceContainerHighest
            return root.down ? Qt.darker(base, 1.12) : (root.hovered ? Qt.lighter(base, 1.06) : base)
        }
        Behavior on color { ColorAnimation { duration: 120 } }
    }
}
