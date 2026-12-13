import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import "Components"

Item {
    id: root
    property var colors: chumpy.colors
    property var strings: chumpy.strings
    property real surfaceOpacity: chumpy.uiSettings.surfaceOpacity || 1.0
    property bool slowMotion: chumpy.uiSettings.slowAnimations || false
    property real bottomReserve: 84

    property bool dropdownOpen: false
    property bool addOpen: false
    property bool keyboardActive: false
    property int keyboardIndex: 0
    property var activeRowMenu: null

    function hasOverlayOpen() {
        return qrPopup.opened || activeRowMenu !== null || dropdownOpen
    }

    function closeTopOverlay() {
        if (qrPopup.opened) {
            qrPopup.close()
            return true
        }
        if (activeRowMenu !== null) {
            activeRowMenu.close()
            return true
        }
        if (dropdownOpen) {
            dropdownOpen = false
            return true
        }
        return false
    }

    function rgbaWithOpacity(hex, alpha) {
        var c = Qt.color(hex)
        return Qt.rgba(c.r, c.g, c.b, alpha)
    }

    function moveKeyboardCursor(delta) {
        var cnt = chumpy.serversModel.length
        if (cnt <= 0) return
        keyboardIndex = (keyboardIndex + delta + cnt) % cnt
        listView.positionViewAtIndex(keyboardIndex, ListView.Contain)
    }

    function activateKeyboardCursor() {
        var list = chumpy.serversModel
        if (keyboardIndex >= 0 && keyboardIndex < list.length) {
            chumpy.selectProfile(list[keyboardIndex].id)
        }
    }

    FileDialog {
        id: importFileDlg
        title: strings.welcome_import_file || "Import config"
        onAccepted: chumpy.importFromFile(selectedFile.toString())
    }

    FileDialog {
        id: qrImgDlg
        title: strings.welcome_scan_qr_file || "QR image"
        nameFilters: ["Images (*.png *.jpg *.jpeg *.webp)"]
        onAccepted: chumpy.scanQrFromFile(selectedFile.toString())
    }

    // QR Share Popup.
    property string qrDialogTitle: ""
    property string qrDialogSource: ""
    Connections {
        target: chumpy
        function onQrGenerated(title, imgUrl) {
            qrDialogTitle = title
            qrDialogSource = imgUrl
            qrPopup.open()
        }
        function onImportSucceeded() {
            addInput.text = ""
            root.dropdownOpen = false
        }
    }

    Popup {
        id: qrPopup
        anchors.centerIn: parent
        width: Math.min(300, parent ? parent.width - 24 : 300)
        modal: true
        background: Rectangle {
            radius: 28
            color: colors.surfaceContainerHigh
        }
        Column {
            width: parent.width
            padding: 16
            spacing: 12
            Text {
                width: parent.width - 32
                text: qrDialogTitle
                color: colors.onSurface
                font.pixelSize: 16
                font.weight: Font.Medium
                elide: Text.ElideRight
            }
            Image {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 220
                height: 220
                source: qrDialogSource
                fillMode: Image.PreserveAspectFit
            }
            M3Button {
                anchors.horizontalCenter: parent.horizontalCenter
                colors: root.colors
                tonal: true
                text: strings.close || "Закрыть"
                onClicked: qrPopup.close()
            }
        }
    }

    readonly property var curSub: chumpy.selectedSubscriptionInfo

    ListView {
        id: listView
        anchors.fill: parent
        anchors.leftMargin: root.width < 400 ? 16 : 24
        anchors.rightMargin: root.width < 400 ? 16 : 24
        topMargin: 20
        bottomMargin: root.bottomReserve + 16
        spacing: 2
        clip: true
        model: chumpy.serversModel

        header: Column {
            width: listView.width
            spacing: 8

            // Error banner if subscription refresh failed.
            Rectangle {
                visible: chumpy.busyError !== ""
                width: parent.width
                radius: 20
                color: rgbaWithOpacity(colors.errorContainer, root.surfaceOpacity)
                implicitHeight: errTxt.implicitHeight + 24

                Text {
                    id: errTxt
                    anchors.fill: parent
                    anchors.margins: 12
                    text: chumpy.busyError
                    color: colors.onErrorContainer
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
            }

            // Active Subscription Card.
            Rectangle {
                width: parent.width
                radius: 24
                color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
                implicitHeight: subCol.implicitHeight + 24

                Column {
                    id: subCol
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    Row {
                        width: parent.width
                        spacing: 12

                        // Logo or database tile.
                        Rectangle {
                            width: 44
                            height: 44
                            radius: 14
                            color: colors.secondaryContainer
                            anchors.verticalCenter: parent.verticalCenter
                            clip: true

                            Image {
                                anchors.fill: parent
                                visible: (curSub.logoUrl || "") !== ""
                                source: curSub.logoUrl || ""
                                fillMode: Image.PreserveAspectCrop
                            }

                            SvgIcon {
                                anchors.centerIn: parent
                                visible: (curSub.logoUrl || "") === ""
                                sourceName: "ic_database"
                                tintColor: colors.onSecondaryContainer
                                iconSize: 22
                            }
                        }

                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 44 - 38 - (curSub.isStandalone === true ? 24 : 74)
                            spacing: 3

                            Text {
                                width: parent.width
                                text: curSub.name || strings.standalone_name
                                color: colors.onSurface
                                font.pixelSize: 16
                                font.weight: Font.Medium
                                elide: Text.ElideRight
                            }

                            Text {
                                width: parent.width
                                visible: (curSub.trafficText || "") !== "" || (curSub.daysText || "") !== ""
                                text: [curSub.trafficText, curSub.daysText].filter(Boolean).join(" · ")
                                color: curSub.expired ? colors.error : colors.onSurfaceVariant
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }
                        }

                        // Refresh subscription button.
                        Rectangle {
                            visible: !(curSub.isStandalone === true)
                            width: 38
                            height: 38
                            radius: 14
                            color: colors.secondaryContainer
                            anchors.verticalCenter: parent.verticalCenter

                            SvgIcon {
                                anchors.centerIn: parent
                                sourceName: "ic_renew"
                                tintColor: colors.onSecondaryContainer
                                iconSize: 20

                                NumberAnimation on rotationAngle {
                                    from: 0; to: 360; duration: 900
                                    loops: Animation.Infinite
                                    running: chumpy.isUpdating
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: chumpy.refreshActiveSubscription()
                            }
                        }

                        // Expand dropdown toggle.
                        Rectangle {
                            width: 38
                            height: 38
                            radius: 14
                            color: root.dropdownOpen ? colors.primary : colors.secondaryContainer
                            anchors.verticalCenter: parent.verticalCenter

                            SvgIcon {
                                anchors.centerIn: parent
                                sourceName: "ic_cards_stack"
                                tintColor: root.dropdownOpen ? colors.onPrimary : colors.onSecondaryContainer
                                iconSize: 20
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.dropdownOpen = !root.dropdownOpen
                            }
                        }
                    }

                    // Quota progress bar.
                    Rectangle {
                        visible: (curSub.trafficFraction || -1) >= 0
                        width: parent.width
                        height: 6
                        radius: 3
                        color: colors.surfaceContainerHighest

                        Rectangle {
                            height: parent.height
                            radius: 3
                            width: parent.width * Math.max(0.03, curSub.trafficFraction || 0)
                            color: curSub.expired ? colors.error : colors.primary
                        }
                    }

                    // Announcement or links.
                    Text {
                        visible: (curSub.announcement || "") !== ""
                        width: parent.width
                        text: curSub.announcement || ""
                        color: colors.onSurfaceVariant
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }

                    Flow {
                        visible: (curSub.webPageUrl || "") !== "" || (curSub.supportUrl || "") !== ""
                        width: parent.width
                        spacing: 6

                        InfoChip {
                            visible: (curSub.webPageUrl || "") !== ""
                            value: strings.subscription_website || "Сайт"
                            iconName: "ic_public"
                            compact: true
                            containerColor: colors.surfaceContainerHigh
                            contentColor: colors.onSurface
                            clickable: true
                            onClicked: chumpy.openUrl(curSub.webPageUrl)
                        }

                        InfoChip {
                            visible: (curSub.supportUrl || "") !== ""
                            value: strings.subscription_support || "Поддержка"
                            iconName: "ic_person"
                            compact: true
                            containerColor: colors.surfaceContainerHigh
                            contentColor: colors.onSurface
                            clickable: true
                            onClicked: chumpy.openUrl(curSub.supportUrl)
                        }
                    }
                }
            }

            // Collapsible Subscription Switcher & Importer.
            Rectangle {
                visible: root.dropdownOpen
                width: parent.width
                radius: 24
                color: rgbaWithOpacity(colors.surfaceContainerLow, root.surfaceOpacity)
                implicitHeight: dropCol.implicitHeight + 24

                Column {
                    id: dropCol
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 4

                    Repeater {
                        model: chumpy.subscriptionsModel
                        delegate: Rectangle {
                            required property var modelData
                            width: dropCol.width
                            height: 52
                            radius: 16
                            color: modelData.selected ? colors.secondaryContainer : colors.surfaceContainer

                            Row {
                                anchors.fill: parent
                                anchors.margins: 12
                                spacing: 10

                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: modelData.name + " (" + modelData.count + ")"
                                    color: modelData.selected ? colors.onSecondaryContainer : colors.onSurface
                                    font.pixelSize: 14
                                    font.weight: modelData.selected ? Font.DemiBold : Font.Normal
                                    width: parent.width - 90
                                    elide: Text.ElideRight
                                }

                                // Pin sub.
                                SvgIcon {
                                    visible: !modelData.isStandalone
                                    anchors.verticalCenter: parent.verticalCenter
                                    sourceName: "ic_keep"
                                    tintColor: modelData.pinned ? colors.primary : colors.onSurfaceVariant
                                    iconSize: 18
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: chumpy.toggleSubscriptionPinned(modelData.id)
                                    }
                                }

                                // Delete sub.
                                SvgIcon {
                                    anchors.verticalCenter: parent.verticalCenter
                                    sourceName: "ic_delete"
                                    tintColor: colors.error
                                    iconSize: 18
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: chumpy.deleteSubscription(modelData.id)
                                    }
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                anchors.rightMargin: 70
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    root.dropdownOpen = false
                                    chumpy.selectSubscription(modelData.id)
                                }
                            }
                        }
                    }

                    // Add new subscription / config row.
                    Column {
                        width: parent.width
                        spacing: 8
                        topPadding: 6

                        Rectangle {
                            width: parent.width
                            height: 48
                            radius: 16
                            color: colors.surfaceContainer

                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 6
                                spacing: 6

                                TextField {
                                    id: addInput
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - addSubmitBtn.width - 12
                                    placeholderText: strings.subscription_url_placeholder || ""
                                    placeholderTextColor: colors.onSurfaceVariant
                                    color: colors.onSurface
                                    font.pixelSize: 13
                                    background: Item {}
                                    onAccepted: {
                                        if (text.trim() !== "") {
                                            chumpy.addSubscriptionOrImport(text)
                                        }
                                    }
                                }

                                Rectangle {
                                    id: addSubmitBtn
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 36
                                    height: 36
                                    radius: 12
                                    color: colors.primary

                                    SvgIcon {
                                        anchors.centerIn: parent
                                        sourceName: addInput.text.trim() === "" ? "ic_content_paste" : "ic_add"
                                        tintColor: colors.onPrimary
                                        iconSize: 18
                                    }

                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: {
                                            if (addInput.text.trim() === "") {
                                                var clip = chumpy.readClipboardText()
                                                if (clip.trim() !== "") addInput.text = clip
                                            } else {
                                                chumpy.addSubscriptionOrImport(addInput.text)
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Flow {
                            width: parent.width
                            spacing: 6

                            InfoChip {
                                value: strings.welcome_import_file || "Из файла"
                                iconName: "ic_upload_file"
                                compact: true
                                containerColor: colors.secondaryContainer
                                contentColor: colors.onSecondaryContainer
                                clickable: true
                                onClicked: importFileDlg.open()
                            }

                            InfoChip {
                                value: strings.welcome_scan_qr || "QR с экрана"
                                iconName: "ic_qr_code_scanner"
                                compact: true
                                containerColor: colors.secondaryContainer
                                contentColor: colors.onSecondaryContainer
                                clickable: true
                                onClicked: chumpy.scanQrFromScreen()
                            }

                            InfoChip {
                                value: strings.welcome_scan_qr_file || "QR из файла"
                                iconName: "ic_qr_code_scanner"
                                compact: true
                                containerColor: colors.surfaceContainerHigh
                                contentColor: colors.onSurface
                                clickable: true
                                onClicked: qrImgDlg.open()
                            }
                        }
                    }
                }
            }

            // Search + Sort + Ping All bar (responsive wrap on narrow tiling panes).
            Flow {
                width: parent.width
                spacing: 8

                Rectangle {
                    readonly property bool wrapControls: listView.width < 430
                    width: wrapControls ? parent.width : Math.max(120, parent.width - pingAllBtn.width - sortChip.width - 16)
                    height: 36
                    radius: 18
                    color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)

                    Row {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 8
                        spacing: 6

                        SvgIcon {
                            anchors.verticalCenter: parent.verticalCenter
                            sourceName: "ic_search"
                            tintColor: colors.onSurfaceVariant
                            iconSize: 16
                        }

                        TextField {
                            id: searchField
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.max(40, parent.width - 24)
                            placeholderText: strings.servers_search || "Поиск…"
                            placeholderTextColor: colors.onSurfaceVariant
                            color: colors.onSurface
                            font.pixelSize: 13
                            background: Item {}
                            onTextChanged: chumpy.setSearchQuery(text)
                            Connections {
                                target: chumpy
                                function onDataChanged() {
                                    if (!searchField.activeFocus && searchField.text !== chumpy.searchQuery) {
                                        searchField.text = chumpy.searchQuery
                                    }
                                }
                            }
                        }
                    }
                }

                InfoChip {
                    id: sortChip
                    readonly property var sortLabels: ({
                        "DEFAULT": strings.servers_sort_default || "по Конфигу",
                        "NAME": strings.servers_sort_name || "по Имени",
                        "PING": strings.servers_sort_ping || "по Пингу",
                        "LAST_USED": strings.servers_sort_last_used || "по Использованию"
                    })
                    value: sortLabels[chumpy.serversSort] || "по Конфигу"
                    iconName: "ic_sort"
                    containerColor: rgbaWithOpacity(colors.surfaceContainerHigh, root.surfaceOpacity)
                    contentColor: colors.onSurface
                    clickable: true
                    onClicked: {
                        var order = ["DEFAULT", "NAME", "PING", "LAST_USED"]
                        var next = order[(order.indexOf(chumpy.serversSort) + 1) % order.length]
                        chumpy.setServersSort(next)
                    }
                }

                InfoChip {
                    id: pingAllBtn
                    value: chumpy.isPinging ? "…" : (strings.servers_ping_all || "Пинг")
                    iconName: "ic_renew"
                    containerColor: rgbaWithOpacity(colors.secondaryContainer, root.surfaceOpacity)
                    contentColor: colors.onSecondaryContainer
                    clickable: true
                    onClicked: chumpy.pingAllServers()
                }
            }

            Flow {
                width: parent.width
                spacing: 6

                InfoChip {
                    value: (strings.servers_total || "Серверов:") + " " + chumpy.serversModel.length
                    compact: true
                    containerColor: rgbaWithOpacity(colors.surfaceContainerLow, root.surfaceOpacity)
                    contentColor: colors.onSurfaceVariant
                }

                InfoChip {
                    visible: chumpy.concealedCount > 0
                    value: (strings.servers_hidden_chip || "Скрыто:") + " " + chumpy.concealedCount
                    iconName: chumpy.revealConcealed ? "ic_visibility" : "ic_visibility_off"
                    compact: true
                    containerColor: rgbaWithOpacity(chumpy.revealConcealed ? colors.primaryContainer : colors.surfaceContainerLow, root.surfaceOpacity)
                    contentColor: chumpy.revealConcealed ? colors.onPrimaryContainer : colors.onSurfaceVariant
                    clickable: true
                    onClicked: chumpy.setRevealConcealed(!chumpy.revealConcealed)
                }
            }

            Item { width: 1; height: 4 }
        }

        // Empty state.
        Label {
            visible: listView.count === 0
            anchors.centerIn: parent
            text: (strings.servers_empty || "Нет серверов") + "\n" + (strings.servers_empty_hint || "")
            color: colors.onSurfaceVariant
            horizontalAlignment: Text.AlignHCenter
        }

        delegate: Item {
            id: rowRoot
            required property int index
            required property var modelData
            width: listView.width
            height: 70

            readonly property bool isFirst: index === 0
            readonly property bool isLast: index === listView.count - 1
            readonly property bool isSelected: modelData.selected === true
            readonly property bool isFocusedRow: root.keyboardActive && root.visible && index === root.keyboardIndex

            Rectangle {
                id: cardRect
                anchors.fill: parent
                color: rgbaWithOpacity(isSelected ? colors.secondaryContainer : colors.surfaceContainer, root.surfaceOpacity)
                topLeftRadius: isFirst ? 24 : 4
                topRightRadius: isFirst ? 24 : 4
                bottomLeftRadius: isLast ? 24 : 4
                bottomRightRadius: isLast ? 24 : 4
                border.width: isFocusedRow ? 2 : 0
                border.color: colors.primary
                opacity: modelData.concealed ? 0.55 : 1.0

                Behavior on color { ColorAnimation { duration: 160 } }

                Row {
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 12
                    spacing: 12

                    // Leading CookieBackdrop + Flag / Check!
                    Item {
                        width: 44
                        height: 44
                        anchors.verticalCenter: parent.verticalCenter

                        CookieBackdrop {
                            anchors.fill: parent
                            selected: isSelected
                            fillColor: isSelected ? colors.primary : colors.secondaryContainer
                            animated: isSelected && chumpy.tunnelState === "UP"
                            slowMotion: root.slowMotion
                        }

                        Text {
                            anchors.centerIn: parent
                            visible: (modelData.flag || "") !== "" && chumpy.uiSettings.flagStyle !== "GLOBE"
                            text: modelData.flag || ""
                            font.pixelSize: 20
                            font.family: chumpy.uiSettings.flagStyle === "TWEMOJI" ? "Twemoji" : ""
                        }

                        SvgIcon {
                            anchors.centerIn: parent
                            visible: (modelData.flag || "") === "" || chumpy.uiSettings.flagStyle === "GLOBE"
                            sourceName: isSelected ? "ic_check" : "ic_public"
                            tintColor: isSelected ? colors.onPrimary : colors.onSecondaryContainer
                            iconSize: 20
                        }
                    }

                    // Pin badge if pinned.
                    SvgIcon {
                        visible: modelData.pinned === true
                        anchors.verticalCenter: parent.verticalCenter
                        sourceName: "ic_keep"
                        tintColor: colors.primary
                        iconSize: 16
                    }

                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.max(60, parent.width - 170 - (modelData.pinned ? 28 : 0))
                        spacing: 2

                        Text {
                            width: parent.width
                            text: modelData.title
                            color: isSelected ? colors.onSecondaryContainer : colors.onSurface
                            font.pixelSize: 15
                            font.weight: isSelected ? Font.DemiBold : Font.Medium
                            elide: Text.ElideRight
                        }

                        Text {
                            width: parent.width
                            text: modelData.type + (modelData.endpoint ? (" · " + modelData.endpoint) : "")
                            color: colors.onSurfaceVariant
                            font.pixelSize: 12
                            elide: Text.ElideRight
                        }
                    }

                    // Ping pill.
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 58
                        horizontalAlignment: Text.AlignRight
                        text: modelData.pingMs >= 0 ? (modelData.pingMs + " ms") : "—"
                        color: modelData.pingMs >= 200 ? colors.error : (modelData.pingMs >= 0 ? colors.primary : colors.onSurfaceVariant)
                        font.pixelSize: 12
                        font.weight: Font.Medium
                    }

                    // Row Menu button.
                    Rectangle {
                        width: 32
                        height: 32
                        radius: 12
                        color: "transparent"
                        anchors.verticalCenter: parent.verticalCenter

                        Text {
                            anchors.centerIn: parent
                            text: "⋮"
                            color: colors.onSurfaceVariant
                            font.pixelSize: 18
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: rowMenu.open()
                        }
                    }
                }

                MouseArea {
                    anchors.fill: parent
                    anchors.rightMargin: 44
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    cursorShape: Qt.PointingHandCursor
                    onClicked: function(mouse) {
                        if (mouse.button === Qt.RightButton) {
                            rowMenu.open()
                        } else {
                            root.keyboardIndex = rowRoot.index
                            chumpy.selectProfile(modelData.id)
                        }
                    }
                    onPressAndHold: rowMenu.open()
                }

                component M3MenuItem: MenuItem {
                    id: mi
                    height: visible ? 38 : 0
                    implicitHeight: visible ? 38 : 0
                    contentItem: Text {
                        text: mi.text
                        color: mi.highlighted ? root.colors.onSecondaryContainer : root.colors.onSurface
                        font.pixelSize: 13
                        verticalAlignment: Text.AlignVCenter
                        leftPadding: 12
                        rightPadding: 12
                    }
                    background: Rectangle {
                        radius: 10
                        color: mi.highlighted ? root.colors.secondaryContainer : "transparent"
                    }
                }

                Menu {
                    id: rowMenu
                    onAboutToShow: root.activeRowMenu = rowMenu
                    onClosed: if (root.activeRowMenu === rowMenu) root.activeRowMenu = null
                    background: Rectangle {
                        implicitWidth: 185
                        radius: 16
                        color: root.colors.surfaceContainerHigh
                        border.width: 1
                        border.color: root.colors.outlineVariant
                    }
                    M3MenuItem {
                        text: modelData.pinned ? (strings.card_unpin || "Открепить") : (strings.card_pin || "Закрепить")
                        onTriggered: chumpy.toggleProfilePinned(modelData.id)
                    }
                    M3MenuItem {
                        text: strings.card_ping || "Пинг"
                        onTriggered: chumpy.pingServer(modelData.id)
                    }
                    M3MenuItem {
                        text: modelData.concealed ? (strings.card_show || "Показать") : (strings.card_hide || "Скрыть")
                        onTriggered: chumpy.toggleProfileConcealed(modelData.id)
                    }
                    M3MenuItem {
                        visible: modelData.hasSourceLink
                        text: strings.card_copy || "Копировать URL"
                        onTriggered: chumpy.copyText(modelData.sourceLink)
                    }
                    M3MenuItem {
                        visible: modelData.hasSourceLink
                        text: strings.card_qr || "QR-код"
                        onTriggered: chumpy.generateProfileQr(modelData.id)
                    }
                    M3MenuItem {
                        visible: modelData.isStandalone
                        text: strings.card_delete || "Удалить"
                        onTriggered: chumpy.deleteProfile(modelData.id)
                    }
                }
            }
        }
    }
}
