// Ready-to-use Quickshell pill widget for Chumpy VPN
// Polls `chumpyctl status --json` and lets you left-click to toggle, right-click to cycle mode, middle-click to raise GUI.
import QtQuick
import Quickshell.Io

Rectangle {
    id: pill
    property string vpnState: "DOWN"
    property string vpnMode: "TUN"
    property string vpnServer: ""
    property int vpnPing: -1
    readonly property bool isUp: vpnState === "UP"

    implicitWidth: row.implicitWidth + 20
    implicitHeight: 28
    radius: 14
    color: isUp ? "#234A7C" : "#25262E"

    Process {
        id: statusProc
        command: ["chumpyctl", "status", "--json"]
        running: true
        stdout: SplitParser {
            onRead: data => {
                try {
                    const obj = JSON.parse(data)
                    pill.vpnState = obj.state || "DOWN"
                    pill.vpnMode = obj.mode || "TUN"
                    pill.vpnServer = obj.server || ""
                    pill.vpnPing = obj.ping_ms !== null && obj.ping_ms !== undefined ? obj.ping_ms : -1
                } catch (e) {}
            }
        }
    }

    Timer {
        interval: 2000
        running: true
        repeat: true
        onTriggered: statusProc.running = true
    }

    Process { id: actionProc }

    Row {
        id: row
        anchors.centerIn: parent
        spacing: 6

        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: 8
            height: 8
            radius: 4
            color: pill.isUp ? "#6FACED" : "#8E9199"
        }

        Text {
            anchors.verticalCenter: parent.verticalCenter
            color: "#FFFFFF"
            font.pixelSize: 12
            font.weight: Font.Medium
            text: {
                if (!pill.isUp) return "VPN Off [" + pill.vpnMode + "]"
                let p = pill.vpnPing >= 0 ? (" · " + pill.vpnPing + "ms") : ""
                return (pill.vpnServer || "VPN") + " [" + pill.vpnMode + "]" + p
            }
        }
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        onClicked: mouse => {
            if (mouse.button === Qt.LeftButton) {
                actionProc.command = ["chumpyctl", "toggle"]
            } else if (mouse.button === Qt.RightButton) {
                let next = pill.vpnMode === "TUN" ? "proxy" : (pill.vpnMode === "PROXY" ? "mixed" : "tun")
                actionProc.command = ["chumpyctl", "mode", next]
            } else {
                actionProc.command = ["chumpyctl", "show"]
            }
            actionProc.running = true
        }
    }
}
