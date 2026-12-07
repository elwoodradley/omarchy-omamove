import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Bar icon for omamove. It does nothing in the background: no timer, no
// network. Opening the panel reads this computer's setup; Send and Receive
// run `omamove` in a floating terminal, where every prompt is visible.
Panel {
  id: root
  moduleName: "io.github.elwoodradley.omamove"
  ipcTarget: "omamove"

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  readonly property string glyph: ""   // nf-fa-paper_plane
  readonly property bool vertical: bar ? bar.vertical : false
  readonly property int barSize: bar ? bar.barSize : Style.bar.sizeHorizontal
  readonly property string pluginDir: String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "").replace(/\/+$/, "")
  readonly property string cli: pluginDir + "/bin/omamove"

  // The Omarchy mark, read from where Omarchy ships it, for the cards.
  FileView {
    id: logoFile
    path: "/usr/share/omarchy/icon.txt"
    printErrors: false
    blockLoading: true
  }
  readonly property var logo: Model.parseLogo(String(logoFile.text() || "").substring(0, 16384))

  property var status: Model.emptyStatus()
  property bool loading: false

  // "new": never greeted on this computer. "ready": waiting to be used.
  // "done": a move finished, so the icon steps aside (`omamove stage show` brings it back).
  FileView {
    id: stateFile
    path: Quickshell.env("HOME") + "/.local/share/omamove/state.json"
    printErrors: false
    blockLoading: true
    watchChanges: true
    onFileChanged: reload()
  }
  readonly property string stage: Model.parseStage(String(stateFile.text() || "").substring(0, 4096))
  property bool attention: false      // the comet landed and the icon has not been clicked yet
  property bool peek: false           // opened by command while hidden
  readonly property bool shown: stage !== "done" || peek || opened
  onOpenedChanged: if (!opened) peek = false

  visible: shown
  implicitWidth: !shown ? 0 : vertical ? barSize : Style.bar.iconSlot
  implicitHeight: !shown ? 0 : vertical ? Style.bar.iconSlot : barSize

  // First appearance on this computer: fly in from the window that installed it.
  Component.onCompleted: if (stage === "new") greetDelay.start()
  Timer { id: greetDelay; interval: 1400; onTriggered: windowProc.running = true }
  Process {
    id: windowProc
    command: ["hyprctl", "activewindow", "-j"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.greet(Model.parseWindow(String(text || "").substring(0, 65536)))
    }
  }
  Process { id: markProc; command: [root.cli, "stage", "welcomed"] }

  function greet(from) {
    markProc.running = true
    var win = button.QsWindow.window
    if (!win || !win.screen) { attention = true; return }
    var p = button.mapToItem(null, button.width / 2, button.height / 2)
    var pos = bar ? bar.position : "top"
    var sw = win.screen.width, sh = win.screen.height
    welcome.toX = pos === "right" ? sw - win.width + p.x : p.x
    welcome.toY = pos === "bottom" ? sh - win.height + p.y : p.y
    // The last line of the installing terminal is near its bottom-left corner.
    welcome.fromX = from ? Math.max(0, Math.min(sw, from.x - win.screen.x + Math.min(from.w * 0.5, Style.space(260)))) : sw / 2
    welcome.fromY = from ? Math.max(0, Math.min(sh, from.y - win.screen.y + from.h - Style.space(40))) : sh * 0.6
    welcome.screenFor = win.screen
    welcome.active = true
  }

  Loader {
    id: welcome
    property real fromX: 0
    property real fromY: 0
    property real toX: 0
    property real toY: 0
    property var screenFor: null
    active: false
    sourceComponent: Welcome {
      screen: welcome.screenFor
      fromX: welcome.fromX
      fromY: welcome.fromY
      toX: welcome.toX
      toY: welcome.toY
      label: strings.t("welcome")
      onLanded: root.attention = true
      onFinished: welcome.active = false
    }
  }

  // Local and read-only.
  function refresh() {
    if (statusProc.running) return
    loading = true
    statusProc.running = true
  }

  // Called by the base Panel's IPC and by the bar.
  function open() {
    if (stage === "done") peek = true
    attention = false
    refresh()
    controller.show()
  }

  function runInTerminal(action) {
    var args = Model.terminalArgs(action)
    if (args === "") return
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation", Model.shellQuote(cli) + " " + args])
    close()
  }

  Process {
    id: statusProc
    command: [root.cli, "status", "--json"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.status = Model.parseStatus(String(text || "").substring(0, 2097152))
    }
    onExited: root.loading = false
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.glyph
    foreground: root.attention ? Commons.Color.accent : root.barForeground
    scale: 1
    SequentialAnimation on scale {
      running: root.attention
      loops: Animation.Infinite
      alwaysRunToEnd: true
      NumberAnimation { to: 1.45; duration: 520; easing.type: Easing.OutCubic }
      NumberAnimation { to: 1.0; duration: 620; easing.type: Easing.InOutSine }
      PauseAnimation { duration: 500 }
    }
    tooltipText: root.opened ? "" : strings.t("tooltip")
    onPressed: function(b) {
      if (b !== Qt.LeftButton) return
      if (root.opened) root.close()
      else root.open()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: detail
    contentWidth: fittedContentWidth(Style.space(640))
    contentHeight: fittedContentHeight(detail.implicitHeight, Style.space(820))

    Detail {
      id: detail
      anchors.left: parent.left
      anchors.right: parent.right
      strings: strings
      status: root.status
      logo: root.logo
      loading: root.loading
      roomHeight: Math.min(Style.space(820), panel.availableCardHeight > 0 ? panel.availableCardHeight : Style.space(820)) - panel.verticalContentInset

      onCloseRequested: root.close()
      onRunRequested: function(action) { root.runInTerminal(action) }
      onRefreshRequested: root.refresh()
    }
  }
}
