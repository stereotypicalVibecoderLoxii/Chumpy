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
    property int viewSpanSec: 300
    property int rewindSec: 0
    readonly property int maxWindowSec: Math.round((stats.windowMs || 300000) / 1000)

    contentHeight: col.implicitHeight + bottomReserve + 40
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    function rgbaWithOpacity(hex, alpha) {
        var c = Qt.color(hex)
        return Qt.rgba(c.r, c.g, c.b, alpha)
    }

    function viewEndMs() {
        var refMs = (chumpy.tunnelState === "UP" || !(stats.frozenAtMs > 0))
            ? (stats.nowMs || Date.now())
            : stats.frozenAtMs
        return refMs - rewindSec * 1000
    }

    function formatOffsetLabel(secBack) {
        if (secBack <= 0) return strings.stats_live || "Сейчас"
        var um = strings.stats_unit_m || "м"
        var us = strings.stats_unit_s || "с"
        var m = Math.floor(secBack / 60)
        var s = secBack % 60
        if (m > 0 && s > 0) return "-" + m + um + " " + s + us
        if (m > 0) return "-" + m + um
        return "-" + s + us
    }

    function repaintCharts() {
        trafficCanvas.requestPaint()
        lossCanvas.requestPaint()
        weekCanvas.requestPaint()
    }

    function paintAreaSeries(ctx, w, h, pts, valKey, maxVal, strokeHex, fillAlpha, valKey2, strokeHex2) {
        ctx.clearRect(0, 0, w, h)
        var spanMs = Math.max(10000, root.viewSpanSec * 1000)
        var vEnd = root.viewEndMs()
        var vStart = vEnd - spanMs
        var bucketMs = stats.bucketMs || 5000

        // Subtle baseline & mid grid.
        var gridClr = Qt.color(colors.outlineVariant || colors.onSurfaceVariant)
        ctx.strokeStyle = Qt.rgba(gridClr.r, gridClr.g, gridClr.b, 0.25).toString()
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.moveTo(0, h - 6); ctx.lineTo(w, h - 6)
        ctx.moveTo(0, Math.round(h / 2)); ctx.lineTo(w, Math.round(h / 2))
        ctx.stroke()

        var vis = []
        for (var i = 0; i < pts.length; i++) {
            var p = pts[i]
            if (p.ts >= vStart - bucketMs && p.ts <= vEnd + bucketMs) {
                vis.push(p)
            }
        }
        if (vis.length === 0) {
            ctx.fillStyle = colors.onSurfaceVariant.toString()
            ctx.font = "12px " + (chumpy.activeFontFamily || "Inter")
            ctx.textAlign = "center"
            ctx.fillText(strings.stats_waiting || "Ждём данных…", w / 2, h / 2)
            return
        }

        function xAt(ts) { return ((ts - vStart) / spanMs) * w }
        function yAt(v) { return h - 6 - (Math.min(maxVal, Math.max(0, v)) / maxVal) * (h - 14) }

        ctx.save()
        ctx.beginPath()
        ctx.rect(0, 0, w, h)
        ctx.clip()

        if (vis.length === 1) {
            var sx = xAt(vis[0].ts)
            var sy = yAt(vis[0][valKey] || 0)
            ctx.fillStyle = strokeHex
            ctx.beginPath()
            ctx.arc(sx, sy, 3.5, 0, Math.PI * 2)
            ctx.fill()
            if (valKey2 && strokeHex2) {
                var sy2 = yAt(vis[0][valKey2] || 0)
                ctx.fillStyle = strokeHex2
                ctx.beginPath()
                ctx.arc(sx, sy2, 3.0, 0, Math.PI * 2)
                ctx.fill()
            }
            ctx.restore()
            return
        }

        var clr = Qt.color(strokeHex)
        ctx.fillStyle = Qt.rgba(clr.r, clr.g, clr.b, fillAlpha).toString()
        ctx.beginPath()
        ctx.moveTo(xAt(vis[0].ts), h - 6)
        for (var j = 0; j < vis.length; j++) {
            ctx.lineTo(xAt(vis[j].ts), yAt(vis[j][valKey] || 0))
        }
        ctx.lineTo(xAt(vis[vis.length - 1].ts), h - 6)
        ctx.closePath()
        ctx.fill()

        ctx.strokeStyle = strokeHex
        ctx.lineWidth = 2.5
        ctx.beginPath()
        for (var k = 0; k < vis.length; k++) {
            var xk = xAt(vis[k].ts)
            var yk = yAt(vis[k][valKey] || 0)
            if (k === 0) ctx.moveTo(xk, yk)
            else ctx.lineTo(xk, yk)
        }
        ctx.stroke()

        if (valKey2 && strokeHex2) {
            ctx.strokeStyle = strokeHex2
            ctx.lineWidth = 2.0
            ctx.beginPath()
            for (var u = 0; u < vis.length; u++) {
                var xu = xAt(vis[u].ts)
                var yu = yAt(vis[u][valKey2] || 0)
                if (u === 0) ctx.moveTo(xu, yu)
                else ctx.lineTo(xu, yu)
            }
            ctx.stroke()
        }
        ctx.restore()
    }

    onViewSpanSecChanged: {
        var maxRew = Math.max(0, maxWindowSec - viewSpanSec)
        if (rewindSec > maxRew) rewindSec = maxRew
        repaintCharts()
    }
    onRewindSecChanged: repaintCharts()

    Connections {
        target: chumpy
        function onStateChanged() { root.repaintCharts() }
        function onSettingsChanged() { root.repaintCharts() }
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

        // 5m Window & Rewind Controls for Traffic + Packet Loss charts.
        Rectangle {
            width: parent.width
            radius: 20
            color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
            implicitHeight: timeCtrlCol.implicitHeight + 20

            Column {
                id: timeCtrlCol
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 12
                spacing: 6

                Row {
                    width: parent.width
                    spacing: 6

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: (strings.stats_rewind_back || "Отмотка") + " (" + (strings.stats_window || "5 мин") + ")"
                        color: colors.onSurface
                        font.pixelSize: 13
                        font.weight: Font.Medium
                        width: parent.width - zoomRow.width - 6
                    }

                    Row {
                        id: zoomRow
                        spacing: 4

                        Repeater {
                            model: [
                                { sec: 60, n: "1" },
                                { sec: 120, n: "2" },
                                { sec: 300, n: "5" }
                            ]
                            delegate: Rectangle {
                                width: 34; height: 24; radius: 12
                                color: root.viewSpanSec === modelData.sec ? colors.primaryContainer : colors.surfaceContainerHigh
                                Text {
                                    anchors.centerIn: parent
                                    text: modelData.n + (strings.stats_unit_m || "м")
                                    color: root.viewSpanSec === modelData.sec ? colors.onPrimaryContainer : colors.onSurfaceVariant
                                    font.pixelSize: 11
                                    font.weight: Font.Medium
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.viewSpanSec = modelData.sec
                                }
                            }
                        }

                        Rectangle {
                            width: liveLbl.implicitWidth + 14; height: 24; radius: 12
                            color: root.rewindSec === 0 ? colors.secondaryContainer : colors.primary
                            Text {
                                id: liveLbl
                                anchors.centerIn: parent
                                text: root.rewindSec > 0 ? (strings.stats_live || "Сейчас") : (strings.stats_oldest || "К началу")
                                color: root.rewindSec === 0 ? colors.onSecondaryContainer : colors.onPrimary
                                font.pixelSize: 11
                                font.weight: Font.Medium
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    if (root.rewindSec > 0) {
                                        root.rewindSec = 0
                                    } else {
                                        if (root.viewSpanSec >= root.maxWindowSec) root.viewSpanSec = 60
                                        root.rewindSec = Math.max(0, root.maxWindowSec - root.viewSpanSec)
                                    }
                                }
                            }
                        }
                    }
                }

                Row {
                    width: parent.width
                    spacing: 8
                    visible: root.viewSpanSec < root.maxWindowSec

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.formatOffsetLabel(root.rewindSec + root.viewSpanSec)
                        color: colors.onSurfaceVariant
                        font.pixelSize: 11
                        width: 44
                    }

                    Slider {
                        id: rewindSlider
                        width: parent.width - 104
                        from: 0
                        to: Math.max(5, root.maxWindowSec - root.viewSpanSec)
                        stepSize: 5
                        value: to - root.rewindSec
                        onMoved: root.rewindSec = Math.round(to - value)
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.formatOffsetLabel(root.rewindSec)
                        color: root.rewindSec > 0 ? colors.primary : colors.onSurfaceVariant
                        font.pixelSize: 11
                        horizontalAlignment: Text.AlignRight
                        width: 44
                    }
                }
            }
        }

        // Live 5m Traffic Chart.
        Rectangle {
            width: parent.width
            radius: 24
            color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
            implicitHeight: 236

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
                        text: (strings.stats_window || "5 мин") + " · " + (stats.peakText || "0 B/s")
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
                        var samples = root.stats.samples || []
                        var maxBps = 1024
                        for (var i = 0; i < samples.length; i++) {
                            var m = Math.max(samples[i].rx, samples[i].tx)
                            if (m > maxBps) maxBps = m
                        }
                        root.paintAreaSeries(
                            ctx, width, height, samples,
                            "rx", maxBps, colors.primary.toString(), 0.22,
                            "tx", colors.tertiary.toString()
                        )
                    }
                }

                Row {
                    width: parent.width
                    Text {
                        text: root.formatOffsetLabel(root.rewindSec + root.viewSpanSec)
                        color: colors.onSurfaceVariant
                        font.pixelSize: 10
                        width: parent.width / 2
                    }
                    Text {
                        text: root.formatOffsetLabel(root.rewindSec)
                        color: colors.onSurfaceVariant
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignRight
                        width: parent.width / 2
                    }
                }
            }
        }

        // Packet loss 5m chart (same time-scaled area+line diagram as traffic).
        Rectangle {
            width: parent.width
            radius: 24
            color: rgbaWithOpacity(colors.surfaceContainer, root.surfaceOpacity)
            implicitHeight: 226

            Column {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8

                Row {
                    width: parent.width
                    Text {
                        text: strings.stats_loss || "Потери пакетов"
                        color: colors.onSurface
                        font.pixelSize: 16
                        font.weight: Font.Medium
                        width: parent.width - lossPeakTxt.width
                    }
                    Text {
                        id: lossPeakTxt
                        text: (strings.stats_window || "5 мин") + " · " + (stats.peakLossText || "0%")
                        color: colors.onSurfaceVariant
                        font.pixelSize: 12
                    }
                }

                Flow {
                    width: parent.width
                    spacing: 16
                    Text {
                        text: (strings.stats_loss_now || "Сейчас") + ": " + (stats.curLossText || "0%")
                        color: (stats.curLoss || 0) > 0 ? colors.error : colors.primary
                        font.pixelSize: 12
                        font.weight: Font.Medium
                    }
                    Text {
                        text: (strings.stats_loss_probes || "Проверок") + ": " + (stats.lossProbes || 0) + ((stats.lossLost || 0) > 0 ? " (" + stats.lossLost + " ✕)" : "")
                        color: colors.onSurfaceVariant
                        font.pixelSize: 12
                    }
                }

                Canvas {
                    id: lossCanvas
                    width: parent.width
                    height: 116
                    onWidthChanged: requestPaint()
                    onPaint: {
                        var ctx = getContext("2d")
                        var buckets = root.stats.losses || []
                        var maxPct = 20.0
                        var hasLoss = false
                        for (var i = 0; i < buckets.length; i++) {
                            var pct = Math.min(100, Math.max(0, buckets[i].pct || 0))
                            if (pct > 0) hasLoss = true
                            if (pct > maxPct) maxPct = pct
                        }
                        var strokeHex = (hasLoss ? colors.error : colors.primary).toString()
                        root.paintAreaSeries(
                            ctx, width, height, buckets,
                            "pct", maxPct, strokeHex, hasLoss ? 0.22 : 0.12,
                            null, null
                        )
                    }
                }

                Row {
                    width: parent.width
                    Text {
                        text: root.formatOffsetLabel(root.rewindSec + root.viewSpanSec)
                        color: colors.onSurfaceVariant
                        font.pixelSize: 10
                        width: parent.width / 2
                    }
                    Text {
                        text: root.formatOffsetLabel(root.rewindSec)
                        color: colors.onSurfaceVariant
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignRight
                        width: parent.width / 2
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
