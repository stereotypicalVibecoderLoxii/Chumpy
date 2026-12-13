import QtQuick
import QtQuick.Controls

TextField {
    id: root
    property var colors: chumpy.colors

    implicitHeight: 40
    leftPadding: 12
    rightPadding: 12
    color: enabled ? colors.onSurface : colors.onSurfaceVariant
    placeholderTextColor: colors.onSurfaceVariant
    selectionColor: colors.primaryContainer
    selectedTextColor: colors.onPrimaryContainer
    font.pixelSize: 13
    opacity: enabled ? 1.0 : 0.55

    background: Rectangle {
        radius: 14
        color: colors.surfaceContainerLow
        border.width: root.activeFocus ? 2 : 1
        border.color: root.activeFocus ? colors.primary : colors.outlineVariant
    }
}
