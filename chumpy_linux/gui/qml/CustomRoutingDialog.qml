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
        chumpy.loadGeodataCategories(geositeUrl, geoipUrl, customGeosite, customGeoip)
    }

    onOpened: syncFromSettings()

    Connections {
        target: chumpy
        function onGeodataCategoriesReady(sites, ips, err) {
            root.loadedSites = sites
            root.loadedIps = ips
        }
    }

    FileDialog {
        id: geositeDlg
        title: "Import geosite.dat"
        nameFilters: ["GeoData (*.dat)"]
        onAccepted: {
            chumpy.importGeodataFile("geosite", selectedFile.toString())
            customGeosite = true
            chumpy.loadGeodataCategories(geositeUrl, geoipUrl, true, customGeoip)
        }
    }

    FileDialog {
        id: geoipDlg
        title: "Import geoip.dat"
        nameFilters: ["GeoData (*.dat)"]
        onAccepted: {
            chumpy.importGeodataFile("geoip", selectedFile.toString())
            customGeoip = true
            chumpy.loadGeodataCategories(geositeUrl, geoipUrl, customGeosite, true)
        }
    }

    background: Rectangle {
        radius: 28
        color: colors.surfaceContainerHigh
    }

    Column {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        Row {
            width: parent.width
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: strings.custom_routing_title || "Своя маршрутизация"
                color: colors.onSurface
                font.pixelSize: 18
                font.weight: Font.Medium
                width: parent.width - 110
            }
            Switch {
                checked: root.enabledVal
                onToggled: root.enabledVal = checked
            }
        }

        Flickable {
            width: parent.width
            height: parent.height - 96
            contentHeight: formCol.implicitHeight
            clip: true

            Column {
                id: formCol
                width: parent.width
                spacing: 10

                // Stage order controls.
                Text { text: "Порядок стадий:"; color: colors.onSurfaceVariant; font.pixelSize: 12 }
                Row {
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
                    width: parent.width; height: 76
                    text: root.blockedText
                    onTextChanged: root.blockedText = text
                    placeholderText: "geosite:category-ads-all, example.com"
                    color: colors.onSurface
                    background: Rectangle { radius: 14; color: colors.surfaceContainer }
                }

                Text { text: strings.custom_routing_direct || "Напрямую"; color: colors.primary; font.pixelSize: 13; font.weight: Font.Medium }
                TextArea {
                    width: parent.width; height: 76
                    text: root.directText
                    onTextChanged: root.directText = text
                    placeholderText: "geosite:category-ru, geoip:ru, 192.168.0.0/16"
                    color: colors.onSurface
                    background: Rectangle { radius: 14; color: colors.surfaceContainer }
                }

                Text { text: strings.custom_routing_proxy || "Через прокси"; color: colors.tertiary; font.pixelSize: 13; font.weight: Font.Medium }
                TextArea {
                    width: parent.width; height: 76
                    text: root.proxyText
                    onTextChanged: root.proxyText = text
                    placeholderText: "geosite:youtube, domain:openai.com"
                    color: colors.onSurface
                    background: Rectangle { radius: 14; color: colors.surfaceContainer }
                }

                // Geodata presets & custom files.
                Row {
                    spacing: 8
                    Button { text: "Import geosite.dat"; onClicked: geositeDlg.open() }
                    Button { text: "Import geoip.dat"; onClicked: geoipDlg.open() }
                }

                TextField {
                    width: parent.width
                    placeholderText: "geosite.dat HTTPS URL"
                    text: root.geositeUrl
                    onTextChanged: root.geositeUrl = text
                    color: colors.onSurface
                }

                TextField {
                    width: parent.width
                    placeholderText: "geoip.dat HTTPS URL"
                    text: root.geoipUrl
                    onTextChanged: root.geoipUrl = text
                    color: colors.onSurface
                }

                // Category quick-adder.
                TextField {
                    width: parent.width
                    placeholderText: "Поиск категорий (например: RU, YOUTUBE, ADS)…"
                    text: root.catSearch
                    onTextChanged: root.catSearch = text
                    color: colors.onSurface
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
                            onClicked: {
                                if (root.activeStageTarget === "BLOCKED") root.blockedText = (root.blockedText ? root.blockedText + "\n" : "") + modelData
                                else if (root.activeStageTarget === "DIRECT") root.directText = (root.directText ? root.directText + "\n" : "") + modelData
                                else root.proxyText = (root.proxyText ? root.proxyText + "\n" : "") + modelData
                            }
                        }
                    }
                }
            }
        }

        Row {
            anchors.right: parent.right
            spacing: 10
            Button { text: strings.cancel || "Отмена"; onClicked: root.close() }
            Button {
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
