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
    title: "Peanuts Native"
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
                        text: "Peanuts Native"
                        color: theme.accent; font.pixelSize: theme.font * 1.8; font.bold: true
                    }
                    Label {
                        Layout.fillWidth: true
                        text: backend.version
                              + (backend.hostName ? "" : "  ·  no host yet") + "  ·  " + backend.games.length + " games"
                        color: theme.dim; font.pixelSize: theme.font * 0.8
                        elide: Text.ElideRight
                    }
                    Row {
                        id: actions
                        spacing: theme.pad / 2
                        KeyNavigation.down: grid
                        // B on the other buttons goes to Quit, as it does from the grid
                        Keys.onEscapePressed: bQuit.forceActiveFocus()
                        PButton { id: bSetup; text: "Setup"; onActivated: stack.push(setupPage)
                                  KeyNavigation.right: bUpdate; KeyNavigation.down: grid }
                        // no Sync Steam: every change syncs Steam itself (Prepare, a game's Steam toggle, Update, Setup's Done)
                        PButton { id: bUpdate; text: "Update"; onActivated: { backend.updatePeanuts(); stack.push(taskPage) }
                                  KeyNavigation.left: bSetup; KeyNavigation.right: bRestart.visible ? bRestart : bQuit; KeyNavigation.down: grid }
                        PButton { id: bRestart; text: "Restart Steam"; onActivated: backend.restartSteam(); visible: !backend.hasDecky
                                  KeyNavigation.left: bUpdate; KeyNavigation.right: bQuit; KeyNavigation.down: grid }
                        PButton { id: bQuit; text: "Quit"; onActivated: backend.quit()
                                  Keys.onEscapePressed: backend.quit()   // B leads to Quit (the grid's B), so B on Quit exits
                                  KeyNavigation.left: bRestart.visible ? bRestart : bUpdate; KeyNavigation.down: grid }
                    }
                }
                Label {
                    // notices under the version: a newer release on the channel; a host built for another commit than the checkout's (a branch
                    // switch, say), which lacks newer profiles
                    Layout.fillWidth: true
                    text: [backend.available ? backend.available + " is available: Update" : "",
                           backend.setup.host && backend.setup.host !== backend.setup.checkout ? "Host build does not match source." : ""]
                          .filter(function (t) { return t }).join("  ·  ")
                    visible: text !== ""
                    color: theme.warn; font.pixelSize: theme.font * 0.8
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
                    // there is no highlight item for the view to follow, so it keeps the chosen game's row centred
                    // itself (the view stops at its ends, so the top and bottom rows stay at the edges), leaving
                    // the rows above and below in sight
                    onCurrentIndexChanged: if (currentIndex >= 0) positionViewAtIndex(currentIndex, GridView.Center)
                    Keys.onReturnPressed: if (currentIndex >= 0) stack.push(gamePage, { game: backend.games[currentIndex] })
                    Keys.onUpPressed: (event) => {
                        if (count === 0) { bSetup.forceActiveFocus(); return }
                        if (currentIndex < Math.floor(width / cellWidth)) bSetup.forceActiveFocus()
                        else moveCurrentIndexUp()
                    }
                    // Qt's GridView stays put on Down when the shorter last row has no game below; go to its last game
                    Keys.onDownPressed: (event) => {
                        const cols = Math.floor(width / cellWidth)
                        if (currentIndex + cols < count) moveCurrentIndexDown()
                        else if (Math.floor(currentIndex / cols) < Math.floor((count - 1) / cols)) currentIndex = count - 1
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
                        text: backend.setup.game_dirs && backend.setup.game_dirs.length
                              ? "No games found in " + backend.setup.game_dirs.map(function (f) { return f.path }).join(", ")
                                + ".\nPut your games there (.nsp, .xci or .nup files, a folder per game is fine), or add the folder they are in under Setup."
                              : "No game folder yet: add the folder with your games under Setup."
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
            Component.onCompleted: {
                grid.forceActiveFocus()
                // a first start (or one that still lacks something a game needs) opens Setup
                if (backend.setup.missing && backend.setup.missing.length) Qt.callLater(function () { stack.push(setupPage) })
            }
        }
    }

    // ---- Setup: each row is a step; A does it ----
    Component {
        id: setupPage
        FocusScope {
            focus: true
            property var st: backend.setup
            function yes(b) { return b ? "good" : "warn" }
            // a step that is done for good (the host, once it matches the source) leaves the list; the rest are numbered as they show
            property var steps: [
                { id: "folders", title: "Game folders",
                  status: st.game_dirs.length ? st.game_dirs.map(function (f) { return f.path + (f.exists ? "" : " (missing)") }).join("\n") + "\n" + st.games + " games found" : "None yet",
                  tone: st.games > 0 ? "good" : "warn",
                  help: "Where your games are: .nsp, .xci or .nup files, also in a folder per game. They are only read." },
                { id: "keys", title: "Your prod.keys",
                  status: st.keys ? "Added" + (st.keys_source ? " from " + st.keys_source : "") : "Not added yet",
                  tone: yes(st.keys),
                  help: "The keys dumped from your own Switch. Needed to read games and firmware. Copied into Peanuts' data folder." },
                { id: "firmware", title: "Firmware fonts (recommended)",
                  status: st.fonts ? "Added" + (st.firmware_source ? " from " + st.firmware_source : "") : "Not added: games use a Latin-only font",
                  tone: yes(st.fonts),
                  help: "Choose your Switch firmware (its folder of .nca files, or its .zip): the system fonts are read from it. A folder that already has standard.ttf works too." },
                // only while there is no host, or (a developer's checkout moved to another commit) its host was built from other source
                { id: "host", title: st.host ? "Rebuild the host" : "Get Peanuts", show: !st.host || st.host !== st.checkout,
                  status: st.host ? "The host was built from " + st.host + ", the source is " + st.checkout
                                  : (st.channel !== "main" ? "Not downloaded yet" : (st.podman ? "Not built yet (takes a few minutes the first time)" : "podman is missing: it is needed to build")),
                  tone: st.host ? "warn" : (st.channel !== "main" || st.podman ? "warn" : "bad"),
                  help: st.channel !== "main" ? "Downloads the program that runs games, prebuilt for this release." : "Builds the program that runs games from this source, in a container (downloads Fedora packages the first time)." },
                { id: "lepton", title: "Lepton (optional)",
                  status: st.lepton ? "Found: " + st.lepton + (st.lepton_packs ? "  ·  " + st.lepton_packs + " packs to import" : "")
                                    : (st.lepton_setting === "off" ? "Not used" : "Not found"),
                  tone: st.lepton ? "good" : "dim",
                  help: "Only if you used the Peanuts Android app in Lepton: import its keys, fonts and packs, and its saves at each game's first start." }
            ].filter(function (r) { return r.show !== false })
            property var rows: steps.map(function (r, i) { return Object.assign({}, r, { title: (i + 1) + ". " + r.title }) }).concat([
                { id: "done", title: "Done",
                  status: (st.missing.length ? "Still needed: " + st.missing.join(", ") : "Ready: prepare your games in the library")
                          + (st.steam ? "" : "\nNo Steam user found: sign in to Steam to get the Steam entries"),
                  tone: st.missing.length || !st.steam ? "warn" : "good",
                  help: st.steam ? "Updates Steam's entries (each ready game and this manager) as you leave." : "" }
            ])
            // the steps that are needed, by their numbers as shown
            property string needed: steps.map(function (r, i) { return ["folders", "keys", "host"].indexOf(r.id) >= 0 ? String(i + 1) : "" })
                                         .filter(function (n) { return n }).join(", ").replace(/, ([^,]*)$/, " and $1")
            function act(id) {
                if (id === "folders") stack.push(gameDirsPage)
                else if (id === "keys") stack.push(browsePage, { purpose: "keys", mode: "file", title: "Choose your prod.keys",
                                                                 path: st.keys_source ? backend.parentDir(st.keys_source) : "" })
                else if (id === "firmware") stack.push(browsePage, { purpose: "firmware", mode: "any", title: "Choose your firmware (folder or .zip)",
                                                                     path: st.firmware_source ? backend.parentDir(st.firmware_source) : "" })
                else if (id === "host") { if (st.channel !== "main" || st.podman) { backend.buildHost(); stack.push(taskPage) } }
                else if (id === "lepton") stack.push(leptonPage)
                // Steam syncs in the background as Setup closes: the library's last line says when it is done
                else if (id === "done") { if (st.steam) backend.syncSteam(); stack.pop() }
            }
            Keys.onEscapePressed: act("done")
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad * 0.6
                Label { text: "Setup"; color: theme.accent; font.pixelSize: theme.font * 1.6; font.bold: true }
                Label { text: "Steps " + needed + " are needed; the rest is optional. A: choose   B: back"; color: theme.dim; font.pixelSize: theme.font * 0.75 }
                ListView {
                    id: rowsView
                    Layout.fillWidth: true; Layout.fillHeight: true
                    focus: true; clip: true
                    spacing: theme.pad * 0.4
                    model: rows
                    keyNavigationWraps: false
                    // the rows are made again when the setup changes: stay on the same one
                    property int keep: 0
                    onModelChanged: currentIndex = Math.min(keep, rows.length - 1)
                    Keys.onReturnPressed: { keep = currentIndex; act(rows[currentIndex].id) }
                    highlightMoveDuration: 80
                    delegate: Rectangle {
                        width: rowsView.width
                        height: col.implicitHeight + theme.pad
                        radius: theme.pad / 2
                        property bool current: ListView.isCurrentItem && rowsView.activeFocus
                        color: current ? theme.cardHi : theme.card
                        border.width: current ? 3 : 0; border.color: theme.accent
                        ColumnLayout {
                            id: col
                            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                            anchors.margins: theme.pad * 0.7
                            spacing: 2
                            Label { text: modelData.title; color: theme.text; font.pixelSize: theme.font * 0.95; font.bold: true }
                            Label { Layout.fillWidth: true; text: modelData.status; wrapMode: Text.WrapAnywhere; font.pixelSize: theme.font * 0.75
                                    color: modelData.tone === "good" ? theme.good : modelData.tone === "bad" ? theme.bad : modelData.tone === "warn" ? theme.warn : theme.dim }
                            Label { Layout.fillWidth: true; visible: modelData.help !== "" && current; text: modelData.help; wrapMode: Text.WordWrap
                                    color: theme.dim; font.pixelSize: theme.font * 0.7 }
                        }
                        MouseArea { anchors.fill: parent; onClicked: { rowsView.currentIndex = index; rowsView.forceActiveFocus() }
                                    onDoubleClicked: act(modelData.id) }
                    }
                }
                Label { Layout.fillWidth: true; text: backend.message; color: theme.dim; font.pixelSize: theme.font * 0.75; elide: Text.ElideRight }
            }
        }
    }

    // ---- the game folders ----
    Component {
        id: gameDirsPage
        FocusScope {
            focus: true
            property var items: backend.setup.game_dirs.map(function (f) { return { name: f.path + (f.exists ? "" : "  (missing)"), path: f.path, kind: "folder" } })
                                .concat([{ name: "Add a folder…", path: "", kind: "add" }, { name: "Back", path: "", kind: "back" }])
            function act(it) {
                if (it.kind === "folder") backend.removeGameDir(it.path)
                else if (it.kind === "add") stack.push(browsePage, { purpose: "gamedir", mode: "dir", title: "Choose a folder with your games", path: "" })
                else stack.pop()
            }
            Keys.onEscapePressed: stack.pop()
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad * 0.6
                Label { text: "Game folders"; color: theme.accent; font.pixelSize: theme.font * 1.4; font.bold: true }
                Label { text: "A on a folder removes it from the list (its files stay).   B: back"; color: theme.dim; font.pixelSize: theme.font * 0.75 }
                PList { id: dirList; Layout.fillWidth: true; Layout.fillHeight: true; focus: true; keepIndex: true; model: items; onPicked: (it) => act(it) }
            }
        }
    }

    // ---- Lepton (optional) ----
    Component {
        id: leptonPage
        FocusScope {
            focus: true
            property var st: backend.setup
            property var items: (st.lepton ? [{ name: "Import its keys, fonts and packs", kind: "import" }] : [])
                .concat([{ name: "Find it under Steam" + (st.lepton_setting === "" ? "  (chosen)" : ""), kind: "auto" },
                         { name: "Choose its folder…", kind: "choose" },
                         { name: "Don't use Lepton" + (st.lepton_setting === "off" ? "  (chosen)" : ""), kind: "off" },
                         { name: "Back", kind: "back" }])
            function act(it) {
                if (it.kind === "import") { backend.importLepton(); stack.replace(taskPage) }
                else if (it.kind === "auto") backend.setLepton("")
                else if (it.kind === "off") backend.setLepton("off")
                else if (it.kind === "choose") stack.push(browsePage, { purpose: "lepton", mode: "dir", title: "Choose the Lepton prefix (the folder with external/ and internal/)", path: "" })
                else stack.pop()
            }
            Keys.onEscapePressed: stack.pop()
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad * 0.6
                Label { text: "Lepton"; color: theme.accent; font.pixelSize: theme.font * 1.4; font.bold: true }
                Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: theme.dim; font.pixelSize: theme.font * 0.8
                        text: (st.lepton ? "Found: " + st.lepton : (st.lepton_setting === "off" ? "Lepton is not used." : "The Peanuts Android app's data was not found under Steam."))
                              + "\nPeanuts never writes there. Packs Linux cannot build yet (Fire Emblem: Three Houses) can only come from there." }
                PList { Layout.fillWidth: true; Layout.fillHeight: true; focus: true; keepIndex: true; model: items; onPicked: (it) => act(it) }
            }
        }
    }

    // ---- choosing a file or folder with the controller ----
    Component {
        id: browsePage
        FocusScope {
            focus: true
            property string purpose
            property string mode      // file | dir | any (a folder or a .zip)
            property string title
            property string path      // '' = the places
            property string error
            property var items: path === "" ? backend.places() : backend.listDir(path, mode)
            function up() {
                error = ""
                if (path === "") stack.pop()
                else path = backend.parentDir(path)
            }
            function act(it) {
                error = ""
                if (it.kind === "place" || it.kind === "dir") { path = it.path; list.currentIndex = 0 }
                else if (it.kind === "use" || it.kind === "file") {
                    var r = backend.choose(purpose, it.path)
                    if (r === "") stack.pop()
                    else if (r === "task") stack.replace(taskPage)
                    else error = r
                }
            }
            Keys.onEscapePressed: up()
            Keys.onPressed: (event) => { if (event.key === Qt.Key_Y) { error = ""; path = ""; event.accepted = true } }
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad * 0.5
                Label { text: title; color: theme.accent; font.pixelSize: theme.font * 1.3; font.bold: true }
                Label { Layout.fillWidth: true; text: path === "" ? "Places" : path; color: theme.text; font.pixelSize: theme.font * 0.8; elide: Text.ElideLeft }
                PList { id: list; Layout.fillWidth: true; Layout.fillHeight: true; focus: true; model: items; onPicked: (it) => act(it) }
                Label { Layout.fillWidth: true; visible: error !== ""; text: error; color: theme.bad; font.pixelSize: theme.font * 0.8; wrapMode: Text.WordWrap }
                Label { text: "A: open or choose   B: folder above   Y: places"; color: theme.dim; font.pixelSize: theme.font * 0.75 }
            }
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
                    id: info
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: theme.pad * 0.6
                    Label { text: live.name; color: theme.text; font.pixelSize: theme.font * 1.6; font.bold: true
                            Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    Label { text: live.title_id; color: theme.dim; font.pixelSize: theme.font * 0.75 }
                    Label { text: live.state_text; color: stateColor(live.state); font.pixelSize: theme.font * 1.1; font.bold: true }
                    Label { text: live.note; visible: live.note !== ""; color: theme.dim; font.pixelSize: theme.font * 0.8
                            Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    // an update the profile has no build for: the player chooses whether Prepare leaves it out or tries it
                    property bool asksUpdate: live.action !== "" && !!live.unknown_update
                    Label { visible: info.asksUpdate; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: theme.dim; font.pixelSize: theme.font * 0.8
                            text: "Your update " + live.unknown_update + " is newer than this game's profile. Prepare can leave it out (the game runs as the "
                                  + "newest update the profile knows), or try building with it: that often works, but is untested." }
                    Item { Layout.preferredHeight: theme.pad }
                    ColumnLayout {
                        id: buttons
                        spacing: theme.pad / 2
                        // a built game in Steam: start it, or (with the SteamGridDB Decky plugin) choose its artwork in Steam's overlay
                        PButton { id: bPlay; visible: live.state === "ready" && live.in_steam; text: "Launch"; focus: visible
                                  onActivated: backend.launch(live.title_id)
                                  KeyNavigation.down: bArt.visible ? bArt : bMain.visible ? bMain : bSteam }
                        PButton { id: bArt; visible: live.in_steam && backend.hasSgdb; text: "Change Artwork"; focus: visible && !bPlay.visible
                                  onActivated: backend.changeArtwork(live.title_id)
                                  KeyNavigation.up: bPlay.visible ? bPlay : null; KeyNavigation.down: bMain.visible ? bMain : bSteam }
                        PButton { id: bMain; visible: live.action !== ""; text: live.action + (info.asksUpdate ? " (leave out " + live.unknown_update + ")" : "")
                                  focus: visible && !bPlay.visible && !bArt.visible
                                  onActivated: { backend.prepareWith(live.title_id, false); if (backend.busy) stack.push(taskPage) }
                                  KeyNavigation.up: bArt.visible ? bArt : bPlay.visible ? bPlay : null
                                  KeyNavigation.down: bTry.visible ? bTry : bSteam }
                        PButton { id: bTry; visible: info.asksUpdate; text: live.action + " with " + live.unknown_update + " (untested)"
                                  onActivated: { backend.prepareWith(live.title_id, true); if (backend.busy) stack.push(taskPage) }
                                  KeyNavigation.up: bMain; KeyNavigation.down: bSteam }
                        PButton { id: bSteam; text: live.steam ? "In Steam: on" : "In Steam: off"; focus: !bMain.visible && !bPlay.visible && !bArt.visible
                                  onActivated: { backend.setSteam(live.title_id, !live.steam); stack.push(taskPage) }
                                  KeyNavigation.up: bTry.visible ? bTry : bMain.visible ? bMain : bArt.visible ? bArt : bPlay.visible ? bPlay : null; KeyNavigation.down: bMode }
                        PButton { id: bMode; text: live.mode === "docked" ? "Mode: Docked (no touchscreen)" : "Mode: Handheld"
                                  onActivated: backend.setMode(live.title_id, live.mode === "docked" ? "handheld" : "docked")
                                  KeyNavigation.up: bSteam; KeyNavigation.down: bMods.visible ? bMods : bComp.visible ? bComp : bLog }
                        PButton { id: bMods; visible: live.profile
                                  text: "Mods" + (live.mods ? " (" + live.mods_on + " of " + live.mods + " on)" : "")
                                  onActivated: stack.push(modsPage, { game: live })
                                  KeyNavigation.up: bMode; KeyNavigation.down: bComp.visible ? bComp : bLog }
                        PButton { id: bComp; text: "Install or update the companion"; visible: live.state === "ready" || live.state === "needs-mod-build"
                                  onActivated: { backend.updateCompanion(live.title_id); stack.push(taskPage) }
                                  KeyNavigation.up: bMods.visible ? bMods : bMode; KeyNavigation.down: bLog }
                        PButton { id: bLog; text: "Last log"; onActivated: stack.push(logPage, { title: live.name, body: backend.lastLog(live.title_id) })
                                  KeyNavigation.up: bComp.visible ? bComp : bMods.visible ? bMods : bMode; KeyNavigation.down: bRemove.visible ? bRemove : bBack }
                        PButton { id: bRemove; visible: live.removable && !backend.busy; text: "Remove\u2026"
                                  onActivated: stack.push(removePage, { game: live, info: backend.removeInfo(live.title_id) })
                                  KeyNavigation.up: bLog; KeyNavigation.down: bBack }
                        PButton { id: bBack; text: "Back"; onActivated: stack.pop(); KeyNavigation.up: bRemove.visible ? bRemove : bLog }
                    }
                    Item { Layout.fillHeight: true }
                    Label { Layout.fillWidth: true; text: backend.message; color: theme.dim; font.pixelSize: theme.font * 0.75; wrapMode: Text.WordWrap }
                }
            }
        }
    }

    // ---- removing a game: a prepared one chooses its prepared files only (first) or everything; everything, and a game not prepared, asks again ----
    Component {
        id: removePage
        FocusScope {
            focus: true
            property var game
            property var info
            property bool hasFiles: info.files && info.files.length > 0
            property bool confirm: !info.prepared
            property var items: confirm
                ? [{ name: "Keep it", kind: "back" }, { name: "Delete " + game.name + " (" + info.all_text + ")", kind: "all" }]
                : [{ name: "Remove the prepared files only (" + info.prepared_text + ")", kind: "prepared" }]
                  .concat(hasFiles ? [{ name: "Remove everything, also its game files (" + info.all_text + ")\u2026", kind: "confirm" }] : [])
                  .concat([{ name: "Cancel", kind: "back" }])
            function act(it) {
                if (it.kind === "confirm") confirm = true
                else if (it.kind === "prepared" || it.kind === "all") {
                    backend.removeGame(game.title_id, it.kind === "all")
                    stack.pop(null)   // the game page may be gone afterwards: the task's back leads to the library
                    if (backend.busy) stack.push(taskPage)
                }
                else if (confirm && info.prepared) confirm = false
                else stack.pop()
            }
            Keys.onEscapePressed: act({ kind: "back" })
            function names(list) {
                var n = list.map(function (f) { return f.split("/").pop() })
                return n.length > 8 ? n.slice(0, 8).join("\n") + "\nand " + (n.length - 8) + " more" : n.join("\n")
            }
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad * 0.6
                Label { text: "Remove " + game.name; color: theme.accent; font.pixelSize: theme.font * 1.4; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
                Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: confirm ? theme.warn : theme.text; font.pixelSize: theme.font * 0.85
                        text: confirm
                              ? "This deletes " + game.name + " entirely" + (info.prepared ? ": its prepared files, mods and logs" + (hasFiles ? ", and these game files:" : ".")
                                                                                  : hasFiles ? ", with these game files:" : ".")
                              : "Prepared files are what Prepare made: the pack, builds with mods, the shader cache and the companion. The game files stay, so "
                                + "Prepare can make them again." }
                Label { visible: confirm && hasFiles; Layout.fillWidth: true; color: theme.text; font.pixelSize: theme.font * 0.75; elide: Text.ElideMiddle
                        text: names(info.files || []) }
                Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: theme.dim; font.pixelSize: theme.font * 0.75; visible: text !== ""
                        text: [info.saves ? "Its saves stay." : "",
                               confirm && info.shared && info.shared.length ? "Kept, as they also hold other games: " + names(info.shared).split("\n").join(", ") + "." : "",
                               info.lepton ? "Its pack under Lepton is not touched, so the game stays in the list." : "",
                               game.in_steam ? "Its Steam entry goes too." : ""].filter(function (x) { return x }).join(" ") }
                PList { Layout.fillWidth: true; Layout.fillHeight: true; focus: true; model: items; onPicked: (it) => act(it) }
            }
        }
    }

    // ---- a game's mods: A turns one on or off, X moves or removes it ----
    Component {
        id: modsPage
        FocusScope {
            focus: true
            property var game
            property var live: {
                for (var i = 0; i < backend.games.length; i++) if (backend.games[i].title_id === game.title_id) return backend.games[i]
                return game
            }
            // code mods on and their build not ready, or mods whose shaders are not translated: done when the page is left (so several switches make one build),
            // or with its row
            property bool needsBuild: live.state === "needs-mod-build" || (live.mod_shaders_todo || []).length > 0
            property var mods: { backend.games; return backend.modList(game.title_id) }
            property var items: mods.map(function (m) { return { kind: "mod", mod: m } })
                .concat(needsBuild ? [{ kind: "build" }] : [])
                .concat([{ kind: "add" }, { kind: "back" }])
            function leave() {
                if (needsBuild && !backend.busy) { backend.buildMods(live.title_id); stack.replace(taskPage) }
                else stack.pop()
            }
            function act(it) {
                if (it.kind === "mod") backend.setModEnabled(live.title_id, it.mod.folder, !it.mod.enabled)
                else if (it.kind === "build") { backend.buildMods(live.title_id); stack.replace(taskPage) }
                else if (it.kind === "add") stack.push(browsePage, { purpose: "mod:" + live.title_id, mode: "mod",
                                                                     title: "Choose a mod: its folder, its .zip, or a .pchtxt file", path: "" })
                else leave()
            }
            Keys.onEscapePressed: leave()
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_X && list.currentIndex >= 0 && items[list.currentIndex].kind === "mod") {
                    stack.push(modPage, { tid: live.title_id, mod: items[list.currentIndex].mod, count: mods.length }); event.accepted = true
                }
            }
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad * 0.6
                Label { text: "Mods: " + live.name; color: theme.accent; font.pixelSize: theme.font * 1.4; font.bold: true
                        Layout.fillWidth: true; elide: Text.ElideRight }
                Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: theme.dim; font.pixelSize: theme.font * 0.75
                        text: "A mod higher in the list wins a file two mods change. Mods that change files apply from the game's next start; mods that change "
                              + "its code need a build with them (a few minutes), and the game starts only with that build while they are on." }
                ListView {
                    id: list
                    Layout.fillWidth: true; Layout.fillHeight: true
                    focus: true; clip: true
                    spacing: theme.pad * 0.3
                    model: items
                    keyNavigationWraps: false
                    property int keep: 0
                    onModelChanged: currentIndex = Math.min(keep, items.length - 1)
                    Keys.onReturnPressed: { keep = currentIndex; act(items[currentIndex]) }
                    highlightMoveDuration: 60
                    delegate: Rectangle {
                        width: list.width
                        height: col.implicitHeight + theme.pad * 0.8
                        radius: theme.pad / 2
                        property bool current: ListView.isCurrentItem && list.activeFocus
                        property var m: modelData.mod
                        color: current ? theme.cardHi : theme.card
                        border.width: current ? 3 : 0; border.color: theme.accent
                        ColumnLayout {
                            id: col
                            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                            anchors.margins: theme.pad * 0.7
                            spacing: 2
                            Label {
                                Layout.fillWidth: true; elide: Text.ElideRight; font.pixelSize: theme.font * 0.95; font.bold: true
                                color: modelData.kind === "mod" && !m.enabled ? theme.dim : theme.text
                                text: modelData.kind === "mod" ? (m.enabled ? "\u25CF  " : "\u25CB  ") + m.name
                                    : modelData.kind === "build" ? (live.state === "needs-mod-build" ? "Build with mods now" : "Translate the mods' shaders now")
                                    : modelData.kind === "add" ? "Add a mod\u2026" : "Back"
                            }
                            Label {
                                Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: theme.font * 0.72
                                visible: text !== ""
                                color: modelData.kind === "build" ? theme.warn : modelData.kind === "mod" && m.enabled ? theme.good : theme.dim
                                text: modelData.kind === "mod"
                                      ? (m.enabled ? "On" : "Off") + "  \u00B7  " + [m.code ? "changes the game's code" : "", m.romfs ? "files" : "",
                                                                                     m.addons.length ? "files for its add-ons" : "", m.sdcard ? "SD card files" : "",
                                                                                     m.cheats ? "cheats (not used on Linux yet)" : ""].filter(function (x) { return x }).join(", ")
                                      : modelData.kind === "build" ? (live.state !== "needs-mod-build"
                                                                      ? "Any new models in " + live.mod_shaders_todo.join(", ") + " draw only once their shaders are translated (a minute or two for each mod)"
                                                                      : live.variant_problem === "not built" ? "The code mods that are on need a build of the game with them (a few minutes)"
                                                                      : "Their build is " + live.variant_problem) + ". It also starts when you leave this page."
                                      : modelData.kind === "add" ? "A mod's folder (romfs/, exefs/ inside), an Atmosphère or yuzu/Eden layout, its .zip, or a .pchtxt patch" : ""
                            }
                        }
                        MouseArea { anchors.fill: parent; onClicked: { list.currentIndex = index; list.forceActiveFocus() }
                                    onDoubleClicked: { list.keep = index; act(modelData) } }
                    }
                    Label {
                        anchors.centerIn: parent; visible: mods.length === 0; width: parent.width * 0.7
                        horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; color: theme.dim; font.pixelSize: theme.font * 0.85
                        text: "No mods yet."
                    }
                }
                Label { Layout.fillWidth: true; text: backend.message; visible: text !== ""; color: theme.dim; font.pixelSize: theme.font * 0.75; elide: Text.ElideRight }
                Label { text: "A: on or off   X: move or remove   B: back"; color: theme.dim; font.pixelSize: theme.font * 0.75 }
            }
        }
    }

    // ---- one mod's actions ----
    Component {
        id: modPage
        FocusScope {
            focus: true
            property string tid
            property var mod
            property int count
            property bool confirm: false
            property var items: confirm ? [{ name: "Remove " + mod.name + " (its files are deleted)", kind: "remove" }, { name: "Keep it", kind: "back" }]
                : (mod.order > 0 ? [{ name: "Move up (wins over more mods)", kind: "up" }] : [])
                  .concat(mod.order < count - 1 ? [{ name: "Move down", kind: "down" }] : [])
                  .concat([{ name: "Remove\u2026", kind: "confirm" }, { name: "Back", kind: "back" }])
            function act(it) {
                if (it.kind === "up" || it.kind === "down") { backend.moveMod(tid, mod.folder, it.kind === "up" ? -1 : 1); stack.pop() }
                else if (it.kind === "confirm") confirm = true
                else if (it.kind === "remove") { backend.removeMod(tid, mod.folder); stack.pop() }
                else stack.pop()
            }
            Keys.onEscapePressed: stack.pop()
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad * 0.6
                Label { text: mod.name; color: theme.accent; font.pixelSize: theme.font * 1.4; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
                Label { text: "Place " + (mod.order + 1) + " of " + count + (mod.enabled ? ", on" : ", off"); color: theme.dim; font.pixelSize: theme.font * 0.8 }
                PList { Layout.fillWidth: true; Layout.fillHeight: true; focus: true; model: items; onPicked: (it) => act(it) }
            }
        }
    }

    // ---- a task's progress ----
    Component {
        id: taskPage
        FocusScope {
            id: task
            focus: true
            readonly property bool failed: !backend.busy && backend.message.indexOf("Failed") === 0
            Keys.onEscapePressed: if (!backend.busy) stack.pop()
            Keys.onReturnPressed: if (!backend.busy) stack.pop()
            ColumnLayout {
                anchors.fill: parent; anchors.margins: theme.pad * 1.5
                spacing: theme.pad
                // what is running, and the game it is for
                RowLayout {
                    Layout.fillWidth: true
                    spacing: theme.pad
                    Image { visible: backend.taskIcon !== ""; source: backend.taskIcon; fillMode: Image.PreserveAspectFit
                            Layout.preferredWidth: theme.font * 3.4; Layout.preferredHeight: theme.font * 3.4 }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        Label { visible: backend.taskGame !== ""; text: backend.taskTitle; color: theme.accent; font.pixelSize: theme.font * 0.85; font.bold: true }
                        Label { text: backend.taskGame !== "" ? backend.taskGame : backend.taskTitle; color: theme.text; font.pixelSize: theme.font * 1.5; font.bold: true
                                Layout.fillWidth: true; elide: Text.ElideRight }
                    }
                }
                // the bar: the Prepare's steps when it builds, else a sweep while it works
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: theme.pad / 3
                    RowLayout {
                        Layout.fillWidth: true
                        Label { Layout.fillWidth: true; elide: Text.ElideRight; font.pixelSize: theme.font * 0.9
                                text: backend.busy ? (backend.progressStep || "Working…") : backend.message
                                color: task.failed ? theme.bad : backend.busy ? theme.text : theme.good }
                        Label { visible: backend.progress >= 0 && backend.busy; text: Math.floor(backend.progress * 100) + " %"
                                color: theme.dim; font.pixelSize: theme.font * 0.9 }
                    }
                    Rectangle {
                        id: track
                        Layout.fillWidth: true; Layout.preferredHeight: Math.round(theme.font * 0.45)
                        radius: height / 2; color: theme.card; clip: true
                        Rectangle {
                            visible: backend.progress >= 0
                            height: parent.height; radius: parent.radius
                            width: parent.width * Math.max(0, backend.progress)
                            color: task.failed ? theme.bad : backend.busy ? theme.accent : theme.good
                            Behavior on width { NumberAnimation { duration: 300 } }
                        }
                        Rectangle {
                            visible: backend.progress < 0
                            height: parent.height; radius: parent.radius; width: parent.width * 0.2; color: theme.accent
                            NumberAnimation on x { from: -track.width * 0.2; to: track.width; duration: 1500; loops: Animation.Infinite; running: backend.progress < 0 }
                        }
                    }
                    Label { Layout.fillWidth: true; visible: text !== "" && backend.busy; text: backend.progressDetail; elide: Text.ElideRight
                            color: theme.dim; font.pixelSize: theme.font * 0.75 }
                }
                // an update that changed the manager: it starts again after a countdown; A restarts it now, any other button keeps it open
                Rectangle {
                    id: relaunchBox
                    visible: !backend.busy && backend.relaunchOffered
                    property int secs: 5
                    Layout.fillWidth: true; Layout.preferredHeight: relaunchText.implicitHeight + theme.pad
                    color: theme.cardHi; radius: theme.pad / 2
                    border.width: 2; border.color: theme.accent
                    onVisibleChanged: if (visible) { secs = 5; forceActiveFocus() } else lines.forceActiveFocus()
                    Timer { interval: 1000; repeat: true; running: relaunchBox.visible
                            onTriggered: if (--relaunchBox.secs <= 0) backend.relaunch() }
                    Keys.onPressed: (event) => {
                        event.accepted = true
                        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) backend.relaunch(); else backend.stayOpen()
                    }
                    Label { id: relaunchText; anchors.centerIn: parent; color: theme.text; font.pixelSize: theme.font * 0.9
                            text: "Restarting Peanuts Native in " + relaunchBox.secs + " s   ·   A: now   ·   any other button: stay" }
                }
                // a Prepare: start the game from Steam when it is done (the manager quits; Steam then counts it as played)
                PButton { id: bLaunch; visible: backend.busy && backend.launchOffered; focus: visible
                          text: "Launch when ready: " + (backend.launchWhenReady ? "on" : "off")
                          onActivated: backend.launchWhenReady = !backend.launchWhenReady
                          onVisibleChanged: if (!visible) lines.forceActiveFocus()
                          KeyNavigation.down: lines }
                // the log: selected, the arrows (D-pad, left stick) scroll it and the shoulder buttons page it; it follows new lines while it is at the end
                Rectangle {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    color: theme.card; radius: theme.pad / 2
                    border.width: 2; border.color: lines.activeFocus ? theme.accent : "transparent"
                    ListView {
                        id: lines
                        anchors.fill: parent; anchors.margins: theme.pad / 2
                        clip: true
                        focus: !bLaunch.visible
                        keyNavigationEnabled: false
                        boundsBehavior: Flickable.StopAtBounds
                        property bool follow: true
                        model: backend.log
                        onCountChanged: if (follow) positionViewAtEnd()
                        onMovementEnded: follow = atYEnd
                        function scroll(d) {
                            contentY = Math.max(originY, Math.min(originY + contentHeight - height, contentY + d))
                            follow = atYEnd
                        }
                        Keys.onUpPressed: (event) => { if (atYBeginning && bLaunch.visible) bLaunch.forceActiveFocus(); else scroll(-theme.font * 2) }
                        Keys.onDownPressed: (event) => { if (atYEnd && ready.visible) bPlay.forceActiveFocus(); else scroll(theme.font * 2) }
                        Keys.onPressed: (event) => {
                            if (event.key === Qt.Key_PageUp) { scroll(-height * 0.9); event.accepted = true }
                            else if (event.key === Qt.Key_PageDown) { scroll(height * 0.9); event.accepted = true }
                        }
                        ScrollBar.vertical: ScrollBar { policy: lines.contentHeight > lines.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
                        delegate: Text {
                            width: lines.width - theme.pad / 2
                            text: modelData
                            wrapMode: Text.WrapAnywhere
                            color: modelData.indexOf("[RED]") >= 0 ? theme.bad : theme.dim
                            font.family: "monospace"; font.pixelSize: theme.font * 0.6
                        }
                    }
                }
                // a Prepare that made its game ready: start it from Steam, or (with the SteamGridDB Decky plugin) choose its artwork there
                RowLayout {
                    id: ready
                    visible: !backend.busy && backend.readyOffered && !relaunchBox.visible
                    spacing: theme.pad / 2
                    onVisibleChanged: if (visible) bPlay.forceActiveFocus(); else if (bPlay.activeFocus || bArt.activeFocus) lines.forceActiveFocus()
                    PButton { id: bPlay; text: "Launch"; onActivated: backend.launch(backend.readyGame)
                              KeyNavigation.up: lines; KeyNavigation.right: bArt.visible ? bArt : null }
                    PButton { id: bArt; text: "Change Artwork"; visible: backend.artworkOffered; onActivated: backend.changeArtwork(backend.readyGame)
                              KeyNavigation.up: lines; KeyNavigation.left: bPlay }
                }
                Label { color: theme.dim; font.pixelSize: theme.font * 0.75
                        text: (ready.visible && !lines.activeFocus ? "A: choose   ↑: the log" + (bArt.visible ? "   ← →: move" : "") + "   B: back"
                               : (lines.activeFocus ? "↑ ↓: scroll the log   LB RB: a page" : "↓: the log")
                                 + (backend.busy || relaunchBox.visible ? "" : ready.visible ? "   B: back" : "   A or B: back")) }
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
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_PageUp) { flick.contentY = Math.max(0, flick.contentY - flick.height * 0.9); event.accepted = true }
                else if (event.key === Qt.Key_PageDown) { flick.contentY = Math.max(0, Math.min(flick.contentHeight - flick.height, flick.contentY + flick.height * 0.9)); event.accepted = true }
            }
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
                Label { text: "↑ ↓: scroll   LB RB: a page   A or B: back"; color: theme.dim; font.pixelSize: theme.font * 0.75 }
            }
        }
    }
}
