import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import "Components"

Popup {
    id: root
    modal: true
    anchors.centerIn: parent
    width: Math.min(540, parent ? parent.width - 32 : 480)
    height: Math.min(620, parent ? parent.height - 40 : 560)

    property var colors: chumpy.colors
    property var strings: chumpy.strings
    readonly property var ui: chumpy.uiSettings

    FileDialog {
        id: wpDlg
        title: strings.settings_wallpapers || "Choose Wallpaper"
        nameFilters: ["Images (*.png *.jpg *.jpeg *.webp *.gif)"]
        onAccepted: chumpy.pickWallpaper(selectedFile.toString())
    }

    background: Rectangle {
        radius: 28
        color: colors.surfaceContainerHigh
    }

    Column {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        Text {
            text: strings.settings_wallpapers || "Обои"
            color: colors.onSurface
            font.pixelSize: 18
            font.weight: Font.Medium
        }

        Row {
            spacing: 8
            Button { text: chumpy.wallpaperUrl ? "Сменить" : "Выбрать"; onClicked: wpDlg.open() }
            Button { visible: chumpy.wallpaperUrl !== ""; text: "Убрать"; onClicked: chumpy.clearWallpaper() }
        }

        // Wallpaper extracted Monet accents!
        Row {
            visible: chumpy.wallpaperHues.length > 0
            spacing: 8
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: "Палитра обоев:"
                color: colors.onSurfaceVariant
                font.pixelSize: 12
            }
            Repeater {
                model: chumpy.wallpaperHues
                delegate: Rectangle {
                    required property int index
                    required property real modelData
                    readonly property string accKey: "WALLPAPER_" + (index + 1)
                    width: 34; height: 34; radius: 17
                    color: Qt.hsla(modelData / 360.0, 0.72, 0.55, 1.0)
                    border.width: ui.accent === accKey ? 3 : 0
                    border.color: colors.onSurface
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: chumpy.updateUiSetting("accent", accKey)
                    }
                }
            }
        }

        Flickable {
            width: parent.width
            height: parent.height - 150
            contentHeight: wpForm.implicitHeight
            clip: true

            Column {
                id: wpForm
                width: parent.width
                spacing: 10

                Text { text: "Затемнение (Главная): " + Math.round((ui.wallpaperDim || 0.4) * 100) + "%"; color: colors.onSurface; font.pixelSize: 13 }
                Slider {
                    width: parent.width; from: 0.0; to: 1.0; value: ui.wallpaperDim || 0.4
                    onMoved: chumpy.updateUiSetting("wallpaperDim", value)
                }

                Text { text: "Затемнение (другие экраны): " + Math.round((ui.wallpaperDimScreens || 0.5) * 100) + "%"; color: colors.onSurface; font.pixelSize: 13 }
                Slider {
                    width: parent.width; from: 0.0; to: 1.0; value: ui.wallpaperDimScreens || 0.5
                    onMoved: chumpy.updateUiSetting("wallpaperDimScreens", value)
                }

                Text { text: "Размытие вне Главной: " + Math.round((ui.wallpaperBlur || 0.25) * 100) + "%"; color: colors.onSurface; font.pixelSize: 13 }
                Slider {
                    width: parent.width; from: 0.0; to: 1.0; value: ui.wallpaperBlur || 0.25
                    onMoved: chumpy.updateUiSetting("wallpaperBlur", value)
                }

                Text { text: "Непрозрачность карточек: " + Math.round((ui.surfaceOpacity || 1.0) * 100) + "%"; color: colors.onSurface; font.pixelSize: 13 }
                Slider {
                    width: parent.width; from: 0.30; to: 1.0; value: ui.surfaceOpacity || 1.0
                    onMoved: chumpy.updateUiSetting("surfaceOpacity", value)
                }

                Text { text: "Масштаб: " + (ui.wallpaperUserScale || 1.0).toFixed(2) + "x"; color: colors.onSurface; font.pixelSize: 13 }
                Slider {
                    width: parent.width; from: 1.0; to: 3.0; value: ui.wallpaperUserScale || 1.0
                    onMoved: chumpy.updateUiSetting("wallpaperUserScale", value)
                }

                CheckBox {
                    text: "Чёрно-белые обои при отключённом VPN"
                    checked: ui.grayscaleOffline === true
                    onToggled: chumpy.updateUiSetting("grayscaleOffline", checked)
                }

                CheckBox {
                    text: "Тёмный текст поверх обоев на Главной"
                    checked: ui.wallpaperTextDark === true
                    onToggled: chumpy.updateUiSetting("wallpaperTextDark", checked)
                }
            }
        }

        Button {
            anchors.right: parent.right
            text: strings.close || "Закрыть"
            onClicked: root.close()
        }
    }
}
