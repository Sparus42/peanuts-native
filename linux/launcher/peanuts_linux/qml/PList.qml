// A list the arrows move through and Enter (the controller's A) picks from: items are {name, kind, ...}; picked(item) carries the one chosen.
import QtQuick
import QtQuick.Controls

ListView {
    id: lv
    signal picked(var item)
    clip: true
    keyNavigationWraps: false
    highlightMoveDuration: 60
    readonly property int unit: Math.max(16, Math.round((Window.height > 0 ? Window.height : 800) / 42))
    function pick() { if (currentIndex >= 0 && currentIndex < count) { keep = currentIndex; picked(model[currentIndex]) } }
    Keys.onReturnPressed: pick()
    Keys.onEnterPressed: pick()
    // the shoulder buttons: a page at a time
    Keys.onPressed: (event) => {
        var n = Math.max(1, Math.floor(height / (unit * 2)))
        if (event.key === Qt.Key_PageDown) { currentIndex = Math.min(count - 1, currentIndex + n); event.accepted = true }
        else if (event.key === Qt.Key_PageUp) { currentIndex = Math.max(0, currentIndex - n); event.accepted = true }
    }
    // a new folder starts at the top; a list that only changed (keepIndex) stays where it was
    property bool keepIndex: false
    property int keep: 0
    onModelChanged: currentIndex = keepIndex ? Math.min(keep, count - 1) : 0
    delegate: Rectangle {
        width: lv.width
        height: lv.unit * 1.9
        radius: lv.unit / 4
        property bool current: ListView.isCurrentItem && lv.activeFocus
        color: current ? "#f2b134" : (index % 2 ? "#1a1e22" : "#1d2126")
        Label {
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left; anchors.right: parent.right; anchors.leftMargin: lv.unit * 0.6; anchors.rightMargin: lv.unit * 0.6
            text: modelData.name
            elide: Text.ElideMiddle
            font.pixelSize: lv.unit * 0.85
            font.bold: modelData.kind === "use" || modelData.kind === "add"
            color: current ? "#111111" : (modelData.kind === "note" ? "#e2675a" : modelData.kind === "dir" || modelData.kind === "place" ? "#eef0f2" : "#f2d48a")
        }
        MouseArea { anchors.fill: parent; onClicked: { lv.currentIndex = index; lv.forceActiveFocus() }
                    onDoubleClicked: lv.pick() }
    }
}
