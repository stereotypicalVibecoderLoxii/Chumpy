import QtQuick
import QtQuick.Controls
import "Components"

Flickable {
    id: root
    property var colors: chumpy.colors
    property var strings: chumpy.strings
    property real surfaceOpacity: chumpy.uiSettings.surfaceOpacity || 1.0
    property real bottomReserve: 84

    readonly property var stats: chumpy.statsSnapshot
    property bool logsOpen: false

    contentHeight: col.implicitHeight + bottomReserve + 40
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    function rgbaWithOpacity(hex, alpha) {
        var c = Qt.color(hex)
        return Qt.rgba(c.r, c.g, c.b, alpha)
    }

    Connections {
        target: chumpy
        function onStateChanged() {
            trafficCanvas.requestPaint()
            lossCanvas.requestPaint()
            weekCanvas.requestPaint()
        }
        function onSettingsChanged() {
            trafficCanvas.requestPaint()
            lossCanvas.requestPaint()
            weekCanvas.requestPaint()
        }
    }

    Column {
        id: col
        width: root.width - (root.width < 400 ? 32 : 48)
        anchors.horizontalCenter: parent.horizontalCenter
        topPadding: 20
        spacing: 12

        // Frozen & loss chips.
        Flow {
            width: parent.width
            spacing: 6

            InfoChip {
                visible: chumpy.recentLossPercent >= 5.0
                value: (strings.stats_loss_warning || "Потери:") + " " + Math.round(chumpy.recentLossPercent) + "%"
                iconName: "ic_scan_delete"
                containerColor: rgbaWithOpacity(colors.errorContainer, root.surfaceOpacity)
                contentColor: colors.onErrorContainer
            }

            InfoChip {
                visible: chumpy.tunnelState !== "UP" && (stats.frozenAtText || "") !== ""
                value: stats.frozenAtText
                iconName: "ic_clock"
                containerColor: rgbaWithOpacity(colors.surfaceContainerLow, root.surfaceOpacity)
                contentColor: colors.onSurfaceVariant
            }
        }

        // 7-day traffic bar card.
        Rectangle {
            width: parent.width
            radius: 24
            color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
            implicitHeight: 200

            Column {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8

                Row {
                    width: parent.width
                    Text {
                        text: strings.stats_week || "Эта неделя"
                        color: colors.onSurface
                        font.pixelSize: 16
                        font.weight: Font.Medium
                        width: parent.width - weekTotTxt.width
                    }
                    Text {
                        id: weekTotTxt
                        text: (strings.stats_week_total || "Всего") + " " + (stats.weekTotalText || "0 B")
                        color: colors.primary
                        font.pixelSize: 13
                        font.weight: Font.Medium
                    }
                }

                Canvas {
                    id: weekCanvas
                    width: parent.width
                    height: 134
                    onWidthChanged: requestPaint()
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.clearRect(0, 0, width, height)
                        var days = root.stats.week || []
                        if (!days.length) return
                        var maxVal = 1
                        for (var i = 0; i < days.length; i++) {
                            if (days[i].total > maxVal) maxVal = days[i].total
                        }
                        var colW = width / days.length
                        var barW = Math.min(28, colW * 0.56)
                        var chartH = height - 24
                        for (var j = 0; j < days.length; j++) {
                            var d = days[j]
                            var frac = d.total / maxVal
                            var h = Math.max(4, frac * (chartH - 8))
                            var x = j * colW + (colW - barW) / 2
                            var y = chartH - h
                            ctx.fillStyle = colors.secondaryContainer.toString()
                            ctx.beginPath()
                            ctx.roundedRect(x, 4, barW, chartH - 4, 8, 8)
                            ctx.fill()

                            if (d.total > 0) {
                                ctx.fillStyle = colors.primary.toString()
                                ctx.beginPath()
                                ctx.roundedRect(x, y, barW, h, 8, 8)
                                ctx.fill()
                            }

                            ctx.fillStyle = colors.onSurfaceVariant.toString()
                            ctx.font = "11px " + (chumpy.activeFontFamily || "Inter")
                            ctx.textAlign = "center"
                            ctx.fillText(d.label, j * colW + colW / 2, height - 4)
                        }
                    }
                }
            }
        }

        // Live 15m Traffic Chart.
        Rectangle {
            width: parent.width
            radius: 24
            color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
            implicitHeight: 220

            Column {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8

                Row {
                    width: parent.width
                    Text {
                        text: strings.stats_traffic || "Трафик"
                        color: colors.onSurface
                        font.pixelSize: 16
                        font.weight: Font.Medium
                        width: parent.width - peakTxt.width
                    }
                    Text {
                        id: peakTxt
                        text: (strings.stats_window || "15 мин") + " · " + (stats.peakText || "0 B/s")
                        color: colors.onSurfaceVariant
                        font.pixelSize: 12
                    }
                }

                Flow {
                    width: parent.width
                    spacing: 16
                    Text {
                        text: "↓ " + (stats.rxSpeedText || "0 B/s") + " (" + (stats.sessionRxText || "0 B") + ")"
                        color: colors.primary
                        font.pixelSize: 12
                        font.weight: Font.Medium
                    }
                    Text {
                        text: "↑ " + (stats.txSpeedText || "0 B/s") + " (" + (stats.sessionTxText || "0 B") + ")"
                        color: colors.tertiary
                        font.pixelSize: 12
                        font.weight: Font.Medium
                    }
                }

                Canvas {
                    id: trafficCanvas
                    width: parent.width
                    height: 126
                    onWidthChanged: requestPaint()
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.clearRect(0, 0, width, height)
                        var samples = root.stats.samples || []
                        if (samples.length < 2) {
                            ctx.fillStyle = colors.onSurfaceVariant.toString()
                            ctx.font = "12px " + (chumpy.activeFontFamily || "Inter")
                            ctx.textAlign = "center"
                            ctx.fillText(strings.stats_waiting || "Ждём данных…", width / 2, height / 2)
                            return
                        }
                        var maxBps = 1024
                        for (var i = 0; i < samples.length; i++) {
                            var m = Math.max(samples[i].rx, samples[i].tx)
                            if (m > maxBps) maxBps = m
                        }

                        // Fill download area.
                        var prim = Qt.color(colors.primary)
                        ctx.fillStyle = Qt.rgba(prim.r, prim.g, prim.b, 0.22).toString()
                        ctx.beginPath()
                        ctx.moveTo(0, height)
                        for (var j = 0; j < samples.length; j++) {
                            var x = (j / (samples.length - 1)) * width
                            var y = height - 6 - (samples[j].rx / maxBps) * (height - 14)
                            ctx.lineTo(x, y)
                        }
                        ctx.lineTo(width, height)
                        ctx.closePath()
                        ctx.fill()

                        // Stroke download line.
                        ctx.strokeStyle = colors.primary.toString()
                        ctx.lineWidth = 2.5
                        ctx.beginPath()
                        for (var k = 0; k < samples.length; k++) {
                            var x2 = (k / (samples.length - 1)) * width
                            var y2 = height - 6 - (samples[k].rx / maxBps) * (height - 14)
                            if (k === 0) ctx.moveTo(x2, y2)
                            else ctx.lineTo(x2, y2)
                        }
                        ctx.stroke()

                        // Stroke upload line.
                        ctx.strokeStyle = colors.tertiary.toString()
                        ctx.lineWidth = 2.0
                        ctx.beginPath()
                        for (var u = 0; u < samples.length; u++) {
                            var x3 = (u / (samples.length - 1)) * width
                            var y3 = height - 6 - (samples[u].tx / maxBps) * (height - 14)
                            if (u === 0) ctx.moveTo(x3, y3)
                            else ctx.lineTo(x3, y3)
                        }
                        ctx.stroke()
                    }
                }
            }
        }

        // Packet loss 15m card.
        Rectangle {
            width: parent.width
            radius: 24
            color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
            implicitHeight: 150

            Column {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8

                Text {
                    text: strings.stats_loss || "Потери пакетов"
                    color: colors.onSurface
                    font.pixelSize: 16
                    font.weight: Font.Medium
                }

                Canvas {
                    id: lossCanvas
                    width: parent.width
                    height: 84
                    onWidthChanged: requestPaint()
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.clearRect(0, 0, width, height)
                        var buckets = root.stats.losses || []
                        if (!buckets.length) {
                            ctx.fillStyle = colors.onSurfaceVariant.toString()
                            ctx.font = "12px " + (chumpy.activeFontFamily || "Inter")
                            ctx.textAlign = "center"
                            ctx.fillText("0% · " + (strings.stats_waiting || "OK"), width / 2, height / 2)
                            return
                        }
                        var step = width / Math.max(1, buckets.length)
                        var bw = Math.max(4, Math.min(18, step * 0.6))
                        for (var i = 0; i < buckets.length; i++) {
                            var pct = Math.min(100, buckets[i].pct)
                            var h = Math.max(4, (pct / 100.0) * (height - 10))
                            ctx.fillStyle = (pct > 0 ? colors.error : colors.secondaryContainer).toString()
                            ctx.beginPath()
                            ctx.roundedRect(i * step + (step - bw) / 2, height - h, bw, h, 4, 4)
                            ctx.fill()
                        }
                    }
                }
            }
        }

        // Foldable Xray Core Logs.
        Rectangle {
            width: parent.width
            radius: 24
            color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
            implicitHeight: logCol.implicitHeight + 24

            Column {
                id: logCol
                anchors.fill: parent
                anchors.margins: 14
                spacing: 8

                Row {
                    width: parent.width
                    spacing: 8

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: strings.stats_core_logs || "Логи ядра"
                        color: colors.onSurface
                        font.pixelSize: 15
                        font.weight: Font.Medium
                        width: parent.width - copyLogChip.width - 42
                    }

                    InfoChip {
                        id: copyLogChip
                        visible: chumpy.coreLogs !== ""
                        value: strings.stats_copy || "Копировать"
                        iconName: "ic_content_copy"
                        compact: true
                        containerColor: colors.secondaryContainer
                        contentColor: colors.onSecondaryContainer
                        clickable: true
                        onClicked: chumpy.copyText(chumpy.coreLogs)
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.logsOpen ? "▲" : "▼"
                        color: colors.onSurfaceVariant
                        font.pixelSize: 14
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                root.logsOpen = !root.logsOpen
                                chumpy.setLogsOpen(root.logsOpen)
                            }
                        }
                    }
                }

                ScrollView {
                    visible: root.logsOpen
                    width: parent.width
                    height: 190
                    clip: true

                    TextArea {
                        width: parent.width
                        readOnly: true
                        text: chumpy.coreLogs !== "" ? chumpy.coreLogs : (strings.stats_core_logs_empty || "")
                        color: colors.onSurfaceVariant
                        font.family: "monospace"
                        font.pixelSize: 11
                        wrapMode: TextArea.Wrap
                        background: Rectangle {
                            radius: 14
                            color: colors.surfaceContainerLow
                        }
                    }
                }
            }
        }
    }
}
