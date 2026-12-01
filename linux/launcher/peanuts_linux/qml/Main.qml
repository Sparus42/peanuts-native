// The Peanuts manager: the library, a game's page, and the task screen. Everything is reached with the arrows, Enter and Escape, which the controller
// sends too (gamepad.py): A = Enter, B = Escape.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: win
    width: 1280; height: 800
    visible: true
    visibility: windowed ? Window.Windowed : Window.FullScreen
    title: "Peanuts"
    color: theme.bg

    QtObject {
        id: theme
        readonly property color bg: "#121417"
        readonly property color card: "#1d2126"
        readonly property color cardHi: "#262b31"
        readonly property color text: "#eef0f2"
        readonly property color dim: "#9aa3ad"
        readonly property color accent: "#f2b134"
        readonly property color good: "#5cc97b"
        readonly property color warn: "#f2b134"
        readonly property color bad: "#e2675a"
        readonly property int pad: Math.round(win.height / 40)
        readonly property int font: Math.max(16, Math.round(win.height / 42))
    }

    function stateColor(s) {
        return s === "ready" ? theme.good : (s === "no-profile" || s === "no-game-file") ? theme.bad : theme.warn
    }

    StackView {
        id: stack
        anchors.fill: parent
        initialItem: libraryPage
        focus: true
        // a quick fade: a sliding page left the last one's edge on screen mid-move
        pushEnter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 120 } }
        pushExit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 120 } }
        popEnter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 120 } }
        popExit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 120 } }
    }

    // ---- the library ----
    Component {
        id: libraryPage
        FocusScope {
            focus: true
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: theme.pad * 1.5
                spacing: theme.pad

                RowLayout {
                    Layout.fillWidth: true
                    spacing: theme.pad
                    Label {
                        text: "Peanuts"
                        color: theme.accent; font.pixelSize: theme.font * 1.8; font.bold: true
                    }
                    Label {
                        Layout.fillWidth: true
                        text: (backend.hostName ? "host " + backend.hostName : "no host built yet") + "  ·  " + backend.games.length + " games"
                        color: theme.dim; font.pixelSize: theme.font * 0.8
                        elide: Text.ElideRight
                    }
                    Row {
                        id: actions
                        spacing: theme.pad / 2
                        KeyNavigation.down: grid
                        PButton { id: bUpdate; text: "Update Peanuts"; onActivated: { backend.updatePeanuts(); stack.push(taskPage) }
                                  KeyNavigation.right: bSync; KeyNavigation.down: grid }
                        PButton { id: bSync; text: "Sync Steam"; onActivated: { backend.syncSteam(); stack.push(taskPage) }
                                  KeyNavigation.left: bUpdate; KeyNavigation.right: bRestart; KeyNavigation.down: grid }
                        PButton { id: bRestart; text: "Restart Steam"; onActivated: backend.restartSteam()
                                  KeyNavigation.left: bSync; KeyNavigation.right: bQuit; KeyNavigation.down: grid }
                        PButton { id: bQuit; text: "Quit"; onActivated: backend.quit()
                                  KeyNavigation.left: bRestart; KeyNavigation.down: grid }
                    }
                }

                GridView {
                    id: grid
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    focus: true
                    clip: true
                    model: backend.games
                    cellWidth: Math.floor(width / Math.max(3, Math.floor(width / (win.height * 0.30))))
                    cellHeight: cellWidth * 1.35
                    highlightFollowsCurrentItem: false
                    keyNavigationWraps: false
                    Keys.onReturnPressed: if (currentIndex >= 0) stack.push(gamePage, { game: backend.games[currentIndex] })
                    Keys.onUpPressed: (event) => {
                        if (currentIndex < Math.floor(width / cellWidth)) bUpdate.forceActiveFocus()
                        else moveCurrentIndexUp()
                    }
                    Keys.onEscapePressed: bQuit.forceActiveFocus()
                    delegate: Item {
                        width: grid.cellWidth; height: grid.cellHeight
                        property bool current: GridView.isCurrentItem && grid.activeFocus
                        Rectangle {
                            anchors.fill: parent; anchors.margins: theme.pad / 2
                            radius: theme.pad / 2
                            color: current ? theme.cardHi : theme.card
                            border.width: current ? 4 : 0
                            border.color: theme.accent
                            scale: current ? 1.03 : 1.0
                            Behavior on scale { NumberAnimation { duration: 90 } }
                            ColumnLayout {
                                anchors.fill: parent; anchors.margins: theme.pad * 0.7
                                spacing: theme.pad * 0.4
                                Image {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: width
                                    source: modelData.icon
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                    smooth: true
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.name
                                    color: theme.text; font.pixelSize: theme.font * 0.85; font.bold: true
                                    wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.state_text + (modelData.state === "ready" && !modelData.steam ? " · not in Steam" : "")
                                    color: stateColor(modelData.state); font.pixelSize: theme.font * 0.7
                                    elide: Text.ElideRight
                                }
                                Item { Layout.fillHeight: true }
                            }
                        }
                        MouseArea { anchors.fill: parent; onClicked: { grid.currentIndex = index; grid.forceActiveFocus() }
                                    onDoubleClicked: stack.push(gamePage, { game: backend.games[index] }) }
                    }
                    Label {
                        anchors.centerIn: parent
                        visible: grid.count === 0
                        width: parent.width * 0.7
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: "No games found. Put .nup files (or a game's NSP files) in ~/Games/Switch."
                        color: theme.dim; font.pixelSize: theme.font
                    }
                }

                Label {
                    Layout.fillWidth: true
                    text: backend.message || "A: open   B: back   ↑: Peanuts actions"
                    color: theme.dim; font.pixelSize: theme.font * 0.75
                    elide: Text.ElideRight
                }
            }
            Component.onCompleted: grid.forceActiveFocus()
        }
    }

    // ---- one game ----
    Component {
        id: gamePage
        FocusScope {
            property var game
            // the game's entry as it is now (refreshed after a task)
            property var live: {
                for (var i = 0; i < backend.games.length; i++) if (backend.games[i].title_id === game.title_id) return backend.games[i]
                return game
            }
            Keys.onEscapePressed: stack.pop()
            RowLayout {
                anchors.fill: parent
                anchors.margins: theme.pad * 2
                spacing: theme.pad * 2
                Image {
                    Layout.preferredWidth: Math.min(parent.height * 0.6, parent.width * 0.35)
                    Layout.preferredHeight: Layout.preferredWidth
                    Layout.alignment: Qt.AlignTop
                    source: live.icon
                    fillMode: Image.PreserveAspectFit
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: theme.pad * 0.6
                    Label { text: live.name; color: theme.text; font.pixelSize: theme.font * 1.6; font.bold: true
                            Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    Label { text: live.title_id; color: theme.dim; font.pixelSize: theme.font * 0.75 }
                    Label { text: live.state_text; color: stateColor(live.state); font.pixelSize: theme.font * 1.1; font.bold: true }
                    Label { text: live.note; visible: live.note !== ""; color: theme.dim; font.pixelSize: theme.font * 0.8
                            Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    Item { Layout.preferredHeight: theme.pad }
                    ColumnLayout {
                        id: buttons
                        spacing: theme.pad / 2
                        PButton { id: bMain; visible: live.action !== ""; text: live.action; focus: visible
                                  onActivated: { backend.prepare(live.title_id); if (backend.busy) stack.push(taskPage) }
                                  KeyNavigation.down: bSteam }
                        PButton { id: bSteam; text: live.steam ? "In Steam: on" : "In Steam: off"; focus: !bMain.visible
                                  onActivated: { backend.setSteam(live.title_id, !live.steam); stack.push(taskPage) }
                                  KeyNavigation.up: bMain.visible ? bMain : null; KeyNavigation.down: bComp.visible ? bComp : bLog }
                        PButton { id: bComp; text: "Install or update the companion"; visible: live.state === "ready"
                                  onActivated: { backend.updateCompanion(live.title_id); stack.push(taskPage) }
                                  KeyNavigation.up: bSteam; KeyNavigation.down: bLog }
                        PButton { id: bLog; text: "Last log"; onActivated: stack.push(logPage, { title: live.name, body: backend.lastLog(live.title_id) })
                                  KeyNavigation.up: bComp.visible ? bComp : bSteam; KeyNavigation.down: bBack }
                        PButton { id: bBack; text: "Back"; onActivated: stack.pop(); KeyNavigation.up: bLog }
                    }
                    Item { Layout.fillHeight: true }
                    Label { Layout.fillWidth: true; text: backend.message; color: theme.dim; font.pixelSize: theme.font * 0.75; wrapMode: Text.WordWrap }
                }
            }
        }
    }

    // ---- a task's progress ----
    Component {
        id: taskPage
        FocusScope {
            focus: true
            Keys.onEscapePressed: if (!backend.busy) stack.pop()
            Keys.onReturnPressed: if (!backend.busy) stack.pop()
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad
                Label { text: backend.log.length ? backend.log[0] : ""; color: theme.text; font.pixelSize: theme.font * 1.3; font.bold: true }
                BusyIndicator { running: backend.busy; visible: backend.busy; Layout.preferredHeight: theme.font * 2; Layout.preferredWidth: theme.font * 2 }
                Rectangle {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    color: theme.card; radius: theme.pad / 2
                    ListView {
                        id: lines
                        anchors.fill: parent; anchors.margins: theme.pad / 2
                        clip: true
                        model: backend.log.slice(1)
                        onCountChanged: positionViewAtEnd()
                        delegate: Text {
                            width: lines.width
                            text: modelData
                            wrapMode: Text.WrapAnywhere
                            color: modelData.indexOf("[RED]") >= 0 ? theme.bad : theme.dim
                            font.family: "monospace"; font.pixelSize: theme.font * 0.6
                        }
                    }
                }
                Label { text: backend.busy ? "Working…" : (backend.message + "   ·   A or B: back"); color: theme.accent; font.pixelSize: theme.font * 0.85
                        Layout.fillWidth: true; wrapMode: Text.WordWrap }
            }
        }
    }

    // ---- a log ----
    Component {
        id: logPage
        FocusScope {
            property string title
            property string body
            focus: true
            Keys.onEscapePressed: stack.pop()
            Keys.onReturnPressed: stack.pop()
            Keys.onUpPressed: flick.contentY = Math.max(0, flick.contentY - theme.font * 3)
            Keys.onDownPressed: flick.contentY = Math.min(flick.contentHeight - flick.height, flick.contentY + theme.font * 3)
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                Label { text: title + ": last log"; color: theme.text; font.pixelSize: theme.font * 1.2; font.bold: true }
                Flickable {
                    id: flick
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true
                    contentHeight: logText.height
                    Component.onCompleted: contentY = Math.max(0, contentHeight - height)
                    Text { id: logText; width: flick.width; text: body; color: theme.dim; wrapMode: Text.WrapAnywhere
                           font.family: "monospace"; font.pixelSize: theme.font * 0.6 }
                }
                Label { text: "↑ ↓: scroll   A or B: back"; color: theme.dim; font.pixelSize: theme.font * 0.75 }
            }
        }
    }
}
