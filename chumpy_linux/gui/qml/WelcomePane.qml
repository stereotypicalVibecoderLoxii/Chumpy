import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Window
import "Components"

Item {
    id: root
    property var colors: chumpy.colors
    property var strings: chumpy.strings
    readonly property bool hostVisible: root.Window.window ? root.Window.window.visible : true

    FileDialog {
        id: importFileDialog
        title: strings.welcome_import_file || "Import file"
        onAccepted: chumpy.importFromFile(selectedFile.toString())
    }

    FileDialog {
        id: qrFileDialog
        title: strings.welcome_scan_qr_file || "QR image"
        nameFilters: ["Images (*.png *.jpg *.jpeg *.webp *.bmp)"]
        onAccepted: chumpy.scanQrFromFile(selectedFile.toString())
    }

    Column {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 28
        spacing: 16

        // Hero mark + waving hand.
        Row {
            spacing: 14

            SvgIcon {
                sourceName: "ic_chumpy_mark"
                tintColor: colors.primary
                iconSize: 48
            }

            SvgIcon {
                id: waveHand
                sourceName: "ic_waving_hand"
                tintColor: colors.primary
                iconSize: 38
                anchors.verticalCenter: parent.verticalCenter

                SequentialAnimation on rotationAngle {
                    loops: Animation.Infinite
                    running: root.visible && root.hostVisible
                    NumberAnimation { from: -12; to: 18; duration: 420; easing.type: Easing.InOutSine }
                    NumberAnimation { from: 18; to: -12; duration: 420; easing.type: Easing.InOutSine }
                }
            }
        }

        Text {
            width: parent.width
            text: strings.welcome_title || "Привет, незнакомец!"
            color: colors.onSurface
            font.pixelSize: 34
            font.weight: Font.Medium
            wrapMode: Text.WordWrap
        }

        Text {
            width: parent.width
            text: strings.welcome_subtitle || ""
            color: colors.onSurfaceVariant
            font.pixelSize: 15
            wrapMode: Text.WordWrap
        }

        // Quick import action chips (File, Screen QR, Image QR).
        Flow {
            width: parent.width
            spacing: 8

            InfoChip {
                value: strings.welcome_import_file || "Из файла"
                iconName: "ic_upload_file"
                containerColor: colors.secondaryContainer
                contentColor: colors.onSecondaryContainer
                clickable: true
                onClicked: importFileDialog.open()
            }

            InfoChip {
                value: strings.welcome_scan_qr || "QR с экрана"
                iconName: "ic_qr_code_scanner"
                containerColor: colors.secondaryContainer
                contentColor: colors.onSecondaryContainer
                clickable: true
                onClicked: chumpy.scanQrFromScreen()
            }

            InfoChip {
                value: strings.welcome_scan_qr_file || "QR из файла"
                iconName: "ic_qr_code_scanner"
                containerColor: colors.surfaceContainerHigh
                contentColor: colors.onSurface
                clickable: true
                onClicked: qrFileDialog.open()
            }
        }

        // Submit / Paste row.
        Rectangle {
            width: parent.width
            height: 64
            radius: 24
            color: colors.surfaceContainer

            Row {
                anchors.fill: parent
                anchors.leftMargin: 16
                anchors.rightMargin: 8
                spacing: 8

                TextField {
                    id: inputField
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - actionTile.width - 16
                    placeholderText: strings.welcome_placeholder || ""
                    placeholderTextColor: colors.onSurfaceVariant
                    color: colors.onSurface
                    font.pixelSize: 14
                    background: Item {}
                    onAccepted: {
                        if (text.trim() !== "") chumpy.addSubscriptionOrImport(text)
                    }
                }

                Rectangle {
                    id: actionTile
                    anchors.verticalCenter: parent.verticalCenter
                    width: 48
                    height: 48
                    radius: 16
                    color: chumpy.isUpdating ? colors.surfaceContainerHighest : colors.primary

                    SvgIcon {
                        anchors.centerIn: parent
                        sourceName: inputField.text.trim() === "" ? "ic_content_paste" : "ic_arrow_forward"
                        tintColor: chumpy.isUpdating ? colors.onSurfaceVariant : colors.onPrimary
                        iconSize: 22
                    }

                    MouseArea {
                        anchors.fill: parent
                        enabled: !chumpy.isUpdating
                        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: {
                            if (inputField.text.trim() === "") {
                                var clip = chumpy.readClipboardText()
                                if (clip.trim() !== "") {
                                    inputField.text = clip
                                }
                            } else {
                                chumpy.addSubscriptionOrImport(inputField.text)
                            }
                        }
                    }
                }
            }
        }
    }
}
