// A button the arrows reach and Enter (the controller's A) presses; it shows focus in the accent colour.
import QtQuick
import QtQuick.Controls

Button {
    id: btn
    signal activated()
    onClicked: activated()
    Keys.onReturnPressed: activated()
    Keys.onEnterPressed: activated()
    readonly property int unit: Math.max(16, Math.round((Window.height > 0 ? Window.height : 800) / 42))
    font.pixelSize: unit * 0.85
    padding: unit * 0.5
    contentItem: Label { text: btn.text; font: btn.font; color: btn.activeFocus ? "#111111" : "#eef0f2"; horizontalAlignment: Text.AlignHCenter }
    background: Rectangle {
        implicitWidth: btn.unit * 9
        radius: btn.unit / 3
        color: btn.activeFocus ? "#f2b134" : "#1d2126"
        border.width: 1
        border.color: btn.activeFocus ? "#f2b134" : "#333a41"
    }
}
