import QtQuick

Rectangle {
    id: root
    property string currentMode: "TUN"
    property int socksPort: 10808
    property int httpPort: 10809
    property var colors: chumpy.colors
    property var strings: chumpy.strings
    property real surfaceOpacity: 1.0
    property bool slowMotion: false

    signal modeSelected(string mode)

    function rgbaWithOpacity(hex, alpha) {
        var c = Qt.color(hex)
        return Qt.rgba(c.r, c.g, c.b, alpha)
    }

    readonly property var modes: [
        { key: "TUN", label: strings.mode_tun || "TUN", icon: "ic_directions", hint: strings.mode_tun_hint || "" },
        { key: "PROXY", label: strings.mode_proxy || "Proxy", icon: "ic_public", hint: (strings.mode_proxy_hint || "") + " (:" + socksPort + " / :" + httpPort + ")" },
        { key: "MIXED", label: strings.mode_mixed || "Смешанный", icon: "ic_swap_horizontal", hint: (strings.mode_mixed_hint || "") + " (:" + socksPort + " / :" + httpPort + ")" }
    ]

    readonly property int activeIndex: currentMode === "PROXY" ? 1 : (currentMode === "MIXED" ? 2 : 0)

    radius: 24
    color: rgbaWithOpacity(colors.surfaceContainer, surfaceOpacity)
    implicitHeight: col.implicitHeight + 24

    Column {
        id: col
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        Row {
            width: parent.width
            spacing: 8

            Text {
                id: modeTitleLbl
                text: strings.mode_panel_title || "Режим работы"
                color: colors.onSurfaceVariant
                font.pixelSize: 12
                font.weight: Font.Medium
            }

            Item {
                width: Math.max(4, parent.width - modeTitleLbl.implicitWidth - modeKeyLbl.implicitWidth - 16)
                height: 1
            }

            Text {
                id: modeKeyLbl
                text: modes[activeIndex].key
                color: colors.primary
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
        }

        // Expressive segmented pill track with spring-animated active pill.
        Rectangle {
            id: track
            width: parent.width
            height: 44
            radius: 22
            color: rgbaWithOpacity(colors.surfaceContainerHigh, Math.min(1.0, surfaceOpacity + 0.08))

            property real pillWidth: (width - 8) / 3.0

            Rectangle {
                id: activePill
                y: 4
                height: track.height - 8
                width: track.pillWidth
                radius: 18
                color: colors.primary
                x: 4 + root.activeIndex * track.pillWidth

                Behavior on x {
                    NumberAnimation {
                        duration: root.slowMotion ? 500 : 250
                        easing.type: Easing.OutBack
                        easing.overshoot: 0.85
                    }
                }
            }

            Row {
                anchors.fill: parent
                anchors.margins: 4

                Repeater {
                    model: root.modes
                    delegate: Item {
                        required property int index
                        required property var modelData
                        readonly property bool isSel: index === root.activeIndex
                        width: track.pillWidth
                        height: track.height - 8

                        Row {
                            anchors.centerIn: parent
                            width: Math.min(implicitWidth, track.pillWidth - 10)
                            spacing: 5

                            SvgIcon {
                                anchors.verticalCenter: parent.verticalCenter
                                sourceName: modelData.icon
                                tintColor: isSel ? root.colors.onPrimary : root.colors.onSurfaceVariant
                                iconSize: 15
                            }

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                width: Math.min(implicitWidth, track.pillWidth - 32)
                                text: modelData.label
                                color: isSel ? root.colors.onPrimary : root.colors.onSurfaceVariant
                                font.pixelSize: 12
                                font.weight: isSel ? Font.DemiBold : Font.Medium
                                elide: Text.ElideRight
                            }
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.modeSelected(modelData.key)
                        }
                    }
                }
            }
        }

        Text {
            width: parent.width
            text: modes[activeIndex].hint
            color: colors.onSurfaceVariant
            font.pixelSize: 11
            elide: Text.ElideRight
        }
    }
}
