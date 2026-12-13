import QtQuick
import QtQuick.Controls

CheckBox {
    id: root
    property var colors: chumpy.colors
    spacing: 10
    padding: 4

    indicator: Rectangle {
        implicitWidth: 20
        implicitHeight: 20
        x: root.leftPadding
        y: parent.height / 2 - height / 2
        radius: 6
        color: root.checked ? root.colors.primary : "transparent"
        border.width: 2
        border.color: root.checked ? root.colors.primary : root.colors.outline

        SvgIcon {
            visible: root.checked
            anchors.centerIn: parent
            sourceName: "ic_check"
            tintColor: root.colors.onPrimary
            iconSize: 14
        }
    }

    contentItem: Text {
        text: root.text
        color: root.colors.onSurface
        font.pixelSize: 13
        leftPadding: root.indicator.width + root.spacing
        verticalAlignment: Text.AlignVCenter
        wrapMode: Text.WordWrap
    }
}
