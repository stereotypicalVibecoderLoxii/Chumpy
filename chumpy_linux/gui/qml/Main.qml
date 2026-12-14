import QtQuick
import QtQuick.Controls
import QtQuick.Window
import "Components"

ApplicationWindow {
    id: win
    visible: typeof startVisible !== "undefined" ? startVisible : true
    width: 960
    height: 680
    minimumWidth: 340
    minimumHeight: 480
    title: "Chumpy"
    color: chumpy.colors.background

    font.family: chumpy.activeFontFamily

    property int selectedTab: 0         // 0=Home, 1=Servers, 2=Stats
    property bool settingsOpen: false
    property int selectedCategory: 0    // 0=Interface, 1=Connection, 2=About
    property bool keyboardNavActive: false

    readonly property bool forceCompact: chumpy.uiSettings.compactLayout === true
    readonly property bool isWideTile: !forceCompact && width >= 720
    readonly property bool isSmallTile: forceCompact || width < 400
    readonly property bool useClassicBar: {
        var explicit = chumpy.uiSettings.classicNavigationBar
        if (explicit === true) return true
        if (explicit === false) return false
        return isSmallTile
    }
    readonly property bool slowMotion: chumpy.uiSettings.slowAnimations === true
    readonly property real surfaceOpacity: chumpy.uiSettings.surfaceOpacity !== undefined ? chumpy.uiSettings.surfaceOpacity : 1.0

    function isTextInputFocused() {
        return Boolean(win.activeFocusItem && win.activeFocusItem.readOnly === false)
    }

    function activeServersPane() {
        return win.isWideTile ? serversPaneWide : serversPaneSingle
    }

    function activeSettingsPane() {
        return win.isWideTile ? settingsPaneWide : settingsPaneSingle
    }

    function hasModalOpen() {
        return routingDlg.opened || wpDlg.opened || splitAppsDlg.opened || activeServersPane().hasOverlayOpen() || activeSettingsPane().hasOverlayOpen()
    }

    // Minimize cleanly to tray on close when tray is enabled (ideal for Hyprland/Wayland).
    onClosing: function(close) {
        if (chumpy.uiSettings.showTrayIcon === true) {
            close.accepted = false
            win.hide()
        }
    }

    // Toast notification state.
    property string toastText: ""
    property bool toastError: false
    Connections {
        target: chumpy
        function onToastRequested(msg, isErr) {
            toastText = msg
            toastError = isErr
            toastTimer.restart()
        }
    }
    Timer {
        id: toastTimer
        interval: 3500
        onTriggered: toastText = ""
    }

    // Tiling-WM Keyboard-First Shortcuts!
    Shortcut { sequence: "Ctrl+1"; enabled: chumpy.hasAnyProfiles; onActivated: { win.settingsOpen = false; win.selectedTab = 0 } }
    Shortcut { sequence: "Alt+1"; enabled: chumpy.hasAnyProfiles; onActivated: { win.settingsOpen = false; win.selectedTab = 0 } }
    Shortcut { sequence: "Ctrl+2"; enabled: chumpy.hasAnyProfiles; onActivated: { win.settingsOpen = false; win.selectedTab = 1 } }
    Shortcut { sequence: "Alt+2"; enabled: chumpy.hasAnyProfiles; onActivated: { win.settingsOpen = false; win.selectedTab = 1 } }
    Shortcut { sequence: "Ctrl+3"; enabled: chumpy.hasAnyProfiles; onActivated: { win.settingsOpen = false; win.selectedTab = 2 } }
    Shortcut { sequence: "Alt+3"; enabled: chumpy.hasAnyProfiles; onActivated: { win.settingsOpen = false; win.selectedTab = 2 } }
    Shortcut { sequence: "Ctrl+4"; enabled: chumpy.hasAnyProfiles; onActivated: { win.settingsOpen = true; win.selectedCategory = 0 } }
    Shortcut { sequence: "Alt+4"; enabled: chumpy.hasAnyProfiles; onActivated: { win.settingsOpen = true; win.selectedCategory = 0 } }
    Shortcut { sequence: "Ctrl+Return"; enabled: chumpy.hasAnyProfiles; onActivated: chumpy.toggleConnection() }
    Shortcut { sequence: "Space"; enabled: chumpy.hasAnyProfiles && !win.isTextInputFocused() && !win.hasModalOpen(); onActivated: chumpy.toggleConnection() }
    Shortcut {
        sequence: "Ctrl+M"
        enabled: chumpy.hasAnyProfiles
        onActivated: {
            var order = ["TUN", "PROXY", "MIXED"]
            var next = order[(order.indexOf(chumpy.tunnelMode) + 1) % order.length]
            chumpy.setTunnelMode(next)
        }
    }
    Shortcut { sequence: "Ctrl+R"; enabled: chumpy.hasAnyProfiles; onActivated: chumpy.pingAllServers() }
    Shortcut { sequence: "F5"; enabled: chumpy.hasAnyProfiles; onActivated: chumpy.refreshActiveSubscription() }
    Shortcut {
        sequence: "J"
        enabled: chumpy.hasAnyProfiles && !win.isTextInputFocused() && !win.hasModalOpen() && !win.settingsOpen && (win.isWideTile ? win.selectedTab <= 1 : win.selectedTab === 1)
        onActivated: {
            win.keyboardNavActive = true
            win.activeServersPane().moveKeyboardCursor(1)
        }
    }
    Shortcut {
        sequence: "Down"
        enabled: chumpy.hasAnyProfiles && !win.isTextInputFocused() && !win.hasModalOpen() && !win.settingsOpen && (win.isWideTile ? win.selectedTab <= 1 : win.selectedTab === 1)
        onActivated: {
            win.keyboardNavActive = true
            win.activeServersPane().moveKeyboardCursor(1)
        }
    }
    Shortcut {
        sequence: "K"
        enabled: chumpy.hasAnyProfiles && !win.isTextInputFocused() && !win.hasModalOpen() && !win.settingsOpen && (win.isWideTile ? win.selectedTab <= 1 : win.selectedTab === 1)
        onActivated: {
            win.keyboardNavActive = true
            win.activeServersPane().moveKeyboardCursor(-1)
        }
    }
    Shortcut {
        sequence: "Up"
        enabled: chumpy.hasAnyProfiles && !win.isTextInputFocused() && !win.hasModalOpen() && !win.settingsOpen && (win.isWideTile ? win.selectedTab <= 1 : win.selectedTab === 1)
        onActivated: {
            win.keyboardNavActive = true
            win.activeServersPane().moveKeyboardCursor(-1)
        }
    }
    Shortcut {
        sequence: "Return"
        enabled: win.keyboardNavActive && chumpy.hasAnyProfiles && !win.isTextInputFocused() && !win.hasModalOpen() && !win.settingsOpen && (win.isWideTile ? win.selectedTab <= 1 : win.selectedTab === 1)
        onActivated: win.activeServersPane().activateKeyboardCursor()
    }
    Shortcut {
        sequence: "Escape"
        onActivated: {
            if (routingDlg.opened) routingDlg.close()
            else if (wpDlg.opened) wpDlg.close()
            else if (splitAppsDlg.opened) splitAppsDlg.close()
            else if (win.activeServersPane().closeTopOverlay()) {}
            else if (win.activeSettingsPane().closeTopOverlay()) {}
            else if (win.settingsOpen) win.settingsOpen = false
        }
    }
    Shortcut { sequence: "Ctrl+Q"; onActivated: chumpy.requestQuit() }

    // Full-window Wallpaper Backdrop.
    WallpaperBackdrop {
        id: wpBackdrop
        anchors.fill: parent
        wallpaperUrl: chumpy.wallpaperUrl
        onHome: win.isWideTile || (!win.settingsOpen && win.selectedTab === 0)
        tunnelUp: chumpy.tunnelState === "UP"
        grayscaleOffline: chumpy.uiSettings.grayscaleOffline === true
        dimHome: chumpy.uiSettings.wallpaperDim !== undefined ? chumpy.uiSettings.wallpaperDim : 0.4
        dimScreens: chumpy.uiSettings.wallpaperDimScreens !== undefined ? chumpy.uiSettings.wallpaperDimScreens : 0.5
        blurAmount: chumpy.uiSettings.wallpaperBlur !== undefined ? chumpy.uiSettings.wallpaperBlur : 0.25
        dimTone: chumpy.uiSettings.wallpaperDimTone || "AUTO"
        darkTheme: chumpy.darkTheme
        offsetX: chumpy.uiSettings.wallpaperOffsetX || 0.0
        offsetY: chumpy.uiSettings.wallpaperOffsetY || 0.0
        userScale: chumpy.uiSettings.wallpaperUserScale || 1.0
        colors: chumpy.colors
    }

    // First-run Welcome view when no servers/subscriptions exist yet.
    WelcomePane {
        anchors.fill: parent
        visible: !chumpy.hasAnyProfiles
    }

    // =================================================================== WIDE TWO-PANE TILING LAYOUT
    Item {
        id: wideShell
        anchors.fill: parent
        visible: chumpy.hasAnyProfiles && win.isWideTile

        Row {
            anchors.fill: parent

            // Left Pane: Home + Floating Bottom Bar.
            Item {
                width: Math.round(parent.width * 0.44)
                height: parent.height

                HomePane {
                    anchors.fill: parent
                    bottomReserve: barWide.height + 16
                    onOpenServersRequested: {
                        win.settingsOpen = false
                        win.selectedTab = 1
                    }
                    onOpenStatsRequested: {
                        win.settingsOpen = false
                        win.selectedTab = 2
                    }
                }

                FloatingBottomBar {
                    id: barWide
                    objectName: "barWide"
                    showServersTab: false
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: win.useClassicBar ? 0 : 10
                    selectedTab: win.selectedTab
                    settingsOpen: win.settingsOpen
                    selectedCategory: win.selectedCategory
                    classicBar: win.useClassicBar
                    frostedBlur: chumpy.uiSettings.navigationBarBlur === true
                    blurIntensity: chumpy.uiSettings.navigationBarBlurIntensity !== undefined ? chumpy.uiSettings.navigationBarBlurIntensity : 0.60
                    surfaceOpacity: win.surfaceOpacity
                    slowMotion: win.slowMotion
                    backdropSource: wpBackdrop
                    onTabSelected: function(idx) {
                        win.settingsOpen = false
                        // In two-pane mode, Home is already on the left; clicking Home shows Servers on right.
                        win.selectedTab = idx === 0 ? 1 : idx
                    }
                    onSettingsToggled: function(open) { win.settingsOpen = open }
                    onCategorySelected: function(cat) { win.selectedCategory = cat }
                }
            }

            // Subtle vertical divider between panes.
            Rectangle {
                width: 1
                height: parent.height - 32
                anchors.verticalCenter: parent.verticalCenter
                color: Qt.rgba(1, 1, 1, 0.06)
            }

            // Right Pane: Servers / Stats / Settings.
            Item {
                width: parent.width - Math.round(parent.width * 0.44) - 1
                height: parent.height

                ServersPane {
                    id: serversPaneWide
                    anchors.fill: parent
                    bottomReserve: 16
                    keyboardActive: win.keyboardNavActive
                    visible: !win.settingsOpen && win.selectedTab <= 1
                }

                StatsPane {
                    anchors.fill: parent
                    bottomReserve: 16
                    visible: !win.settingsOpen && win.selectedTab === 2
                }

                SettingsPane {
                    id: settingsPaneWide
                    anchors.fill: parent
                    bottomReserve: 16
                    category: win.selectedCategory
                    visible: win.settingsOpen
                    onOpenWallpaperDialog: wpDlg.open()
                    onOpenCustomRoutingDialog: routingDlg.open()
                    onOpenSplitAppsDialog: splitAppsDlg.open()
                }
            }
        }
    }

    // =================================================================== SINGLE-COLUMN / NARROW TILE LAYOUT
    Item {
        id: singleShell
        anchors.fill: parent
        visible: chumpy.hasAnyProfiles && !win.isWideTile

        HomePane {
            anchors.fill: parent
            bottomReserve: barSingle.height + 14
            visible: !win.settingsOpen && win.selectedTab === 0
            onOpenServersRequested: win.selectedTab = 1
            onOpenStatsRequested: win.selectedTab = 2
        }

        ServersPane {
            id: serversPaneSingle
            anchors.fill: parent
            bottomReserve: barSingle.height + 14
            keyboardActive: win.keyboardNavActive
            visible: !win.settingsOpen && win.selectedTab === 1
        }

        StatsPane {
            anchors.fill: parent
            bottomReserve: barSingle.height + 14
            visible: !win.settingsOpen && win.selectedTab === 2
        }

        SettingsPane {
            id: settingsPaneSingle
            anchors.fill: parent
            bottomReserve: barSingle.height + 14
            category: win.selectedCategory
            visible: win.settingsOpen
            onOpenWallpaperDialog: wpDlg.open()
            onOpenCustomRoutingDialog: routingDlg.open()
            onOpenSplitAppsDialog: splitAppsDlg.open()
        }

        FloatingBottomBar {
            id: barSingle
            objectName: "barSingle"
            showServersTab: true
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.bottomMargin: win.useClassicBar ? 0 : 10
            selectedTab: win.selectedTab
            settingsOpen: win.settingsOpen
            selectedCategory: win.selectedCategory
            classicBar: win.useClassicBar
            frostedBlur: chumpy.uiSettings.navigationBarBlur === true
            blurIntensity: chumpy.uiSettings.navigationBarBlurIntensity !== undefined ? chumpy.uiSettings.navigationBarBlurIntensity : 0.60
            surfaceOpacity: win.surfaceOpacity
            slowMotion: win.slowMotion
            backdropSource: wpBackdrop
            onTabSelected: function(idx) { win.settingsOpen = false; win.selectedTab = idx }
            onSettingsToggled: function(open) { win.settingsOpen = open }
            onCategorySelected: function(cat) { win.selectedCategory = cat }
        }
    }

    // Toast overlay.
    Rectangle {
        visible: win.toastText !== ""
        anchors.top: parent.top
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: 16
        width: Math.min(win.width - 48, toastLbl.implicitWidth + 32)
        height: 40
        radius: 20
        color: win.toastError ? chumpy.colors.errorContainer : chumpy.colors.inverseSurface
        z: 50

        Text {
            id: toastLbl
            anchors.centerIn: parent
            text: win.toastText
            color: win.toastError ? chumpy.colors.onErrorContainer : chumpy.colors.inverseOnSurface
            font.pixelSize: 13
            elide: Text.ElideRight
            width: Math.min(win.width - 80, implicitWidth)
        }
    }

    CustomRoutingDialog { id: routingDlg }
    WallpaperDialog { id: wpDlg }
    SplitAppsDialog { id: splitAppsDlg }
}
