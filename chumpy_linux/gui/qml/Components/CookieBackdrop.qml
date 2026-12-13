import QtQuick
import QtQuick.Window

Canvas {
    id: root
    property bool selected: false
    property color fillColor: "#E8DEF8"
    property bool animated: true
    property bool slowMotion: false

    property real morphProgress: selected ? 1.0 : 0.0
    property real spinAngle: 0.0
    readonly property bool hostVisible: root.Window.window ? root.Window.window.visible : true

    Behavior on morphProgress {
        NumberAnimation {
            duration: root.slowMotion ? 760 : 380
            easing.type: Easing.OutBack
            easing.overshoot: 1.35
        }
    }

    NumberAnimation on spinAngle {
        from: 0.0
        to: 360.0
        duration: root.slowMotion ? 24000 : 12000
        loops: Animation.Infinite
        running: root.visible && root.hostVisible && root.animated && (root.selected || root.morphProgress > 0.01)
    }

    onMorphProgressChanged: requestPaint()
    onSpinAngleChanged: requestPaint()
    onFillColorChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.clearRect(0, 0, width, height)
        var cx = width / 2.0
        var cy = height / 2.0
        var baseR = Math.min(width, height) / 2.0 - 1.5
        if (baseR <= 1) return

        ctx.fillStyle = fillColor.toString()
        ctx.beginPath()

        if (morphProgress <= 0.005) {
            ctx.arc(cx, cy, baseR * 0.92, 0, Math.PI * 2)
        } else {
            var lobes = 9
            var steps = 90
            var rot = (spinAngle * Math.PI / 180.0) * morphProgress
            var amp = 0.115 * morphProgress
            for (var i = 0; i <= steps; i++) {
                var t = (i / steps) * Math.PI * 2.0
                var wave = Math.cos(lobes * (t - rot))
                // Soft scalloped cookie profile: rounded outer peaks and smooth valleys.
                var r = baseR * (0.91 + amp * (0.55 * wave + 0.45 * Math.pow((wave + 1) * 0.5, 1.6) - 0.2))
                var x = cx + r * Math.cos(t)
                var y = cy + r * Math.sin(t)
                if (i === 0) ctx.moveTo(x, y)
                else ctx.lineTo(x, y)
            }
            ctx.closePath()
        }
        ctx.fill()
    }
}
