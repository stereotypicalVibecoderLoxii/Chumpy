import QtQuick

Rectangle {
    id: root
    property string value: ""
    property string iconName: ""
    property color containerColor: "#F3EDF7"
    property color contentColor: "#1D1B20"
    property bool compact: false
    property bool showStatusDot: false
    property bool statusUp: false
    property bool clickable: false

    signal clicked()
    signal longClicked()

    radius: height / 2
    color: containerColor
    implicitHeight: compact ? 24 : 32
    implicitWidth: row.implicitWidth + (compact ? 16 : 24)

    Behavior on color {
        ColorAnimation { duration: 180 }
    }

    Row {
        id: row
        anchors.centerIn: parent
        spacing: 6

        Rectangle {
            visible: root.showStatusDot
            anchors.verticalCenter: parent.verticalCenter
            width: 9
            height: 9
            radius: 4.5
            color: root.statusUp ? root.contentColor : "transparent"
            border.width: root.statusUp ? 0 : 1.5
            border.color: root.contentColor
        }

        SvgIcon {
            visible: root.iconName !== ""
            anchors.verticalCenter: parent.verticalCenter
            sourceName: root.iconName
            tintColor: root.contentColor
            iconSize: root.compact ? 14 : 16
        }

        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: root.value
            color: root.contentColor
            font.pixelSize: root.compact ? 11 : 13
            font.weight: Font.Medium
        }
    }

    MouseArea {
        anchors.fill: parent
        enabled: root.clickable
        cursorShape: root.clickable ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.clicked()
        onPressAndHold: root.longClicked()
    }
}
