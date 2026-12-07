import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// The panel. Names and details shown here came from files and from other
// computers, so every Text is PlainText.
PanelKeyCatcher {
  id: root

  property var strings: null
  property var status: Model.emptyStatus()
  property var logo: ({ cols: 0, rows: 0, runs: [] })
  property bool loading: false
  property real roomHeight: Style.space(760)

  readonly property color fg: Commons.Color.popups.text
  readonly property int px: Math.max(1, Math.round(Style.space(2)))   // one logo cell
  readonly property real labelWidth: Style.space(78)

  signal runRequested(string action)
  signal refreshRequested()

  function t(key) { return strings ? strings.t(key) : key }
  function tn(key, n) { return strings ? strings.tn(key, n).arg(Commons.I18n.formatNumber(n, 0)) : key }
  function n(value) { return Commons.I18n.formatNumber(value, 0) }

  function when(iso) {
    var d = Model.dateOf(iso)
    return d ? d.toLocaleString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat) : ""
  }

  function gib(value) { return t("unit.gib").arg(Commons.I18n.formatNumber(value, value < 100 ? 1 : 0)) }

  function uptime(seconds) {
    var p = Model.uptimeParts(seconds)
    return p.days > 0 ? t("uptime.days").arg(p.days).arg(p.hours) : t("uptime.hours").arg(p.hours).arg(p.minutes)
  }

  // "44 apps · 10 plugins · theme Chromancer · ..."
  function movesLine(m) {
    var parts = [tn("moves.apps", m.apps), tn("moves.plugins", m.plugins)]
    if (m.themes > 0) parts.push(tn("moves.themes", m.themes))
    if (m.theme !== "") parts.push(t("moves.theme").arg(m.theme))
    if (m.font !== "") parts.push(t("moves.font").arg(m.font))
    if (m.bar) parts.push(t("moves.bar"))
    parts.push(tn("moves.config", m.config))
    if (m.extensions > 0) parts.push(tn("moves.extensions", m.extensions))
    parts.push(t("moves.defaults"))
    return parts.join(" · ")
  }

  // The spec sheet for one computer. `level` (0..1) draws a meter; empty values are left out.
  function cardRows(m) {
    var rows = []
    function add(key, value, level, warn) {
      if (value !== "") rows.push({ label: t(key), value: value, level: level === undefined ? -1 : level, warn: warn === true })
    }
    add("card.host", m.model)
    add("card.cpu", m.cpu !== "" && m.threads > 0 ? t("card.cpuThreads").arg(m.cpu).arg(n(m.threads)) : m.cpu)
    add("card.gpu", m.gpu)
    add("card.display", m.display)
    add("card.memory", m.memoryGib >= 0 ? gib(m.memoryGib) : "")
    if (m.diskTotalGib > 0 && m.diskFreeGib >= 0) {
      var used = Math.max(0, m.diskTotalGib - m.diskFreeGib)
      add("card.disk", t("card.diskValue").arg(gib(used)).arg(gib(m.diskTotalGib)), used / m.diskTotalGib, used / m.diskTotalGib > 0.9)
    }
    if (m.battery >= 0)
      add("card.battery", m.batteryHealth >= 0 ? t("card.batteryValue").arg(m.battery).arg(m.batteryHealth) : t("card.percent").arg(m.battery),
          m.battery / 100, m.battery < 15)
    add("card.os", m.omarchy !== "" ? t("card.osValue").arg(m.omarchy) : "")
    add("card.kernel", m.kernel)
    add("card.packages", m.packages >= 0 ? n(m.packages) : "")
    add("card.theme", m.theme)
    add("card.uptime", m.uptime >= 0 ? uptime(m.uptime) : "")
    add("card.network", m.address)
    return rows
  }

  implicitHeight: column.implicitHeight

  onTextKey: function(text, modifiers) {
    if (text === "r") refreshRequested()
    else if (text === "s") runRequested("send")
  }

  component Caption: Text {
    textFormat: Text.PlainText
    color: root.fg
    opacity: 0.6
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.Wrap
  }

  // A small label in a box: BASELINE, ONLINE, ...
  component Pill: Rectangle {
    id: pill
    property string text: ""
    property color tone: root.fg
    property color ink: root.fg
    property bool filled: false
    implicitWidth: pillText.implicitWidth + Style.space(12)
    implicitHeight: pillText.implicitHeight + Style.space(4)
    radius: Style.space(3)
    color: filled ? tone : "transparent"
    border.width: 1
    border.color: tone
    Text {
      id: pillText
      anchors.centerIn: parent
      textFormat: Text.PlainText
      text: pill.text
      color: pill.filled ? pill.ink : pill.tone
      font.family: Style.font.family
      font.pixelSize: Style.font.caption * 0.85
      font.letterSpacing: Style.space(1)
      font.bold: true
    }
  }

  // The two things this plugin does, as large as they deserve.
  component BigButton: Rectangle {
    id: big
    property string title: ""
    property string hint: ""
    property bool primary: false
    signal clicked()
    implicitHeight: bigText.implicitHeight + Style.space(28)
    radius: Style.space(6)
    color: bigArea.containsMouse ? Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, primary ? 0.28 : 0.14)
                                 : primary ? Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, 0.16) : "transparent"
    border.width: 1
    border.color: Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, primary || bigArea.containsMouse ? 0.9 : 0.4)
    Behavior on color { ColorAnimation { duration: Style.duration(120) } }
    Column {
      id: bigText
      x: Style.space(16)
      width: parent.width - Style.space(32)
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(4)
      Text {
        textFormat: Text.PlainText
        width: parent.width
        text: big.title
        color: Commons.Color.accent
        font.family: Style.font.family
        font.pixelSize: Style.font.body * 1.2
        font.bold: true
      }
      Text {
        textFormat: Text.PlainText
        width: parent.width
        text: big.hint
        color: root.fg
        opacity: 0.7
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        wrapMode: Text.Wrap
      }
    }
    MouseArea {
      id: bigArea
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: big.clicked()
    }
  }

  Column {
    id: column
    width: parent.width
    spacing: Style.space(14)

    Item {
      id: header
      width: parent.width
      implicitHeight: heading.implicitHeight
      Column {
        id: heading
        anchors.left: parent.left
        anchors.right: refresh.left
        anchors.rightMargin: Style.space(8)
        spacing: Style.space(2)
        Text {
          textFormat: Text.PlainText
          width: parent.width
          text: root.t("title")
          color: root.fg
          font.family: Style.font.family
          font.pixelSize: Style.font.body * 1.35
          font.bold: true
        }
        Caption { width: parent.width; text: root.t("subtitle") }
      }
      Button {
        id: refresh
        anchors.right: parent.right
        anchors.top: parent.top
        text: root.t("action.refresh")
        fontSize: Style.font.caption
        onClicked: root.refreshRequested()
      }
    }

    Row {
      id: choices
      width: parent.width
      spacing: Style.space(10)
      BigButton {
        width: (parent.width - parent.spacing) / 2
        height: Math.max(implicitHeight, receiveButton.implicitHeight)
        primary: true
        title: root.t("action.send")
        hint: root.t("action.sendHint")
        onClicked: root.runRequested("send")
      }
      BigButton {
        id: receiveButton
        width: (parent.width - parent.spacing) / 2
        height: Math.max(implicitHeight, parent.children[0].implicitHeight)
        title: root.t("action.receive")
        hint: root.t("action.receiveHint")
        onClicked: root.runRequested("receive")
      }
    }

    // What a send would carry, and what it never does.
    Column {
      id: moves
      width: parent.width
      spacing: Style.space(3)
      Caption {
        width: parent.width
        visible: !root.status.ok
        text: root.loading ? root.t("loading") : root.t("error")
      }
      Repeater {
        model: root.status.ok ? [{ label: root.t("moves.label"), value: root.movesLine(root.status.moves) },
                                 { label: root.t("stays.label"), value: root.t("stays.value") }] : []
        Item {
          id: line
          required property var modelData
          width: parent.width
          implicitHeight: lineValue.implicitHeight
          Text {
            textFormat: Text.PlainText
            width: root.labelWidth
            text: line.modelData.label
            color: Commons.Color.accent
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
            font.bold: true
          }
          Text {
            id: lineValue
            textFormat: Text.PlainText
            x: root.labelWidth
            width: parent.width - x
            text: line.modelData.value
            color: root.fg
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
          }
        }
      }
      Repeater {
        model: root.status.notes
        Caption {
          required property string modelData
          x: root.labelWidth
          width: parent.width - x
          text: modelData
        }
      }
    }

    // A setup was applied here: offer the way back.
    Item {
      id: undoRow
      width: parent.width
      visible: root.status.undo !== null
      implicitHeight: visible ? Math.max(undoText.implicitHeight, undoButton.implicitHeight) : 0
      Caption {
        id: undoText
        anchors.left: parent.left
        anchors.right: undoButton.left
        anchors.rightMargin: Style.space(8)
        anchors.verticalCenter: parent.verticalCenter
        opacity: 0.8
        text: root.status.undo === null ? ""
          : root.when(root.status.undo.when) !== "" ? root.t("undo.line").arg(root.status.undo.from).arg(root.when(root.status.undo.when))
          : root.t("undo.lineNoDate").arg(root.status.undo.from)
      }
      Button {
        id: undoButton
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        text: root.t("action.undo")
        bordered: true
        fontSize: Style.font.caption
        onClicked: root.runRequested("undo")
      }
    }

    Flickable {
      id: cardFlick
      width: parent.width
      // Whatever the screen leaves after the parts above; the cards scroll inside it.
      height: Math.min(cards.implicitHeight, Math.max(Style.space(160),
        root.roomHeight - header.implicitHeight - choices.height - moves.implicitHeight
        - (undoRow.visible ? undoRow.implicitHeight + column.spacing : 0) - column.spacing * 3))
      contentHeight: cards.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      visible: root.status.cards.length > 0

      Column {
        id: cards
        width: cardFlick.width
        spacing: Style.space(10)

        Repeater {
          model: root.status.cards

          // One computer as a spec sheet, drawn in its own theme colors.
          Rectangle {
            id: card
            required property var modelData
            readonly property var m: modelData
            readonly property color ink: m.foreground !== "" ? m.foreground : root.fg
            readonly property color tint: m.accent !== "" ? m.accent : Commons.Color.accent
            readonly property color paper: m.background !== "" ? m.background : Commons.Color.popups.background
            readonly property real pad: Style.space(14)
            width: cards.width
            implicitHeight: sheet.implicitHeight + pad * 2
            height: implicitHeight
            color: paper
            border.width: 1
            border.color: Qt.rgba(tint.r, tint.g, tint.b, 0.7)
            radius: Style.space(6)

            Column {
              id: sheet
              x: card.pad
              y: card.pad
              width: parent.width - card.pad * 2
              spacing: Style.space(12)

            Item {
              width: parent.width
              implicitHeight: Math.max(art.implicitHeight, specs.implicitHeight)

              // The Omarchy mark in this machine's accent, with its palette underneath.
              Column {
                id: art
                width: root.logo.cols * root.px
                spacing: Style.space(10)
                                    visible: root.logo.cols > 0
                Item {
                  width: parent.width
                  height: root.logo.rows * root.px * 2
                  Repeater {
                    model: root.logo.runs
                    Rectangle {
                      required property var modelData
                      x: modelData.x * root.px
                      y: modelData.y * root.px * 2
                      width: modelData.w * root.px
                      height: root.px * 2
                      color: card.tint
                    }
                  }
                }
                Row {
                  id: swatches
                  readonly property int count: card.m.palette.length
                  spacing: Style.space(3)
                  visible: count > 0
                  Repeater {
                    model: card.m.palette
                    Rectangle {
                      required property string modelData
                      width: Math.floor((art.width - swatches.spacing * (swatches.count - 1)) / Math.max(1, swatches.count))
                      height: Style.space(8)
                      radius: Style.space(1)
                      color: modelData
                    }
                  }
                }
              }

              Column {
                id: specs
                anchors.left: art.visible ? art.right : parent.left
                anchors.leftMargin: art.visible ? Style.space(18) : 0
                anchors.right: parent.right
                spacing: Style.space(6)

                Item {
                  width: parent.width
                  implicitHeight: Math.max(title.implicitHeight, pills.implicitHeight)
                  Text {
                    id: title
                    textFormat: Text.PlainText
                    anchors.left: parent.left
                    anchors.right: pills.left
                    anchors.rightMargin: Style.space(8)
                    anchors.verticalCenter: parent.verticalCenter
                    text: card.m.name
                    color: card.tint
                    font.family: Style.font.family
                    font.pixelSize: Style.font.body * 1.25
                    font.bold: true
                    elide: Text.ElideRight
                  }
                  Row {
                    id: pills
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    Pill {
                      text: root.t("card." + card.m.relation)
                      tone: card.tint
                      ink: card.paper
                      filled: card.m.relation === "self"
                    }
                  }
                }

                Rectangle {
                  width: parent.width
                  height: 1
                  color: card.tint
                  opacity: 0.35
                }

                Column {
                  width: parent.width
                  spacing: Style.space(1)
                  Repeater {
                    model: root.cardRows(card.m)
                    Item {
                      id: fact
                      required property var modelData
                      width: parent.width
                      implicitHeight: factValue.implicitHeight
                      Text {
                        textFormat: Text.PlainText
                        width: root.labelWidth
                        text: fact.modelData.label
                        color: card.tint
                        font.family: Style.font.family
                        font.pixelSize: Style.font.caption
                        font.bold: true
                        elide: Text.ElideRight
                      }
                      Rectangle {
                        id: meter
                        visible: fact.modelData.level >= 0
                        x: root.labelWidth
                        anchors.verticalCenter: parent.verticalCenter
                        width: visible ? Style.space(88) : 0
                        height: Style.space(6)
                        radius: height / 2
                        color: Qt.rgba(card.ink.r, card.ink.g, card.ink.b, 0.15)
                        Rectangle {
                          width: Math.max(parent.height, parent.width * Math.min(1, fact.modelData.level))
                          height: parent.height
                          radius: parent.radius
                          color: fact.modelData.warn ? Commons.Color.urgent : card.tint
                        }
                      }
                      Text {
                        id: factValue
                        textFormat: Text.PlainText
                        x: root.labelWidth + (meter.visible ? meter.width + Style.space(8) : 0)
                        width: parent.width - x
                        text: fact.modelData.value
                        color: card.ink
                        font.family: Style.font.family
                        font.pixelSize: Style.font.caption
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                      }
                    }
                  }
                }
              }
            }

              Text {
                textFormat: Text.PlainText
                width: parent.width
                visible: card.m.relation !== "self" && root.when(card.m.when) !== ""
                text: root.t(card.m.relation === "sent" ? "card.sentWhen" : "card.receivedWhen").arg(root.when(card.m.when))
                color: card.ink
                opacity: 0.55
                font.family: Style.font.family
                font.pixelSize: Style.font.caption * 0.9
                wrapMode: Text.Wrap
              }
            }
          }
        }
      }
    }
  }
}
