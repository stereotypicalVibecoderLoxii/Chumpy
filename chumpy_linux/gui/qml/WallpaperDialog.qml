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
        border.width: 1
        border.color: colors.outlineVariant
    }

    Column {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 10

        Column {
            id: wpHeaderCol
            width: parent.width
            spacing: 10

            Text {
                text: strings.settings_wallpapers || "Обои"
                color: colors.onSurface
                font.pixelSize: 18
                font.weight: Font.Medium
            }

            Row {
                spacing: 8
                M3Button {
                    colors: root.colors
                    text: chumpy.wallpaperUrl ? (strings.wp_change || "Сменить") : (strings.wp_choose || "Выбрать")
                    onClicked: wpDlg.open()
                }
                M3Button {
                    colors: root.colors
                    tonal: true
                    visible: chumpy.wallpaperUrl !== ""
                    text: strings.wp_remove || "Убрать"
                    onClicked: chumpy.clearWallpaper()
                }
            }

            // Wallpaper extracted Monet accents!
            Flow {
                visible: chumpy.wallpaperHues.length > 0
                width: parent.width
                spacing: 8
                Text {
                    text: strings.wp_palette || "Палитра обоев:"
                    color: colors.onSurfaceVariant
                    font.pixelSize: 12
                }
                Repeater {
                    model: chumpy.wallpaperHues
                    delegate: Rectangle {
                        required property int index
                        required property real modelData
                        readonly property string accKey: "WALLPAPER_" + (index + 1)
                        width: 32; height: 32; radius: 16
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
        }

        Flickable {
            width: parent.width
            height: Math.max(120, parent.height - wpHeaderCol.height - wpCloseBtn.height - 20)
            contentHeight: wpForm.implicitHeight
            clip: true

            Column {
                id: wpForm
                width: parent.width
                spacing: 8

                readonly property real dimHomeVal: ui.wallpaperDim !== undefined ? ui.wallpaperDim : 0.4
                readonly property real dimScreensVal: ui.wallpaperDimScreens !== undefined ? ui.wallpaperDimScreens : 0.5
                readonly property real blurVal: ui.wallpaperBlur !== undefined ? ui.wallpaperBlur : 0.25
                readonly property real opacityVal: ui.surfaceOpacity !== undefined ? ui.surfaceOpacity : 1.0
                readonly property real scaleVal: ui.wallpaperUserScale !== undefined ? ui.wallpaperUserScale : 1.0

                Text { text: (strings.wp_dim_home || "Затемнение (Главная):") + " " + Math.round(wpForm.dimHomeVal * 100) + "%"; color: colors.onSurface; font.pixelSize: 13 }
                M3Slider {
                    width: parent.width; from: 0.0; to: 1.0; value: wpForm.dimHomeVal; colors: root.colors
                    onMoved: chumpy.updateUiSetting("wallpaperDim", value)
                }

                Text { text: (strings.wp_dim_screens || "Затемнение (другие экраны):") + " " + Math.round(wpForm.dimScreensVal * 100) + "%"; color: colors.onSurface; font.pixelSize: 13 }
                M3Slider {
                    width: parent.width; from: 0.0; to: 1.0; value: wpForm.dimScreensVal; colors: root.colors
                    onMoved: chumpy.updateUiSetting("wallpaperDimScreens", value)
                }

                Text { text: (strings.wp_blur_screens || "Размытие вне Главной:") + " " + Math.round(wpForm.blurVal * 100) + "%"; color: colors.onSurface; font.pixelSize: 13 }
                M3Slider {
                    width: parent.width; from: 0.0; to: 1.0; value: wpForm.blurVal; colors: root.colors
                    onMoved: chumpy.updateUiSetting("wallpaperBlur", value)
                }

                Text { text: (strings.wp_card_opacity || "Непрозрачность карточек:") + " " + Math.round(wpForm.opacityVal * 100) + "%"; color: colors.onSurface; font.pixelSize: 13 }
                M3Slider {
                    width: parent.width; from: 0.30; to: 1.0; value: wpForm.opacityVal; colors: root.colors
                    onMoved: chumpy.updateUiSetting("surfaceOpacity", value)
                }

                Text { text: (strings.wp_scale || "Масштаб:") + " " + wpForm.scaleVal.toFixed(2) + "x"; color: colors.onSurface; font.pixelSize: 13 }
                M3Slider {
                    width: parent.width; from: 1.0; to: 3.0; value: wpForm.scaleVal; colors: root.colors
                    onMoved: chumpy.updateUiSetting("wallpaperUserScale", value)
                }

                M3CheckBox {
                    width: parent.width
                    colors: root.colors
                    text: strings.wp_grayscale_offline || "Чёрно-белые обои при отключённом VPN"
                    checked: ui.grayscaleOffline === true
                    onToggled: chumpy.updateUiSetting("grayscaleOffline", checked)
                }

                M3CheckBox {
                    width: parent.width
                    colors: root.colors
                    text: strings.wp_dark_text_home || "Тёмный текст поверх обоев на Главной"
                    checked: ui.wallpaperTextDark === true
                    onToggled: chumpy.updateUiSetting("wallpaperTextDark", checked)
                }
            }
        }

        M3Button {
            id: wpCloseBtn
            anchors.right: parent.right
            colors: root.colors
            tonal: true
            text: strings.close || "Закрыть"
            onClicked: root.close()
        }
    }
}
