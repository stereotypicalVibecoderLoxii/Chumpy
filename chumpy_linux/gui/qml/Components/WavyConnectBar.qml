import QtQuick
import QtQuick.Window

Canvas {
    id: root
    property string tunnelState: "DOWN"
    property color waveColor: "#FFFFFF"
    property color trackColor: "#4DFFFFFF"
    property bool slowMotion: false

    property real fillProgress: (tunnelState === "UP" || tunnelState === "CONNECTING") ? 1.0 : 0.0
    property real phase: 0.0
    readonly property bool hostVisible: root.Window.window ? root.Window.window.visible : true

    Behavior on fillProgress {
        NumberAnimation {
            duration: root.slowMotion ? 850 : 420
            easing.type: Easing.OutBack
            easing.overshoot: 0.7
        }
    }

    NumberAnimation on phase {
        from: 0.0
        to: 1.0
        duration: root.slowMotion ? 3200 : 1600
        loops: Animation.Infinite
        running: root.visible && root.hostVisible && root.fillProgress > 0.002
    }

    onFillProgressChanged: requestPaint()
    onPhaseChanged: requestPaint()
    onWaveColorChanged: requestPaint()
    onTrackColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.clearRect(0, 0, width, height)
        if (width <= 8 || height <= 4) return

        var cy = height / 2.0
        var strokePx = 6.0
        var amp = 5.0
        var wavelength = 28.0
        var gap = 4.0
        var inset = strokePx / 2.0
        var phasePx = phase * wavelength

        function drawFlat(x0, x1) {
            var sx = Math.max(x0, inset)
            var ex = Math.min(x1, width - inset)
            if (ex - sx <= 1.0) return
            ctx.beginPath()
            ctx.strokeStyle = trackColor.toString()
            ctx.lineWidth = strokePx
            ctx.lineCap = "round"
            ctx.moveTo(sx, cy)
            ctx.lineTo(ex, cy)
            ctx.stroke()
        }

        function drawWave(x0, x1) {
            var sx = Math.max(x0, inset)
            var ex = Math.min(x1, width - inset)
            if (ex - sx <= 1.0) return
            ctx.beginPath()
            ctx.strokeStyle = waveColor.toString()
            ctx.lineWidth = strokePx
            ctx.lineCap = "round"
            ctx.lineJoin = "round"
            var step = wavelength / 14.0
            var x = sx
            var y = cy + amp * Math.sin(2.0 * Math.PI * (x + phasePx) / wavelength)
            ctx.moveTo(x, y)
            while (x < ex) {
                x = Math.min(x + step, ex)
                y = cy + amp * Math.sin(2.0 * Math.PI * (x + phasePx) / wavelength)
                ctx.lineTo(x, y)
            }
            ctx.stroke()
        }

        if (fillProgress >= 0.998) {
            drawWave(0, width)
        } else if (fillProgress <= 0.002) {
            drawFlat(0, width)
        } else if (tunnelState === "DISCONNECTING") {
            var left = width * (1.0 - fillProgress)
            drawFlat(0, left - gap)
            drawWave(left, width)
        } else {
            var right = width * fillProgress
            drawFlat(right + gap, width)
            drawWave(0, right)
        }
    }
}
