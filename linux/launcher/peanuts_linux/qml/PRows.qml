// A list of setting-like rows the arrows move through and Enter (the controller's A) picks from. Each row is {id, title, value, tone, help,
// group, opens, primary}: the title on the left, its value on the right (in its tone's colour), a › when it opens a page, its help under it while
// it is chosen; rows of a group sit under the group's heading. Every row is as wide as the list, so their edges line up whatever the text.
import QtQuick
import QtQuick.Controls

ListView {
    id: lv
    required property var ui
    signal picked(var row)
    clip: true
    keyNavigationWraps: false
    highlightMoveDuration: 60
    spacing: ui.pad * 0.3
    // the list is made again when what it shows changes: stay on the same row
    property int keep: 0
    onModelChanged: currentIndex = Math.max(0, Math.min(keep, (model ? model.length : 0) - 1))
    function pick() { if (currentIndex >= 0 && currentIndex < count) { keep = currentIndex; picked(model[currentIndex]) } }
    Keys.onReturnPressed: pick()
    Keys.onEnterPressed: pick()
    function toneColor(t) { return t === "good" ? ui.good : t === "warn" ? ui.warn : t === "bad" ? ui.bad : ui.dim }
    // a group's heading rides on its first row (the list is a plain array, which ListView's sections do not keep up with when it changes)
    delegate: Column {
        id: row
        required property var modelData
        required property int index
        width: lv.width
        property bool current: ListView.isCurrentItem && lv.activeFocus
        property string heading: modelData.group && (index === 0 || lv.model[index - 1].group !== modelData.group) ? modelData.group : ""
        Label {
            visible: row.heading !== ""
            topPadding: lv.ui.pad * 0.6; bottomPadding: lv.ui.pad * 0.3
            text: row.heading.toUpperCase()
            color: lv.ui.dim; font.pixelSize: lv.ui.font * 0.65; font.bold: true; font.letterSpacing: 1.5
        }
        Rectangle {
            width: lv.width
            height: col.implicitHeight + lv.ui.pad * 0.9
            radius: lv.ui.pad / 2
            color: row.current ? lv.ui.cardHi : lv.ui.card
            border.width: row.current ? 3 : 0; border.color: lv.ui.accent
            Column {
                id: col
                anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: lv.ui.pad * 0.8; anchors.rightMargin: lv.ui.pad * 0.8
                spacing: 2
                Item {
                    width: col.width; height: Math.max(title.implicitHeight, value.implicitHeight)
                    Label { id: title; anchors.left: parent.left; anchors.right: value.left; anchors.rightMargin: lv.ui.pad
                            anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight
                            text: row.modelData.title; font.pixelSize: lv.ui.font * 0.95; font.bold: true
                            color: row.modelData.primary ? lv.ui.accent : lv.ui.text }
                    Label { id: value; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(implicitWidth, col.width * 0.6); elide: Text.ElideRight; horizontalAlignment: Text.AlignRight
                            text: (row.modelData.value || "") + (row.modelData.opens ? "   ›" : "")
                            font.pixelSize: lv.ui.font * 0.85; color: lv.toneColor(row.modelData.tone) }
                }
                Label { width: col.width; visible: row.current && !!row.modelData.help; text: row.modelData.help || ""; wrapMode: Text.WordWrap
                        color: lv.ui.dim; font.pixelSize: lv.ui.font * 0.72 }
            }
            MouseArea { anchors.fill: parent; onClicked: { lv.currentIndex = row.index; lv.forceActiveFocus() }
                        onDoubleClicked: lv.pick() }
        }
    }
}
