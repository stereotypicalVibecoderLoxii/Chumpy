import QtQuick
import QtQuick.Effects

Item {
    id: root
    property int selectedTab: 0         // 0=Home, 1=Servers, 2=Stats
    property bool settingsOpen: false
    property int selectedCategory: 0    // 0=Interface, 1=Connection, 2=About
    property bool showServersTab: true
    property bool classicBar: false
    property bool frostedBlur: true
    property real blurIntensity: 0.60
    property real surfaceOpacity: 1.0
    property bool slowMotion: false
    property var colors: chumpy.colors
    property var strings: chumpy.strings
    property Item backdropSource: null

    signal tabSelected(int tabIndex)
    signal settingsToggled(bool open)
    signal categorySelected(int catIndex)

    implicitHeight: classicBar ? 68 : 76

    function pillTint(hexColor) {
        var c = Qt.color(hexColor)
        var alpha = frostedBlur ? (0.45 + 0.42 * blurIntensity) : surfaceOpacity
        return Qt.rgba(c.r, c.g, c.b, Math.min(1.0, Math.max(0.3, alpha)))
    }

    component FrostedGlass: Item {
        id: fg
        property Item targetItem: null
        property real cornerRadius: 29
        anchors.fill: parent
        visible: root.frostedBlur && root.backdropSource !== null && root.backdropSource.visible && targetItem !== null

        ShaderEffectSource {
            id: bgSrc
            sourceItem: root.backdropSource
            sourceRect: {
                if (!fg.visible || !fg.targetItem || !root.backdropSource) return Qt.rect(0, 0, 1, 1)
                var pos = fg.targetItem.mapToItem(root.backdropSource, 0, 0)
                return Qt.rect(pos.x, pos.y, fg.width, fg.height)
            }
            live: true
            visible: false
        }

        Rectangle {
            id: roundMask
            anchors.fill: parent
            radius: fg.cornerRadius
            layer.enabled: true
            visible: false
        }

        MultiEffect {
            anchors.fill: parent
            source: bgSrc
            blurEnabled: true
            blur: Math.min(1.0, 0.30 + root.blurIntensity * 0.55)
            blurMax: 32
            maskEnabled: true
            maskSource: roundMask
        }
    }

    readonly property var visibleMainTabs: showServersTab ? [
        { tab: 0, icon: "ic_home", fillIcon: "ic_home_fill", label: strings.nav_home || "Главная" },
        { tab: 1, icon: "ic_servers", fillIcon: "ic_servers", label: strings.nav_servers || "Серверы" },
        { tab: 2, icon: "ic_stats", fillIcon: "ic_stats", label: strings.nav_stats || "Статистика" }
    ] : [
        { tab: 0, icon: "ic_home", fillIcon: "ic_home_fill", label: strings.nav_home || "Главная" },
        { tab: 2, icon: "ic_stats", fillIcon: "ic_stats", label: strings.nav_stats || "Статистика" }
    ]

    function isMainTabSelected(tabId) {
        if (!showServersTab && tabId === 0) return root.selectedTab <= 1
        return tabId === root.selectedTab
    }

    readonly property int classicSlotCount: root.settingsOpen ? 4 : (visibleMainTabs.length + 1)

    readonly property var settingsCats: [
        { icon: "ic_appearance", fillIcon: "ic_appearance_fill", label: strings.settings_interface || "Интерфейс" },
        { icon: "ic_tune", fillIcon: "ic_tune", label: strings.settings_connection || "Подключение" },
        { icon: "ic_info", fillIcon: "ic_info_fill", label: strings.settings_about || "О приложении" }
    ]

    // Classic full-width MD3 navigation bar.
    Rectangle {
        id: classicRect
        visible: root.classicBar
        anchors.fill: parent
        color: root.pillTint(root.colors.surfaceContainer)

        FrostedGlass { targetItem: classicRect; cornerRadius: 0 }

        Rectangle {
            anchors.top: parent.top
            width: parent.width
            height: 1
            color: Qt.rgba(1, 1, 1, 0.08)
        }

        Row {
            anchors.fill: parent
            anchors.leftMargin: 8
            anchors.rightMargin: 8

            Repeater {
                model: root.settingsOpen ? root.settingsCats : root.visibleMainTabs
                delegate: Item {
                    required property int index
                    required property var modelData
                    readonly property bool isSel: root.settingsOpen ? (index === root.selectedCategory) : root.isMainTabSelected(modelData.tab)
                    width: parent.width / root.classicSlotCount
                    height: parent.height

                    Column {
                        anchors.centerIn: parent
                        spacing: 3

                        Rectangle {
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: 56
                            height: 28
                            radius: 14
                            color: isSel ? root.colors.secondaryContainer : "transparent"

                            SvgIcon {
                                anchors.centerIn: parent
                                sourceName: isSel ? modelData.fillIcon : modelData.icon
                                tintColor: isSel ? root.colors.onSecondaryContainer : root.colors.onSurfaceVariant
                                iconSize: 20
                            }
                        }

                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: parent.parent.width - 8
                            text: modelData.label
                            color: isSel ? root.colors.onSurface : root.colors.onSurfaceVariant
                            font.pixelSize: 11
                            font.weight: isSel ? Font.DemiBold : Font.Normal
                            horizontalAlignment: Text.AlignHCenter
                            elide: Text.ElideRight
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            if (root.settingsOpen) root.categorySelected(index)
                            else root.tabSelected(modelData.tab)
                        }
                    }
                }
            }

            // Last slot: Settings or Back.
            Item {
                width: parent.width / root.classicSlotCount
                height: parent.height

                Column {
                    anchors.centerIn: parent
                    spacing: 3

                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: 56
                        height: 28
                        radius: 14
                        color: root.settingsOpen ? root.colors.primaryContainer : "transparent"

                        SvgIcon {
                            anchors.centerIn: parent
                            sourceName: root.settingsOpen ? "ic_arrow_back" : "ic_settings"
                            tintColor: root.settingsOpen ? root.colors.onPrimaryContainer : root.colors.onSurfaceVariant
                            iconSize: 20
                        }
                    }

                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: parent.parent.width - 8
                        text: root.settingsOpen ? (root.strings.nav_back || "Назад") : (root.strings.nav_settings || "Настройки")
                        color: root.colors.onSurfaceVariant
                        font.pixelSize: 11
                        horizontalAlignment: Text.AlignHCenter
                        elide: Text.ElideRight
                    }
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.settingsToggled(!root.settingsOpen)
                }
            }
        }
    }

    // Signature Chumpy Floating Morphing Pills!
    Row {
        visible: !root.classicBar
        anchors.centerIn: parent
        spacing: 10

        // Left pill: Tab switcher (collapses to round Back button in Settings).
            Rectangle {
                id: leftPill
                height: 58
                width: root.settingsOpen ? 58 : Math.min(340, Math.max(246, root.width - 88))
                radius: 29
                color: "transparent"
                clip: true

                FrostedGlass { targetItem: leftPill; cornerRadius: 29 }

                Rectangle {
                    anchors.fill: parent
                    radius: 29
                    color: root.pillTint(root.colors.surfaceContainerHigh)
                    border.width: root.frostedBlur ? 1 : 0
                    border.color: Qt.rgba(1, 1, 1, 0.14)
                }

            Behavior on width {
                NumberAnimation {
                    duration: root.slowMotion ? 520 : 280
                    easing.type: Easing.OutBack
                    easing.overshoot: 0.65
                }
            }

            // Back icon when settingsOpen.
            Item {
                anchors.fill: parent
                opacity: root.settingsOpen ? 1.0 : 0.0
                visible: opacity > 0.01

                Behavior on opacity { NumberAnimation { duration: 150 } }

                SvgIcon {
                    anchors.centerIn: parent
                    sourceName: "ic_arrow_back"
                    tintColor: root.colors.onSurface
                    iconSize: 22
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.settingsToggled(false)
                }
            }

            // Main Tabs when !settingsOpen.
            Row {
                anchors.fill: parent
                anchors.margins: 5
                opacity: root.settingsOpen ? 0.0 : 1.0
                visible: opacity > 0.01

                Behavior on opacity { NumberAnimation { duration: 150 } }

                Repeater {
                    model: root.visibleMainTabs
                    delegate: Item {
                        required property int index
                        required property var modelData
                        readonly property int tabCount: Math.max(1, root.visibleMainTabs.length)
                        readonly property bool isSel: root.isMainTabSelected(modelData.tab)
                        width: (leftPill.width - 10) / tabCount
                        height: leftPill.height - 10

                        Rectangle {
                            anchors.fill: parent
                            radius: 24
                            color: isSel ? root.colors.secondaryContainer : "transparent"
                            Behavior on color { ColorAnimation { duration: 180 } }
                        }

                        Row {
                            anchors.centerIn: parent
                            spacing: 5

                            SvgIcon {
                                anchors.verticalCenter: parent.verticalCenter
                                sourceName: isSel ? modelData.fillIcon : modelData.icon
                                tintColor: isSel ? root.colors.onSecondaryContainer : root.colors.onSurfaceVariant
                                iconSize: 19
                            }

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                visible: leftPill.width >= 260
                                width: Math.min(implicitWidth, Math.max(20, (leftPill.width - 10) / tabCount - 30))
                                text: modelData.label
                                color: isSel ? root.colors.onSecondaryContainer : root.colors.onSurfaceVariant
                                font.pixelSize: 12
                                font.weight: isSel ? Font.DemiBold : Font.Medium
                                elide: Text.ElideRight
                            }
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.tabSelected(modelData.tab)
                        }
                    }
                }
            }
        }

        // Right pill: Settings button (expands into 3-category pill when settingsOpen).
        Rectangle {
            id: rightPill
            height: 58
            width: root.settingsOpen ? Math.min(340, Math.max(246, root.width - 88)) : 58
            radius: 29
            color: "transparent"
            clip: true

            FrostedGlass { targetItem: rightPill; cornerRadius: 29 }

            Rectangle {
                anchors.fill: parent
                radius: 29
                color: root.pillTint(root.colors.surfaceContainerHigh)
                border.width: root.frostedBlur ? 1 : 0
                border.color: Qt.rgba(1, 1, 1, 0.14)
            }

            Behavior on width {
                NumberAnimation {
                    duration: root.slowMotion ? 520 : 280
                    easing.type: Easing.OutBack
                    easing.overshoot: 0.65
                }
            }

            // Gear icon when closed.
            Item {
                anchors.fill: parent
                opacity: root.settingsOpen ? 0.0 : 1.0
                visible: opacity > 0.01

                Behavior on opacity { NumberAnimation { duration: 150 } }

                SvgIcon {
                    anchors.centerIn: parent
                    sourceName: "ic_settings"
                    tintColor: root.colors.onSurface
                    iconSize: 22
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.settingsToggled(true)
                }
            }

            // 3 Settings Categories when open.
            Row {
                anchors.fill: parent
                anchors.margins: 5
                opacity: root.settingsOpen ? 1.0 : 0.0
                visible: opacity > 0.01

                Behavior on opacity { NumberAnimation { duration: 150 } }

                Repeater {
                    model: root.settingsCats
                    delegate: Item {
                        required property int index
                        required property var modelData
                        readonly property bool isSel: index === root.selectedCategory
                        width: (rightPill.width - 10) / 3.0
                        height: rightPill.height - 10

                        Rectangle {
                            anchors.fill: parent
                            radius: 24
                            color: isSel ? root.colors.secondaryContainer : "transparent"
                            Behavior on color { ColorAnimation { duration: 180 } }
                        }

                        Row {
                            anchors.centerIn: parent
                            spacing: 5

                            SvgIcon {
                                anchors.verticalCenter: parent.verticalCenter
                                sourceName: isSel ? modelData.fillIcon : modelData.icon
                                tintColor: isSel ? root.colors.onSecondaryContainer : root.colors.onSurfaceVariant
                                iconSize: 18
                            }

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                visible: rightPill.width >= 260
                                width: Math.min(implicitWidth, Math.max(20, (rightPill.width - 10) / 3.0 - 29))
                                text: modelData.label
                                color: isSel ? root.colors.onSecondaryContainer : root.colors.onSurfaceVariant
                                font.pixelSize: 11
                                font.weight: isSel ? Font.DemiBold : Font.Medium
                                elide: Text.ElideRight
                            }
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.categorySelected(index)
                        }
                    }
                }
            }
        }
    }
}
