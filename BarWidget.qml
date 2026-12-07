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

  implicitWidth: vertical ? barSize : Style.bar.iconSlot
  implicitHeight: vertical ? Style.bar.iconSlot : barSize

  // Local and read-only.
  function refresh() {
    if (statusProc.running) return
    loading = true
    statusProc.running = true
  }

  // Called by the base Panel's IPC and by the bar.
  function open() {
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
