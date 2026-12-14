import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import "Components"

Flickable {
    id: root
    property int category: 0    // 0=Interface, 1=Connection, 2=About
    property var colors: chumpy.colors
    property var backdropColors: chumpy.backdropColors
    property var strings: chumpy.strings
    property real surfaceOpacity: chumpy.uiSettings.surfaceOpacity || 1.0
    property bool slowMotion: chumpy.uiSettings.slowAnimations || false
    property real bottomReserve: 84

    signal openWallpaperDialog()
    signal openCustomRoutingDialog()
    signal openSplitAppsDialog()

    readonly property var ui: chumpy.uiSettings
    readonly property var conn: chumpy.connSettings
    property bool spoofExpanded: false

    function hasOverlayOpen() {
        return customColorPopup.opened
    }

    function closeTopOverlay() {
        if (customColorPopup.opened) {
            customColorPopup.close()
            return true
        }
        return false
    }

    contentHeight: mainCol.implicitHeight + bottomReserve + 40
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    function rgbaWithOpacity(hex, alpha) {
        var c = Qt.color(hex)
        return Qt.rgba(c.r, c.g, c.b, alpha)
    }

    FileDialog {
        id: fontImportDlg
        title: strings.settings_fonts || "Import Font"
        nameFilters: ["Fonts (*.ttf *.otf)"]
        onAccepted: chumpy.importFont(selectedFile.toString())
    }

    // Custom Hex color picker popup.
    Popup {
        id: customColorPopup
        anchors.centerIn: parent
        width: Math.min(290, parent ? parent.width - 24 : 290)
        modal: true
        onOpened: hexField.text = ui.customAccentHex || "#6FACED"
        background: Rectangle {
            radius: 26
            color: colors.surfaceContainerHigh
            border.width: 1
            border.color: colors.outlineVariant
        }
        Column {
            width: parent.width
            padding: 16
            spacing: 12
            Text {
                text: strings.settings_accent_custom || "Свой цвет"
                color: colors.onSurface
                font.pixelSize: 16
                font.weight: Font.Medium
            }
            Row {
                spacing: 10
                Rectangle {
                    width: 40
                    height: 40
                    radius: 20
                    color: {
                        var raw = "#" + hexField.text.replace("#", "").trim()
                        return /^#[0-9A-Fa-f]{6}$/.test(raw) ? raw : (ui.customAccentHex || "#6FACED")
                    }
                    border.width: 1
                    border.color: colors.outline
                }
                M3TextField {
                    id: hexField
                    width: Math.max(120, parent.parent.width - 82)
                    colors: root.colors
                    placeholderText: "#6FACED"
                }
            }
            Row {
                anchors.right: parent.right
                spacing: 8
                M3Button {
                    colors: root.colors
                    tonal: true
                    text: strings.cancel || "Отмена"
                    onClicked: customColorPopup.close()
                }
                M3Button {
                    colors: root.colors
                    text: strings.save || "Сохранить"
                    onClicked: {
                        chumpy.setCustomAccentHex(hexField.text)
                        customColorPopup.close()
                    }
                }
            }
        }
    }

    // Inline helper component builders via Loader/Repeater style.
    component ToggleCardRow: Rectangle {
        property string titleText: ""
        property string hintText: ""
        property string iconName: ""
        property bool checked: false
        property bool isFirst: true
        property bool isLast: true
        signal toggled(bool nextVal)

        width: mainCol.width
        implicitHeight: rowInner.implicitHeight + 24
        color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
        topLeftRadius: isFirst ? 24 : 4
        topRightRadius: isFirst ? 24 : 4
        bottomLeftRadius: isLast ? 24 : 4
        bottomRightRadius: isLast ? 24 : 4

        Row {
            id: rowInner
            anchors.fill: parent
            anchors.margins: 14
            spacing: 12

            SvgIcon {
                visible: iconName !== ""
                anchors.verticalCenter: parent.verticalCenter
                sourceName: iconName
                tintColor: colors.onSurfaceVariant
                iconSize: 22
            }

            Column {
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width - swPill.width - (iconName !== "" ? 46 : 14)
                spacing: 2

                Text {
                    width: parent.width
                    text: titleText
                    color: colors.onSurface
                    font.pixelSize: 15
                    wrapMode: Text.WordWrap
                }
                Text {
                    visible: hintText !== ""
                    width: parent.width
                    text: hintText
                    color: colors.onSurfaceVariant
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
            }

            Rectangle {
                id: swPill
                anchors.verticalCenter: parent.verticalCenter
                width: 48
                height: 28
                radius: 14
                color: checked ? colors.primary : colors.surfaceContainerHighest
                border.width: checked ? 0 : 1.5
                border.color: colors.outline

                Behavior on color { ColorAnimation { duration: 160 } }

                Rectangle {
                    width: checked ? 20 : 16
                    height: checked ? 20 : 16
                    radius: width / 2
                    anchors.verticalCenter: parent.verticalCenter
                    x: checked ? 24 : 5
                    color: checked ? colors.onPrimary : colors.outline
                    Behavior on x { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                }
            }
        }

        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: toggled(!checked)
        }
    }

    Column {
        id: mainCol
        width: root.width - (root.width < 400 ? 32 : 48)
        anchors.horizontalCenter: parent.horizontalCenter
        topPadding: 20
        spacing: 14

        // ============================================================ 0: INTERFACE
        Column {
            visible: root.category === 0
            width: parent.width
            spacing: 12

            // Group 1: Theme + Accent swatches.
            Column {
                width: parent.width
                spacing: 2

                Rectangle {
                    width: parent.width
                    height: 76
                    topLeftRadius: 24; topRightRadius: 24
                    bottomLeftRadius: 4; bottomRightRadius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Row {
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 10

                        readonly property int btnSize: mainCol.width < 340 ? 36 : 44
                        readonly property int rowW: btnSize * 4 + 18

                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.max(40, parent.width - parent.rowW - 10)
                            Text {
                                width: parent.width
                                text: strings.settings_colors || "Цвета"
                                color: colors.onSurface
                                font.pixelSize: 15
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                readonly property var themeNames: ({
                                    "SYSTEM": strings.settings_theme_system || "Авто",
                                    "LIGHT": strings.settings_theme_light || "Светлая",
                                    "DARK": strings.settings_theme_dark || "Тёмная",
                                    "AMOLED": strings.settings_theme_amoled || "AMOLED"
                                })
                                text: themeNames[ui.themeMode] || ui.themeMode
                                color: colors.onSurfaceVariant
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }
                        }

                        Row {
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 6
                            Repeater {
                                model: [
                                    { key: "SYSTEM", icon: "ic_brightness_auto" },
                                    { key: "LIGHT", icon: "ic_light_mode" },
                                    { key: "DARK", icon: "ic_dark_mode" },
                                    { key: "AMOLED", icon: "ic_contrast" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: ui.themeMode === modelData.key
                                    width: mainCol.width < 340 ? 36 : 44
                                    height: width
                                    radius: 14
                                    color: sel ? colors.primary : colors.secondaryContainer

                                    SvgIcon {
                                        anchors.centerIn: parent
                                        sourceName: modelData.icon
                                        tintColor: sel ? colors.onPrimary : colors.onSecondaryContainer
                                        iconSize: 20
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: chumpy.updateUiSetting("themeMode", modelData.key)
                                    }
                                }
                            }
                        }
                    }
                }

                // Accent swatches horizontal strip.
                Rectangle {
                    width: parent.width
                    height: 82
                    topLeftRadius: 4; topRightRadius: 4
                    bottomLeftRadius: 24; bottomRightRadius: 24
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Flickable {
                        anchors.fill: parent
                        anchors.margins: 12
                        contentWidth: swatchRow.implicitWidth
                        clip: true

                        Row {
                            id: swatchRow
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 10

                            Repeater {
                                model: [
                                    { key: "SKY", color: "#6FACED" },
                                    { key: "BLUE", color: "#4A7CE6" },
                                    { key: "INDIGO", color: "#5C5CE6" },
                                    { key: "VIOLET", color: "#A259E6" },
                                    { key: "RED", color: "#E64A45" },
                                    { key: "ORANGE", color: "#E68A3E" },
                                    { key: "YELLOW", color: "#D9B93B" },
                                    { key: "GREEN", color: "#45B870" },
                                    { key: "MONO", color: "#888888" },
                                    { key: "RAINBOW", color: "#FF66CC" },
                                    { key: "CUSTOM", color: ui.customAccentHex || "#6FACED" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: ui.accent === modelData.key
                                    width: 46; height: 46; radius: 23
                                    color: modelData.color
                                    border.width: sel ? 3 : 0
                                    border.color: colors.onSurface

                                    SvgIcon {
                                        visible: modelData.key === "CUSTOM"
                                        anchors.centerIn: parent
                                        sourceName: "ic_format_paint"
                                        tintColor: "#FFFFFF"
                                        iconSize: 18
                                    }
                                    SvgIcon {
                                        visible: sel && modelData.key !== "CUSTOM"
                                        anchors.centerIn: parent
                                        sourceName: "ic_check"
                                        tintColor: "#FFFFFF"
                                        iconSize: 20
                                    }

                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: {
                                            if (modelData.key === "CUSTOM") customColorPopup.open()
                                            else chumpy.updateUiSetting("accent", modelData.key)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Group 2: Wallpapers.
            Rectangle {
                width: parent.width
                height: 70
                radius: 24
                color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                Row {
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 12

                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 70
                        Text {
                            text: strings.settings_wallpapers || "Обои"
                            color: colors.onSurface
                            font.pixelSize: 15
                        }
                        Text {
                            text: strings.settings_wallpapers_hint || ""
                            color: colors.onSurfaceVariant
                            font.pixelSize: 12
                            elide: Text.ElideRight
                            width: parent.width
                        }
                    }

                    Rectangle {
                        width: 44; height: 44; radius: 14
                        color: colors.secondaryContainer
                        anchors.verticalCenter: parent.verticalCenter
                        SvgIcon {
                            anchors.centerIn: parent
                            sourceName: "ic_wallpaper"
                            tintColor: colors.onSecondaryContainer
                            iconSize: 22
                        }
                    }
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.openWallpaperDialog()
                }
            }

            // Group 3: Fonts + Flags + Stickers.
            Column {
                width: parent.width
                spacing: 2

                // Fonts picker row.
                Rectangle {
                    width: parent.width
                    implicitHeight: fontsWrapCol.implicitHeight + 24
                    topLeftRadius: 24; topRightRadius: 24
                    bottomLeftRadius: 4; bottomRightRadius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Column {
                        id: fontsWrapCol
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 6

                        Row {
                            width: parent.width
                            spacing: 10

                            Flickable {
                                width: parent.width - 54
                                height: 48
                                contentWidth: fontRow.implicitWidth
                                clip: true
                                anchors.verticalCenter: parent.verticalCenter

                                Row {
                                    id: fontRow
                                    spacing: 8
                                    Repeater {
                                        model: chumpy.fontsModel
                                        delegate: Rectangle {
                                            required property var modelData
                                            readonly property bool sel: ui.fontId === modelData.id
                                            height: 46
                                            width: Math.max(74, fTxt.implicitWidth + 24)
                                            radius: 14
                                            color: sel ? colors.primary : colors.secondaryContainer

                                            Text {
                                                id: fTxt
                                                anchors.centerIn: parent
                                                text: modelData.name
                                                color: sel ? colors.onPrimary : colors.onSecondaryContainer
                                                font.pixelSize: 13
                                                font.family: modelData.family
                                            }
                                            MouseArea {
                                                anchors.fill: parent
                                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: function(m) {
                                                    if (m.button === Qt.RightButton && modelData.removable) {
                                                        chumpy.deleteFont(modelData.id)
                                                    } else {
                                                        chumpy.updateUiSetting("fontId", modelData.id)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            Rectangle {
                                width: 44; height: 46; radius: 14
                                color: colors.secondaryContainer
                                anchors.verticalCenter: parent.verticalCenter
                                SvgIcon {
                                    anchors.centerIn: parent
                                    sourceName: "ic_add"
                                    tintColor: colors.onSecondaryContainer
                                    iconSize: 22
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: fontImportDlg.open()
                                }
                            }
                        }

                        Text {
                            visible: chumpy.fontsModel.length > 2
                            text: strings.custom_font_delete_hint || "ПКМ по шрифту — удалить"
                            color: colors.onSurfaceVariant
                            font.pixelSize: 11
                        }
                    }
                }

                // Flag style row.
                Rectangle {
                    width: parent.width
                    height: 70
                    radius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Row {
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 8

                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.max(40, parent.width - 158)
                            Text {
                                width: parent.width
                                text: strings.settings_flag_style || "Стиль флагов"
                                color: colors.onSurface
                                font.pixelSize: 15
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                readonly property var flagNames: ({
                                    "SYSTEM": strings.settings_flag_system || "Системные",
                                    "TWEMOJI": strings.settings_flag_twemoji || "Twemoji",
                                    "GLOBE": strings.settings_flag_globe || "Глобус"
                                })
                                text: flagNames[ui.flagStyle] || ui.flagStyle
                                color: colors.onSurfaceVariant
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }
                        }

                        Row {
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 6
                            Repeater {
                                model: [
                                    { key: "SYSTEM", label: "🇯🇵", fam: "" },
                                    { key: "TWEMOJI", label: "🇯🇵", fam: "Twemoji" },
                                    { key: "GLOBE", label: "🌐", fam: "" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: ui.flagStyle === modelData.key
                                    width: 46; height: 44; radius: 14
                                    color: sel ? colors.primary : colors.secondaryContainer
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.label
                                        font.pixelSize: 20
                                        font.family: modelData.fam
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: chumpy.updateUiSetting("flagStyle", modelData.key)
                                    }
                                }
                            }
                        }
                    }
                }

                ToggleCardRow {
                    isFirst: false; isLast: true
                    iconName: "ic_sticker"
                    titleText: strings.settings_emoji_stickers || "Эмодзи как стикеры"
                    hintText: strings.settings_emoji_stickers_hint || ""
                    checked: ui.emojiStickers === true
                    onToggled: function(v) { chumpy.updateUiSetting("emojiStickers", v) }
                }
            }

            // Group 4: Wayland / Tiling Layout & Navbar options.
            Column {
                width: parent.width
                spacing: 2

                ToggleCardRow {
                    isFirst: true; isLast: false
                    iconName: "ic_bottom_navigation"
                    titleText: strings.settings_classic_navbar || "Классическая панель"
                    hintText: strings.settings_classic_navbar_hint || ""
                    checked: ui.classicNavigationBar === true
                    onToggled: function(v) { chumpy.updateUiSetting("classicNavigationBar", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: false
                    iconName: "ic_blur_on"
                    titleText: strings.settings_navbar_blur || "Размытие панели"
                    hintText: strings.settings_navbar_blur_hint || ""
                    checked: ui.navigationBarBlur === true
                    onToggled: function(v) { chumpy.updateUiSetting("navigationBarBlur", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: true
                    iconName: "ic_call_to_action"
                    titleText: strings.settings_compact_layout || "Компактная раскладка"
                    hintText: strings.settings_compact_layout_hint || ""
                    checked: ui.compactLayout === true
                    onToggled: function(v) { chumpy.updateUiSetting("compactLayout", v) }
                }
            }

            // Group 5: Motion, Mask Addresses & Tray.
            Column {
                width: parent.width
                spacing: 2

                ToggleCardRow {
                    isFirst: true; isLast: false
                    iconName: "ic_speed_2"
                    titleText: strings.settings_slow_animations || "Медленные анимации"
                    hintText: strings.settings_slow_animations_hint || ""
                    checked: ui.slowAnimations === true
                    onToggled: function(v) { chumpy.updateUiSetting("slowAnimations", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: false
                    iconName: "ic_swap_horizontal"
                    titleText: strings.settings_simple_transitions || "Простые переходы"
                    hintText: strings.settings_simple_transitions_hint || ""
                    checked: ui.simpleTransitions === true
                    onToggled: function(v) { chumpy.updateUiSetting("simpleTransitions", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: false
                    iconName: ui.maskAddresses ? "ic_visibility_off" : "ic_visibility"
                    titleText: strings.settings_mask_addresses || "Скрывать адреса"
                    hintText: strings.settings_mask_addresses_hint || ""
                    checked: ui.maskAddresses === true
                    onToggled: function(v) { chumpy.updateUiSetting("maskAddresses", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: false
                    iconName: "ic_apps"
                    titleText: strings.settings_tray_icon || "Иконка в системном трее"
                    hintText: strings.settings_tray_icon_hint || ""
                    checked: ui.showTrayIcon === true
                    onToggled: function(v) { chumpy.updateUiSetting("showTrayIcon", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: false
                    iconName: "ic_bottom_navigation"
                    titleText: strings.settings_start_minimized || "Запускать свёрнутым"
                    hintText: strings.settings_start_minimized_hint || ""
                    checked: ui.startMinimized === true
                    onToggled: function(v) { chumpy.updateUiSetting("startMinimized", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: true
                    iconName: "ic_power"
                    titleText: strings.settings_autostart || "Автозапуск с системой"
                    hintText: strings.settings_autostart_hint || ""
                    checked: ui.autostartEnabled === true
                    onToggled: function(v) { chumpy.updateUiSetting("autostartEnabled", v) }
                }
            }
        }

        // ============================================================ 1: CONNECTION
        Column {
            visible: root.category === 1
            width: parent.width
            spacing: 12

            // Mode selector panel inside Connection settings as well!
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

            // Group 1: Routing strip + Custom Routing + Bypass LAN + System Proxy.
            Column {
                width: parent.width
                spacing: 2

                Rectangle {
                    width: parent.width
                    height: 92
                    topLeftRadius: 24; topRightRadius: 24
                    bottomLeftRadius: 4; bottomRightRadius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Column {
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 6

                        Flickable {
                            width: parent.width
                            height: 48
                            contentWidth: routeRow.implicitWidth
                            clip: true

                            Row {
                                id: routeRow
                                spacing: 8
                                Repeater {
                                    model: [
                                        { key: "DISABLED", icon: "ic_block", flag: "", enabled: true },
                                        { key: "GLOBAL", icon: "ic_directions", flag: "", enabled: conn.subscriptionRoutingAvailable === true },
                                        { key: "CUSTOM", icon: "ic_tune", flag: "", enabled: true },
                                        { key: "BYPASS_RU", icon: "", flag: "🇷🇺", enabled: true },
                                        { key: "BYPASS_CN", icon: "", flag: "🇨🇳", enabled: true },
                                        { key: "BYPASS_IR", icon: "", flag: "🇮🇷", enabled: true },
                                        { key: "BYPASS_AF", icon: "", flag: "🇦🇫", enabled: true },
                                        { key: "BYPASS_ID", icon: "", flag: "🇮🇩", enabled: true },
                                        { key: "BYPASS_TR", icon: "", flag: "🇹🇷", enabled: true },
                                        { key: "BYPASS_BR", icon: "", flag: "🇧🇷", enabled: true }
                                    ]
                                    delegate: Rectangle {
                                        required property var modelData
                                        readonly property bool isCustomOn: conn.customRouting && conn.customRouting.enabled
                                        readonly property bool sel: modelData.key === "CUSTOM" ? isCustomOn : (!isCustomOn && conn.routingMode === modelData.key)
                                        width: 46; height: 46; radius: 14
                                        opacity: modelData.enabled ? 1.0 : 0.38
                                        color: sel ? colors.primary : colors.secondaryContainer

                                        SvgIcon {
                                            visible: modelData.icon !== ""
                                            anchors.centerIn: parent
                                            sourceName: modelData.icon
                                            tintColor: sel ? colors.onPrimary : colors.onSecondaryContainer
                                            iconSize: 22
                                        }
                                        Text {
                                            visible: modelData.flag !== ""
                                            anchors.centerIn: parent
                                            text: ui.flagStyle === "GLOBE" ? modelData.key.replace("BYPASS_", "") : modelData.flag
                                            color: sel ? colors.onPrimary : colors.onSecondaryContainer
                                            font.pixelSize: ui.flagStyle === "GLOBE" ? 13 : 20
                                            font.family: ui.flagStyle === "TWEMOJI" ? "Twemoji" : ""
                                        }
                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: modelData.enabled
                                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                            onClicked: {
                                                if (modelData.key === "CUSTOM") root.openCustomRoutingDialog()
                                                else chumpy.updateConnSetting("routingMode", modelData.key)
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Text {
                            width: parent.width
                            color: colors.onSurfaceVariant
                            font.pixelSize: 12
                            elide: Text.ElideRight
                            text: {
                                if (conn.customRouting && conn.customRouting.enabled) return (strings.custom_routing_title || "Своя маршрутизация") + " (" + conn.customRouting.entryCount + ")"
                                var map = {
                                    "DISABLED": strings.routing_disabled,
                                    "GLOBAL": strings.routing_subscription,
                                    "BYPASS_RU": strings.routing_bypass_ru,
                                    "BYPASS_CN": strings.routing_bypass_cn,
                                    "BYPASS_IR": strings.routing_bypass_ir,
                                    "BYPASS_AF": strings.routing_bypass_af,
                                    "BYPASS_ID": strings.routing_bypass_id,
                                    "BYPASS_TR": strings.routing_bypass_tr,
                                    "BYPASS_BR": strings.routing_bypass_br
                                }
                                return map[conn.routingMode] || ""
                            }
                        }
                    }
                }

                ToggleCardRow {
                    isFirst: false; isLast: false
                    iconName: "ic_leak_add"
                    titleText: strings.connection_bypass_lan || "Разрешить локальную сеть"
                    hintText: strings.connection_bypass_lan_hint || ""
                    checked: conn.bypassLan === true
                    onToggled: function(v) { chumpy.updateConnSetting("bypassLan", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: false
                    iconName: "ic_public"
                    titleText: strings.connection_system_proxy || "Системный прокси"
                    hintText: strings.connection_system_proxy_hint || ""
                    checked: conn.setSystemProxy === true
                    onToggled: function(v) { chumpy.updateConnSetting("setSystemProxy", v) }
                }

                ToggleCardRow {
                    isFirst: false; isLast: true
                    iconName: "ic_renew"
                    titleText: strings.connection_auto_reconnect || "Автопереподключение"
                    hintText: strings.connection_auto_reconnect_hint || ""
                    checked: conn.autoReconnect === true
                    onToggled: function(v) { chumpy.updateConnSetting("autoReconnect", v) }
                }
            }

            // Group 1b: Built-in Zapret DPI-bypass & Per-app split proxy / Zapret.
            Column {
                width: parent.width
                spacing: 2

                ToggleCardRow {
                    isFirst: true; isLast: false
                    iconName: "ic_tune"
                    titleText: strings.connection_zapret_compat || "Встроенный Zapret (DPI-обход)"
                    hintText: {
                        var statusTxt = chumpy.zapretRunning
                            ? (strings.connection_zapret_active || "Встроенный nfqws запущен")
                            : (conn.zapretInstalled
                                ? (strings.connection_zapret_inactive || "Встроенный nfqws готов")
                                : (strings.connection_zapret_missing || "Нет bin/nfqws — запустите install.sh"))
                        return (strings.connection_zapret_compat_hint || "") + " · " + statusTxt
                    }
                    checked: conn.zapretCompat === true
                    onToggled: function(v) { chumpy.updateConnSetting("zapretCompat", v) }
                }

                Rectangle {
                    width: parent.width
                    height: stratCol.implicitHeight + 24
                    radius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Column {
                        id: stratCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        spacing: 8

                        Text {
                            width: parent.width
                            text: strings.connection_zapret_strategy || "Стратегия Zapret"
                            color: colors.onSurface
                            font.pixelSize: 13
                            elide: Text.ElideRight
                        }

                        Flow {
                            width: parent.width
                            spacing: 6
                            Repeater {
                                model: [
                                    { key: "general_alt9", label: "ALT9" },
                                    { key: "general", label: "General" },
                                    { key: "general_alt", label: "ALT" },
                                    { key: "general_alt4", label: "ALT4" },
                                    { key: "multidisorder", label: "Disorder" },
                                    { key: "simple_fake", label: "Fake" }
                                ]
                                delegate: InfoChip {
                                    required property var modelData
                                    readonly property bool sel: (conn.zapretStrategy || "general_alt9") === modelData.key
                                    value: modelData.label
                                    compact: true
                                    containerColor: sel ? colors.primary : colors.secondaryContainer
                                    contentColor: sel ? colors.onPrimary : colors.onSecondaryContainer
                                    clickable: true
                                    onClicked: chumpy.updateConnSetting("zapretStrategy", modelData.key)
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: 66
                    topLeftRadius: 4; topRightRadius: 4
                    bottomLeftRadius: 24; bottomRightRadius: 24
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Row {
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 12

                        SvgIcon {
                            anchors.verticalCenter: parent.verticalCenter
                            sourceName: "ic_apps"
                            tintColor: colors.primary
                            iconSize: 22
                        }

                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.max(0, parent.width - 66)
                            spacing: 2
                            Text {
                                text: strings.connection_split_apps || "Раздельный прокси и Zapret"
                                color: colors.onSurface
                                font.pixelSize: 14
                                font.weight: Font.Medium
                                elide: Text.ElideRight
                                width: parent.width
                            }
                            Text {
                                text: {
                                    var d = conn.directAppsCount || 0
                                    var z = conn.zapretAppsCount || 0
                                    if (d === 0 && z === 0) return strings.connection_split_apps_all_vpn || "Все программы идут через VPN"
                                    return (strings.connection_split_apps_direct || "Без VPN") + ": " + d + " · " + (strings.connection_split_apps_zapret || "Zapret") + ": " + z
                                }
                                color: colors.onSurfaceVariant
                                font.pixelSize: 12
                                elide: Text.ElideRight
                                width: parent.width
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
                        onClicked: root.openSplitAppsDialog()
                    }
                }
            }

            // Group 2: Local ports & test URL.
            Column {
                width: parent.width
                spacing: 2

                ToggleCardRow {
                    isFirst: true; isLast: false
                    iconName: "ic_renew"
                    titleText: strings.connection_random_port || "Случайные локальные порты"
                    hintText: ""
                    checked: conn.randomLocalPort === true
                    onToggled: function(v) { chumpy.updateConnSetting("randomLocalPort", v) }
                }

                Rectangle {
                    width: parent.width
                    height: 62
                    radius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Row {
                        anchors.fill: parent; anchors.margins: 14; spacing: 12
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: strings.connection_socks_port || "SOCKS5 порт"
                            color: colors.onSurface; font.pixelSize: 14
                            width: parent.width - 110
                        }
                        M3TextField {
                            id: socksPortField
                            anchors.verticalCenter: parent.verticalCenter
                            width: 96
                            colors: root.colors
                            enabled: !conn.randomLocalPort
                            Component.onCompleted: text = String(conn.localSocksPort || 10808)
                            onEditingFinished: chumpy.updateConnSetting("localSocksPort", parseInt(text) || 10808)
                            Connections {
                                target: chumpy
                                function onSettingsChanged() {
                                    if (!socksPortField.activeFocus) socksPortField.text = String(conn.localSocksPort || 10808)
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: 62
                    radius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Row {
                        anchors.fill: parent; anchors.margins: 14; spacing: 12
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: strings.connection_http_port || "HTTP порт"
                            color: colors.onSurface; font.pixelSize: 14
                            width: parent.width - 110
                            elide: Text.ElideRight
                        }
                        M3TextField {
                            id: httpPortField
                            anchors.verticalCenter: parent.verticalCenter
                            width: 96
                            colors: root.colors
                            enabled: !conn.randomLocalPort
                            Component.onCompleted: text = String(conn.localHttpPort || 10809)
                            onEditingFinished: chumpy.updateConnSetting("localHttpPort", parseInt(text) || 10809)
                            Connections {
                                target: chumpy
                                function onSettingsChanged() {
                                    if (!httpPortField.activeFocus) httpPortField.text = String(conn.localHttpPort || 10809)
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: 68
                    topLeftRadius: 4; topRightRadius: 4
                    bottomLeftRadius: 24; bottomRightRadius: 24
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Row {
                        anchors.fill: parent; anchors.margins: 14; spacing: 12
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: strings.connection_test_url || "Ping URL"
                            color: colors.onSurface; font.pixelSize: 14
                            width: Math.min(140, parent.width * 0.36)
                            elide: Text.ElideRight
                        }
                        M3TextField {
                            id: testUrlField
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - Math.min(140, parent.width * 0.36) - 12
                            colors: root.colors
                            Component.onCompleted: text = conn.delayTestUrl || "https://www.gstatic.com/generate_204"
                            onEditingFinished: chumpy.updateConnSetting("delayTestUrl", text)
                            Connections {
                                target: chumpy
                                function onSettingsChanged() {
                                    if (!testUrlField.activeFocus) testUrlField.text = conn.delayTestUrl || "https://www.gstatic.com/generate_204"
                                }
                            }
                        }
                    }
                }
            }

            // Group 3: Spoofer (Happ / INCY / Off + expandable fields).
            Column {
                width: parent.width
                spacing: 2

                Rectangle {
                    width: parent.width
                    height: 70
                    topLeftRadius: 24; topRightRadius: 24
                    bottomLeftRadius: 4; bottomRightRadius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Row {
                        anchors.fill: parent; anchors.margins: 14; spacing: 8
                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 170
                            Text { text: strings.spoof_title || "Спуфер"; color: colors.onSurface; font.pixelSize: 15 }
                            Text { text: ui.spoofMode || "HAPP"; color: colors.onSurfaceVariant; font.pixelSize: 12 }
                        }
                        Row {
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 6
                            Repeater {
                                model: [
                                    { key: "HAPP", icon: "ic_happ" },
                                    { key: "INCY", icon: "ic_incy" },
                                    { key: "OFF", icon: "ic_block" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: ui.spoofMode === modelData.key
                                    width: 46; height: 44; radius: 14
                                    color: sel ? colors.primary : colors.secondaryContainer
                                    SvgIcon {
                                        anchors.centerIn: parent
                                        sourceName: modelData.icon
                                        tintColor: sel ? colors.onPrimary : colors.onSecondaryContainer
                                        iconSize: 22
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: chumpy.updateUiSetting("spoofMode", modelData.key)
                                    }
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: 54
                    topLeftRadius: 4; topRightRadius: 4
                    bottomLeftRadius: root.spoofExpanded ? 4 : 24
                    bottomRightRadius: root.spoofExpanded ? 4 : 24
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Row {
                        anchors.fill: parent; anchors.margins: 14
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: strings.spoof_edit || "Настройки маскировки"
                            color: colors.onSurface; font.pixelSize: 14
                            width: parent.width - 24
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: root.spoofExpanded ? "▲" : "▼"
                            color: colors.onSurfaceVariant
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.spoofExpanded = !root.spoofExpanded
                    }
                }

                Rectangle {
                    visible: root.spoofExpanded
                    width: parent.width
                    topLeftRadius: 4; topRightRadius: 4
                    bottomLeftRadius: 24; bottomRightRadius: 24
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    implicitHeight: spoofCol.implicitHeight + 24

                    Column {
                        id: spoofCol
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 8

                        Row {
                            width: parent.width
                            spacing: 10
                            M3Button {
                                colors: root.colors
                                tonal: true
                                text: strings.spoof_regen || "Пересоздать личность"
                                onClicked: chumpy.regenerateSpoofIdentity()
                            }
                        }

                        Repeater {
                            model: [
                                { key: "happOs", label: "OS" },
                                { key: "happOsVersion", label: "OS Version" },
                                { key: "happDeviceModel", label: "Device Model" },
                                { key: "happLocale", label: "Locale" },
                                { key: "happUserId", label: "User ID" },
                                { key: "happHwid", label: "HWID" }
                            ]
                            delegate: Row {
                                required property var modelData
                                width: spoofCol.width
                                spacing: 8
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: Math.min(100, parent.width * 0.34)
                                    text: modelData.label
                                    color: colors.onSurfaceVariant
                                    font.pixelSize: 12
                                    elide: Text.ElideRight
                                }
                                M3TextField {
                                    id: spField
                                    width: parent.width - Math.min(100, parent.width * 0.34) - 8
                                    colors: root.colors
                                    Component.onCompleted: text = ui[modelData.key] || ""
                                    onEditingFinished: chumpy.updateUiSetting(modelData.key, text)
                                    Connections {
                                        target: chumpy
                                        function onSettingsChanged() {
                                            if (!spField.activeFocus) spField.text = ui[modelData.key] || ""
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // ============================================================ 2: ABOUT
        Column {
            visible: root.category === 2
            width: parent.width
            spacing: 16

            Column {
                width: parent.width
                topPadding: 16
                spacing: 10

                SvgIcon {
                    sourceName: "ic_chumpy_mark"
                    tintColor: backdropColors.primary
                    iconSize: 80
                }
                Text {
                    text: strings.app_name || "Chumpy"
                    color: backdropColors.onSurface
                    font.pixelSize: 34
                    font.weight: Font.Medium
                }
                Text {
                    width: parent.width
                    text: strings.about_tagline || ""
                    color: backdropColors.onSurfaceVariant
                    font.pixelSize: 14
                    wrapMode: Text.WordWrap
                }
            }

            Column {
                width: parent.width
                spacing: 2

                Rectangle {
                    width: parent.width; height: 60
                    topLeftRadius: 24; topRightRadius: 24; bottomLeftRadius: 4; bottomRightRadius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Row {
                        anchors.fill: parent; anchors.margins: 14; spacing: 8
                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 90
                            Text { text: strings.about_version || "Версия"; color: colors.onSurface; font.pixelSize: 14 }
                            Text { text: chumpy.appVersion; color: colors.onSurfaceVariant; font.pixelSize: 12 }
                        }
                        InfoChip {
                            anchors.verticalCenter: parent.verticalCenter
                            value: strings.badge_alpha || "Альфа"
                            compact: true
                            containerColor: colors.secondaryContainer
                            contentColor: colors.onSecondaryContainer
                        }
                    }
                }

                Rectangle {
                    width: parent.width; height: 60
                    radius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Row {
                        anchors.fill: parent; anchors.margins: 14; spacing: 8
                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 110
                            Text { text: strings.about_core || "Ядро"; color: colors.onSurface; font.pixelSize: 14 }
                            Text { text: chumpy.coreVersion; color: colors.onSurfaceVariant; font.pixelSize: 12; elide: Text.ElideRight; width: parent.width }
                        }
                        InfoChip {
                            anchors.verticalCenter: parent.verticalCenter
                            value: chumpy.tunnelState === "UP" ? (strings.about_core_running || "работает") : (strings.about_core_stopped || "остановлено")
                            compact: true
                            containerColor: chumpy.tunnelState === "UP" ? colors.primaryContainer : colors.surfaceContainerHigh
                            contentColor: chumpy.tunnelState === "UP" ? colors.onPrimaryContainer : colors.onSurfaceVariant
                        }
                    }
                }

                Rectangle {
                    width: parent.width; height: 64
                    radius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Row {
                        anchors.fill: parent; anchors.margins: 14
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: strings.about_language || "Язык"
                            color: colors.onSurface; font.pixelSize: 14
                            width: parent.width - 130
                        }
                        Row {
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 6
                            InfoChip {
                                value: "RU"
                                containerColor: ui.language !== "en" ? colors.primary : colors.secondaryContainer
                                contentColor: ui.language !== "en" ? colors.onPrimary : colors.onSecondaryContainer
                                clickable: true
                                onClicked: chumpy.updateUiSetting("language", "ru")
                            }
                            InfoChip {
                                value: "EN"
                                containerColor: ui.language === "en" ? colors.primary : colors.secondaryContainer
                                contentColor: ui.language === "en" ? colors.onPrimary : colors.onSecondaryContainer
                                clickable: true
                                onClicked: chumpy.updateUiSetting("language", "en")
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    implicitHeight: scCol.implicitHeight + 24
                    topLeftRadius: 4; topRightRadius: 4; bottomLeftRadius: 24; bottomRightRadius: 24
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Column {
                        id: scCol
                        anchors.fill: parent; anchors.margins: 14; spacing: 4
                        Text { text: strings.about_shortcuts || "Горячие клавиши"; color: colors.onSurface; font.pixelSize: 14; font.weight: Font.Medium }
                        Text { width: parent.width; text: strings.about_shortcuts_desc || ""; color: colors.onSurfaceVariant; font.pixelSize: 12; wrapMode: Text.WordWrap }
                    }
                }
            }

            // Links (Telegram + GitHub).
            Column {
                width: parent.width
                spacing: 2

                Rectangle {
                    width: parent.width; height: 60
                    topLeftRadius: 24; topRightRadius: 24; bottomLeftRadius: 4; bottomRightRadius: 4
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Row {
                        anchors.fill: parent; anchors.margins: 14; spacing: 12
                        SvgIcon { anchors.verticalCenter: parent.verticalCenter; sourceName: "ic_telegram"; tintColor: colors.primary; iconSize: 22 }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: "Telegram · @ChumpyXray"; color: colors.onSurface; font.pixelSize: 14 }
                    }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: chumpy.openUrl("https://t.me/ChumpyXray") }
                }

                Rectangle {
                    width: parent.width; height: 60
                    topLeftRadius: 4; topRightRadius: 4; bottomLeftRadius: 24; bottomRightRadius: 24
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                    Row {
                        anchors.fill: parent; anchors.margins: 14; spacing: 12
                        SvgIcon { anchors.verticalCenter: parent.verticalCenter; sourceName: "ic_github"; tintColor: colors.onSurface; iconSize: 22 }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: "GitHub · ChumpyXray/Chumpy"; color: colors.onSurface; font.pixelSize: 14 }
                    }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: chumpy.openUrl("https://github.com/ChumpyXray/Chumpy") }
                }
            }
        }
    }
}
