import QtQuick
import QtQuick.Controls
import "Components"

Popup {
    id: root
    modal: true
    anchors.centerIn: parent
    width: Math.min(640, parent ? parent.width - 32 : 580)
    height: Math.min(680, parent ? parent.height - 40 : 620)

    property var colors: chumpy.colors
    property var strings: chumpy.strings
    property string searchQuery: ""
    property string filterMode: "ALL" // ALL | SELECTED | RUNNING

    readonly property var filteredApps: {
        var list = chumpy.splitAppsModel || []
        var q = root.searchQuery.trim().toLowerCase()
        var out = []
        for (var i = 0; i < list.length; i++) {
            var item = list[i]
            if (root.filterMode === "SELECTED" && !item.bypassVpn) continue
            if (root.filterMode === "RUNNING" && !item.running) continue
            if (q) {
                var hay = ((item.title || "") + " " + (item.process || "")).toLowerCase()
                if (hay.indexOf(q) < 0) continue
            }
            out.push(item)
        }
        return out
    }

    onOpened: {
        searchField.text = ""
        searchQuery = ""
        chumpy.refreshSplitApps()
    }

    background: Rectangle {
        radius: 28
        color: colors.surfaceContainerHigh
        border.width: 1
        border.color: colors.outlineVariant
    }

    Column {
        id: dlgCol
        anchors.fill: parent
        anchors.margins: 18
        spacing: 10

        Row {
            width: parent.width
            spacing: 8

            Column {
                width: parent.width - refreshBtn.width - closeBtn.width - 16
                spacing: 2
                Text {
                    text: strings.split_apps_title || "Программы без VPN и с Zapret"
                    color: colors.onSurface
                    font.pixelSize: 18
                    font.weight: Font.Medium
                    elide: Text.ElideRight
                    width: parent.width
                }
                Text {
                    text: strings.split_apps_subtitle || ""
                    color: colors.onSurfaceVariant
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                    width: parent.width
                }
            }

            Rectangle {
                id: refreshBtn
                width: 34; height: 34; radius: 17
                color: colors.secondaryContainer
                SvgIcon { anchors.centerIn: parent; sourceName: "ic_renew"; tintColor: colors.onSecondaryContainer; iconSize: 18 }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: chumpy.refreshSplitApps() }
            }

            Rectangle {
                id: closeBtn
                width: 34; height: 34; radius: 17
                color: colors.surfaceContainerHighest
                SvgIcon { anchors.centerIn: parent; sourceName: "ic_close"; tintColor: colors.onSurfaceVariant; iconSize: 18 }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.close() }
            }
        }

        // Active tunnel reconnect hint banner.
        Rectangle {
            visible: chumpy.tunnelState === "UP"
            width: parent.width
            height: 40
            radius: 14
            color: colors.secondaryContainer

            Row {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 8
                spacing: 8

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: strings.split_apps_reconnect_note || "Переподключите туннель для применения правил"
                    color: colors.onSecondaryContainer
                    font.pixelSize: 12
                    elide: Text.ElideRight
                    width: parent.width - recChip.width - 8
                }

                InfoChip {
                    id: recChip
                    anchors.verticalCenter: parent.verticalCenter
                    value: strings.split_apps_reconnect_btn || "Переподключить"
                    compact: true
                    containerColor: colors.primary
                    contentColor: colors.onPrimary
                    clickable: true
                    onClicked: chumpy.connectTunnel()
                }
            }
        }

        M3TextField {
            id: searchField
            width: parent.width
            colors: root.colors
            placeholderText: strings.split_apps_search || "Поиск программы или процесса…"
            onTextChanged: root.searchQuery = text
        }

        // Manual process entry + Filter chips.
        Row {
            width: parent.width
            spacing: 8

            M3TextField {
                id: manualField
                width: parent.width - addManualBtn.width - 8
                colors: root.colors
                placeholderText: strings.split_apps_manual || "Имя процесса вручную…"
                Keys.onReturnPressed: addManualBtn.triggerAdd()
            }

            M3Button {
                id: addManualBtn
                colors: root.colors
                tonal: true
                text: strings.split_apps_add || "Добавить"
                function triggerAdd() {
                    var v = manualField.text.trim()
                    if (!v) return
                    chumpy.addManualSplitApp(v, false)
                    manualField.text = ""
                }
                onClicked: triggerAdd()
            }
        }

        Row {
            width: parent.width
            spacing: 6

            Repeater {
                model: [
                    { key: "ALL", label: strings.split_apps_all || "Все" },
                    { key: "SELECTED", label: strings.split_apps_selected || "Выбранные" },
                    { key: "RUNNING", label: strings.split_apps_running || "Запущенные" }
                ]
                delegate: InfoChip {
                    required property var modelData
                    readonly property bool active: root.filterMode === modelData.key
                    value: modelData.label
                    compact: true
                    containerColor: active ? colors.primary : colors.secondaryContainer
                    contentColor: active ? colors.onPrimary : colors.onSecondaryContainer
                    clickable: true
                    onClicked: root.filterMode = modelData.key
                }
            }
        }

        Item {
            width: parent.width
            height: Math.max(110, dlgCol.height - y)

            ListView {
                id: appsList
                anchors.fill: parent
                clip: true
                spacing: 6
                model: root.filteredApps

                delegate: Rectangle {
                    required property var modelData
                    width: appsList.width
                    height: 58
                    radius: 16
                    color: modelData.bypassVpn ? colors.surfaceContainerHighest : colors.surfaceContainer

                    Row {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 10
                        spacing: 8

                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - controlsRow.width - 8
                            spacing: 2

                            Row {
                                width: parent.width
                                spacing: 6
                                Text {
                                    text: modelData.title || modelData.process
                                    color: colors.onSurface
                                    font.pixelSize: 13
                                    font.weight: Font.Medium
                                    elide: Text.ElideRight
                                    width: Math.max(0, Math.min(implicitWidth, parent.width - (runDot.visible ? runDot.width + 6 : 0)))
                                }
                                Rectangle {
                                    id: runDot
                                    visible: modelData.running === true
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: runTxt.implicitWidth + 10
                                    height: 18
                                    radius: 9
                                    color: colors.primaryContainer
                                    Text {
                                        id: runTxt
                                        anchors.centerIn: parent
                                        text: strings.split_apps_running_badge || "активна"
                                        color: colors.onPrimaryContainer
                                        font.pixelSize: 10
                                        font.weight: Font.Medium
                                    }
                                }
                            }

                            Text {
                                text: modelData.process || ""
                                color: colors.onSurfaceVariant
                                font.pixelSize: 11
                                elide: Text.ElideRight
                                width: parent.width
                            }
                        }

                        Row {
                            id: controlsRow
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 6

                            // Toggle 1: Disable VPN for this app.
                            Rectangle {
                                width: bypassLbl.implicitWidth + 18
                                height: 30
                                radius: 15
                                color: modelData.bypassVpn ? colors.primary : colors.secondaryContainer
                                Text {
                                    id: bypassLbl
                                    anchors.centerIn: parent
                                    text: strings.split_apps_bypass_btn || "Без VPN"
                                    color: modelData.bypassVpn ? colors.onPrimary : colors.onSecondaryContainer
                                    font.pixelSize: 12
                                    font.weight: Font.Medium
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        var nextBypass = !modelData.bypassVpn
                                        chumpy.setAppSplitMode(
                                            modelData.process,
                                            modelData.aliases || [],
                                            nextBypass,
                                            nextBypass ? (modelData.useZapret === true) : false
                                        )
                                    }
                                }
                            }

                            // Toggle 2: Revealed once VPN is disabled for this app — route direct traffic via Zapret.
                            Rectangle {
                                visible: modelData.bypassVpn === true
                                width: zapretLbl.implicitWidth + 18
                                height: 30
                                radius: 15
                                color: modelData.useZapret ? colors.tertiary : colors.surfaceContainerLow
                                border.width: modelData.useZapret ? 0 : 1
                                border.color: colors.outlineVariant
                                Text {
                                    id: zapretLbl
                                    anchors.centerIn: parent
                                    text: (modelData.useZapret ? "✓ " : "+ ") + (strings.split_apps_zapret_btn || "Zapret")
                                    color: modelData.useZapret ? colors.onTertiary : colors.onSurface
                                    font.pixelSize: 12
                                    font.weight: Font.Medium
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: chumpy.setAppSplitMode(
                                        modelData.process,
                                        modelData.aliases || [],
                                        true,
                                        !modelData.useZapret
                                    )
                                }
                            }
                        }
                    }
                }
            }

            Text {
                visible: appsList.count === 0
                anchors.centerIn: parent
                text: strings.split_apps_empty || "Ничего не найдено"
                color: colors.onSurfaceVariant
                font.pixelSize: 13
            }
        }
    }
}
