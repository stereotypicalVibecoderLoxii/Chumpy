import QtQuick

Item {
    id: root
    property string flag: ""
    property var stickers: []
    property string flagStyle: "TWEMOJI"
    property color tileColor: "#E8DEF8"
    property color iconTint: "#1D192B"
    property color outlineColor: "#F3EDF7"
    property int tileSize: 40

    width: tileSize
    height: tileSize
    implicitWidth: tileSize
    implicitHeight: tileSize

    Rectangle {
        id: tile
        width: root.tileSize
        height: root.tileSize
        radius: 12
        color: root.tileColor

        Text {
            anchors.centerIn: parent
            visible: root.flag !== "" && root.flagStyle !== "GLOBE"
            text: root.flag
            font.pixelSize: Math.round(root.tileSize * 0.54)
            font.family: root.flagStyle === "TWEMOJI" ? "Twemoji" : ""
        }

        SvgIcon {
            anchors.centerIn: parent
            visible: root.flag === "" || root.flagStyle === "GLOBE"
            sourceName: "ic_public"
            tintColor: root.iconTint
            iconSize: Math.round(root.tileSize * 0.58)
        }
    }

    // Leading emoji stickers riding top-right / bottom-left tile corners.
    Repeater {
        model: root.stickers ? root.stickers.slice(0, 2) : []
        delegate: Rectangle {
            required property int index
            required property string modelData
            width: 18
            height: 18
            radius: 9
            color: root.outlineColor
            x: index === 0 ? (root.tileSize - 13) : -4
            y: index === 0 ? -4 : (root.tileSize - 13)

            Text {
                anchors.centerIn: parent
                text: modelData
                font.pixelSize: 11
                font.family: root.flagStyle === "TWEMOJI" ? "Twemoji" : ""
            }
        }
    }
}
