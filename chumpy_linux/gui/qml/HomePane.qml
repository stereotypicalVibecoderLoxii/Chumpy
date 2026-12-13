import QtQuick
import QtQuick.Controls
import "Components"

Item {
    id: root
    property var colors: chumpy.colors
    property var backdropColors: chumpy.backdropColors
    property var strings: chumpy.strings
    property real surfaceOpacity: chumpy.uiSettings.surfaceOpacity || 1.0
    property bool slowMotion: chumpy.uiSettings.slowAnimations || false
    property real bottomReserve: 84

    signal openServersRequested()
    signal openStatsRequested()

    function rgbaWithOpacity(hex, alpha) {
        var c = Qt.color(hex)
        return Qt.rgba(c.r, c.g, c.b, alpha)
    }

    function greetingText() {
        var hr = new Date().getHours()
        if (hr >= 5 && hr <= 11) return strings.greeting_morning || "Доброе утро"
        if (hr >= 12 && hr <= 16) return strings.greeting_afternoon || "Добрый день"
        if (hr >= 17 && hr <= 22) return strings.greeting_evening || "Добрый вечер"
        return strings.greeting_night || "Доброй ночи"
    }

    function stateLabel(st) {
        if (st === "UP") return strings.home_state_up || "Подключено"
        if (st === "CONNECTING") return strings.home_state_connecting || "Подключение…"
        if (st === "DISCONNECTING") return strings.home_state_disconnecting || "Отключение…"
        return strings.home_state_down || "Не подключено"
    }

    readonly property bool isUp: chumpy.tunnelState === "UP"
    readonly property bool isBusy: chumpy.tunnelState === "CONNECTING" || chumpy.tunnelState === "DISCONNECTING"
    readonly property var card: chumpy.activeCard

    Column {
        anchors.fill: parent
        anchors.leftMargin: root.width < 400 ? 16 : 28
        anchors.rightMargin: root.width < 400 ? 16 : 28
        anchors.topMargin: 20
        anchors.bottomMargin: root.bottomReserve + 12
        spacing: 12

        // Bottom-anchored greeting + chips + Mode panel + ServerCard inside scroll area.
        Flickable {
            width: parent.width
            height: parent.height - connectBtn.height - 12
            contentHeight: Math.max(height, contentCol.implicitHeight)
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            Column {
                id: contentCol
                width: parent.width
                anchors.bottom: parent.bottom
                spacing: 12

                Text {
                    text: strings.app_name || "Chumpy"
                    color: backdropColors.primary
                    font.pixelSize: 16
                    font.weight: Font.Medium
                }

                Text {
                    width: parent.width
                    text: greetingText()
                    color: backdropColors.onSurface
                    font.pixelSize: root.width < 390 ? 32 : 40
                    font.weight: Font.Normal
                    wrapMode: Text.WordWrap
                }

                // InfoChips row.
                Flow {
                    width: parent.width
                    spacing: 6

                    InfoChip {
                        value: stateLabel(chumpy.tunnelState)
                        showStatusDot: true
                        statusUp: root.isUp
                        containerColor: rgbaWithOpacity(root.isUp ? colors.secondaryContainer : colors.surfaceContainerLow, root.surfaceOpacity)
                        contentColor: root.isUp ? colors.onSecondaryContainer : colors.onSurfaceVariant
                    }

                    InfoChip {
                        visible: root.card.expired === true
                        value: strings.subscription_expired || "Истекла"
                        containerColor: rgbaWithOpacity(colors.errorContainer, root.surfaceOpacity)
                        contentColor: colors.onErrorContainer
                    }

                    InfoChip {
                        visible: root.isUp
                        value: chumpy.uptimeText
                        iconName: "ic_clock"
                        containerColor: rgbaWithOpacity(colors.surfaceContainerLow, root.surfaceOpacity)
                        contentColor: colors.onSurface
                    }

                    InfoChip {
                        visible: root.isUp
                        readonly property bool slowPing: chumpy.livePingMs >= 200
                        value: chumpy.livePingMs >= 0 ? (chumpy.livePingMs + " ms") : "…"
                        containerColor: rgbaWithOpacity(slowPing ? colors.errorContainer : colors.surfaceContainerLow, root.surfaceOpacity)
                        contentColor: slowPing ? colors.onErrorContainer : colors.onSurface
                        clickable: true
                        onClicked: chumpy.refreshLivePing()
                    }

                    InfoChip {
                        visible: root.isUp && chumpy.recentLossPercent >= 5.0
                        value: (strings.stats_loss_warning || "Потери:") + " " + Math.round(chumpy.recentLossPercent) + "%"
                        iconName: "ic_scan_delete"
                        containerColor: rgbaWithOpacity(colors.errorContainer, root.surfaceOpacity)
                        contentColor: colors.onErrorContainer
                        clickable: true
                        onClicked: root.openStatsRequested()
                    }
                }

                // Happ-style Mode Selector Panel (TUN / Proxy / Mixed) in Chumpy M3 Expressive style.
                ModeSelectorPanel {
                    width: parent.width
                    currentMode: chumpy.tunnelMode
                    socksPort: chumpy.activeSocksPort
                    httpPort: chumpy.activeHttpPort
                    colors: root.colors
                    strings: root.strings
                    surfaceOpacity: root.surfaceOpacity
                    slowMotion: root.slowMotion
                    onModeSelected: function(m) { chumpy.setTunnelMode(m) }
                }

                // Tunnel Error Card.
                Rectangle {
                    visible: chumpy.tunnelError !== ""
                    width: parent.width
                    radius: 22
                    color: rgbaWithOpacity(colors.errorContainer, root.surfaceOpacity)
                    implicitHeight: errCol.implicitHeight + 28

                    Column {
                        id: errCol
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 4

                        Row {
                            spacing: 8
                            SvgIcon {
                                sourceName: "ic_error"
                                tintColor: colors.onErrorContainer
                                iconSize: 18
                            }
                            Text {
                                text: chumpy.tunnelError
                                color: colors.onErrorContainer
                                font.pixelSize: 13
                                font.weight: Font.Medium
                                width: errCol.width - 28
                                wrapMode: Text.WordWrap
                            }
                        }

                        Text {
                            width: errCol.width
                            text: strings.stats_core_logs_hint || "См. Статистика → Логи ядра"
                            color: colors.onErrorContainer
                            opacity: 0.85
                            font.pixelSize: 11
                            elide: Text.ElideRight
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.openStatsRequested()
                            }
                        }
                    }
                }

                // Selected ServerCard.
                Rectangle {
                    visible: root.card.hasProfile === true
                    width: parent.width
                    height: 72
                    radius: 28
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Row {
                        anchors.fill: parent
                        anchors.margins: 16
                        spacing: 14

                        FlagBadge {
                            anchors.verticalCenter: parent.verticalCenter
                            flag: root.card.flag || ""
                            stickers: root.card.stickers || []
                            flagStyle: chumpy.uiSettings.flagStyle || "TWEMOJI"
                            tileColor: colors.secondaryContainer
                            iconTint: colors.onSecondaryContainer
                            outlineColor: colors.surfaceContainer
                        }

                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 88
                            spacing: 2

                            Text {
                                visible: (root.card.subscription || "") !== ""
                                width: parent.width
                                text: (root.card.subscription || "") + " →"
                                color: colors.onSurfaceVariant
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }

                            Text {
                                width: parent.width
                                text: root.card.title || ""
                                color: colors.onSurface
                                font.pixelSize: 16
                                font.weight: Font.Medium
                                elide: Text.ElideRight
                            }
                        }

                        SvgIcon {
                            anchors.verticalCenter: parent.verticalCenter
                            sourceName: "ic_chevron_right"
                            tintColor: colors.onSurfaceVariant
                            iconSize: 20
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.openServersRequested()
                    }
                }
            }
        }

        // Signature Chumpy Wavy Connect Button.
        Rectangle {
            id: connectBtn
            width: parent.width
            height: 64
            radius: 32
            color: rgbaWithOpacity(root.isUp ? colors.primary : colors.secondaryContainer, root.surfaceOpacity)

            Behavior on color { ColorAnimation { duration: 220 } }

            WavyConnectBar {
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: 24
                anchors.rightMargin: 24
                height: 22
                tunnelState: chumpy.tunnelState
                waveColor: root.isUp ? colors.onPrimary : colors.onSecondaryContainer
                trackColor: {
                    var c = Qt.color(root.isUp ? colors.onPrimary : colors.onSecondaryContainer)
                    return Qt.rgba(c.r, c.g, c.b, 0.30)
                }
                slowMotion: root.slowMotion
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    if (!root.isBusy) chumpy.toggleConnection()
                }
            }
        }
    }
}
