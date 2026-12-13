import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import "Components"

Popup {
    id: root
    modal: true
    anchors.centerIn: parent
    width: Math.min(620, parent ? parent.width - 32 : 560)
    height: Math.min(680, parent ? parent.height - 40 : 620)

    property var colors: chumpy.colors
    property var strings: chumpy.strings

    property bool enabledVal: false
    property string blockedText: ""
    property string directText: ""
    property string proxyText: ""
    property string geositeUrl: ""
    property string geoipUrl: ""
    property bool customGeosite: false
    property bool customGeoip: false
    property var stageOrder: ["BLOCKED", "DIRECT", "PROXY"]
    property var loadedSites: []
    property var loadedIps: []
    property string catError: ""
    property string catSearch: ""
    property string activeStageTarget: "DIRECT"

    function syncFromSettings() {
        var cr = chumpy.connSettings.customRouting || {}
        enabledVal = cr.enabled === true
        blockedText = cr.blockedText || ""
        directText = cr.directText || ""
        proxyText = cr.proxyText || ""
        geositeUrl = cr.geositeUrl || ""
        geoipUrl = cr.geoipUrl || ""
        customGeosite = cr.customGeosite === true
        customGeoip = cr.customGeoip === true
        stageOrder = cr.stageOrder ? cr.stageOrder.slice() : ["BLOCKED", "DIRECT", "PROXY"]
        catError = ""
        blockedArea.text = blockedText
        directArea.text = directText
        proxyArea.text = proxyText
        geositeField.text = geositeUrl
        geoipField.text = geoipUrl
        catSearchField.text = ""
        catSearch = ""
        chumpy.loadGeodataCategories(geositeUrl, geoipUrl, customGeosite, customGeoip)
    }

    function appendCategory(item) {
        if (activeStageTarget === "BLOCKED") {
            blockedText = (blockedText ? blockedText + "\n" : "") + item
            blockedArea.text = blockedText
        } else if (activeStageTarget === "DIRECT") {
            directText = (directText ? directText + "\n" : "") + item
            directArea.text = directText
        } else {
            proxyText = (proxyText ? proxyText + "\n" : "") + item
            proxyArea.text = proxyText
        }
    }

    onOpened: syncFromSettings()

    Connections {
        target: chumpy
        function onGeodataCategoriesReady(sites, ips, err) {
            root.loadedSites = sites
            root.loadedIps = ips
            root.catError = err || ""
        }
    }

    FileDialog {
        id: geositeDlg
        title: strings.cr_import_geosite || "Import geosite.dat"
        nameFilters: ["GeoData (*.dat)"]
        onAccepted: {
            if (chumpy.importGeodataFile("geosite", selectedFile.toString())) {
                customGeosite = true
                chumpy.loadGeodataCategories(geositeUrl, geoipUrl, true, customGeoip)
            }
        }
    }

    FileDialog {
        id: geoipDlg
        title: strings.cr_import_geoip || "Import geoip.dat"
        nameFilters: ["GeoData (*.dat)"]
        onAccepted: {
            if (chumpy.importGeodataFile("geoip", selectedFile.toString())) {
                customGeoip = true
                chumpy.loadGeodataCategories(geositeUrl, geoipUrl, customGeosite, true)
            }
        }
    }

    background: Rectangle {
        radius: 28
        color: colors.surfaceContainerHigh
        border.width: 1
        border.color: colors.outlineVariant
    }

    Column {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        Row {
            id: crHeader
            width: parent.width
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: strings.custom_routing_title || "Своя маршрутизация"
                color: colors.onSurface
                font.pixelSize: 18
                font.weight: Font.Medium
                width: parent.width - 56
                elide: Text.ElideRight
            }
            M3Switch {
                colors: root.colors
                checked: root.enabledVal
                onToggled: root.enabledVal = checked
            }
        }

        Flickable {
            width: parent.width
            height: Math.max(120, parent.height - crHeader.height - crFooter.height - 24)
            contentHeight: formCol.implicitHeight
            clip: true

            Column {
                id: formCol
                width: parent.width
                spacing: 10

                // Stage order controls.
                Text { text: strings.cr_stage_order || "Порядок стадий:"; color: colors.onSurfaceVariant; font.pixelSize: 12; width: parent.width; wrapMode: Text.WordWrap }
                Flow {
                    width: parent.width
                    spacing: 8
                    Repeater {
                        model: root.stageOrder
                        delegate: InfoChip {
                            required property int index
                            required property string modelData
                            value: (index + 1) + ". " + modelData + (index < 2 ? " ⇄" : "")
                            containerColor: modelData === root.activeStageTarget ? colors.primary : colors.secondaryContainer
                            contentColor: modelData === root.activeStageTarget ? colors.onPrimary : colors.onSecondaryContainer
                            clickable: true
                            onClicked: root.activeStageTarget = modelData
                            onLongClicked: {
                                if (index < 2) {
                                    var next = root.stageOrder.slice()
                                    var tmp = next[index]
                                    next[index] = next[index + 1]
                                    next[index + 1] = tmp
                                    root.stageOrder = next
                                }
                            }
                        }
                    }
                }

                Text { text: strings.custom_routing_blocked || "Блокировать"; color: colors.error; font.pixelSize: 13; font.weight: Font.Medium }
                TextArea {
                    id: blockedArea
                    width: parent.width; height: 76
                    onTextChanged: root.blockedText = text
                    placeholderText: "geosite:category-ads-all, example.com"
                    placeholderTextColor: colors.onSurfaceVariant
                    color: colors.onSurface
                    selectionColor: colors.primaryContainer
                    selectedTextColor: colors.onPrimaryContainer
                    wrapMode: TextArea.Wrap
                    background: Rectangle {
                        radius: 14
                        color: colors.surfaceContainerLow
                        border.width: blockedArea.activeFocus ? 2 : 1
                        border.color: blockedArea.activeFocus ? colors.primary : colors.outlineVariant
                    }
                }

                Text { text: strings.custom_routing_direct || "Напрямую"; color: colors.primary; font.pixelSize: 13; font.weight: Font.Medium }
                TextArea {
                    id: directArea
                    width: parent.width; height: 76
                    onTextChanged: root.directText = text
                    placeholderText: "geosite:category-ru, geoip:ru, 192.168.0.0/16"
                    placeholderTextColor: colors.onSurfaceVariant
                    color: colors.onSurface
                    selectionColor: colors.primaryContainer
                    selectedTextColor: colors.onPrimaryContainer
                    wrapMode: TextArea.Wrap
                    background: Rectangle {
                        radius: 14
                        color: colors.surfaceContainerLow
                        border.width: directArea.activeFocus ? 2 : 1
                        border.color: directArea.activeFocus ? colors.primary : colors.outlineVariant
                    }
                }

                Text { text: strings.custom_routing_proxy || "Через прокси"; color: colors.tertiary; font.pixelSize: 13; font.weight: Font.Medium }
                TextArea {
                    id: proxyArea
                    width: parent.width; height: 76
                    onTextChanged: root.proxyText = text
                    placeholderText: "geosite:youtube, domain:openai.com"
                    placeholderTextColor: colors.onSurfaceVariant
                    color: colors.onSurface
                    selectionColor: colors.primaryContainer
                    selectedTextColor: colors.onPrimaryContainer
                    wrapMode: TextArea.Wrap
                    background: Rectangle {
                        radius: 14
                        color: colors.surfaceContainerLow
                        border.width: proxyArea.activeFocus ? 2 : 1
                        border.color: proxyArea.activeFocus ? colors.primary : colors.outlineVariant
                    }
                }

                // Geodata presets & custom files.
                Flow {
                    width: parent.width
                    spacing: 8
                    M3Button { colors: root.colors; tonal: true; text: strings.cr_import_geosite || "Import geosite.dat"; onClicked: geositeDlg.open() }
                    M3Button { colors: root.colors; tonal: true; text: strings.cr_import_geoip || "Import geoip.dat"; onClicked: geoipDlg.open() }
                }

                M3TextField {
                    id: geositeField
                    width: parent.width
                    colors: root.colors
                    placeholderText: "geosite.dat HTTPS URL"
                    onTextChanged: root.geositeUrl = text
                }

                M3TextField {
                    id: geoipField
                    width: parent.width
                    colors: root.colors
                    placeholderText: "geoip.dat HTTPS URL"
                    onTextChanged: root.geoipUrl = text
                }

                Text {
                    visible: root.catError !== ""
                    width: parent.width
                    text: root.catError
                    color: colors.error
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }

                // Category quick-adder.
                M3TextField {
                    id: catSearchField
                    width: parent.width
                    colors: root.colors
                    placeholderText: strings.cr_search_cats || "Поиск категорий (например: RU, YOUTUBE, ADS)…"
                    onTextChanged: root.catSearch = text
                }

                Flow {
                    width: parent.width
                    spacing: 6
                    Repeater {
                        model: {
                            var q = root.catSearch.trim().toUpperCase()
                            var out = []
                            for (var i = 0; i < root.loadedSites.length && out.length < 24; i++) {
                                if (!q || root.loadedSites[i].indexOf(q) >= 0) out.push("geosite:" + root.loadedSites[i].toLowerCase())
                            }
                            for (var j = 0; j < root.loadedIps.length && out.length < 36; j++) {
                                if (!q || root.loadedIps[j].indexOf(q) >= 0) out.push("geoip:" + root.loadedIps[j].toLowerCase())
                            }
                            return out
                        }
                        delegate: InfoChip {
                            required property string modelData
                            value: "+ " + modelData
                            compact: true
                            containerColor: colors.secondaryContainer
                            contentColor: colors.onSecondaryContainer
                            clickable: true
                            onClicked: root.appendCategory(modelData)
                        }
                    }
                }
            }
        }

        Row {
            id: crFooter
            anchors.right: parent.right
            spacing: 10
            M3Button { colors: root.colors; tonal: true; text: strings.cancel || "Отмена"; onClicked: root.close() }
            M3Button {
                colors: root.colors
                text: strings.save || "Сохранить"
                onClicked: {
                    chumpy.saveCustomRouting({
                        enabled: root.enabledVal,
                        blockedText: root.blockedText,
                        directText: root.directText,
                        proxyText: root.proxyText,
                        customGeosite: root.customGeosite,
                        customGeoip: root.customGeoip,
                        geositeUrl: root.geositeUrl,
                        geoipUrl: root.geoipUrl,
                        stageOrder: root.stageOrder
                    })
                    root.close()
                }
            }
        }
    }
}
