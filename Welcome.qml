import QtQuick
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons

// Played once, the first time omamove appears on a computer: a comet leaves the
// window that installed it, lands on the bar icon, and a short label says what
// to do. It is a click-through layer that removes itself when it is finished.
PanelWindow {
  id: win

  property real fromX: width / 2
  property real fromY: height / 2
  property real toX: width / 2
  property real toY: 0
  property string label: ""
  // Its own vivid colours on every theme: a hot orange head burning down to purple.
  readonly property color hot: "#ff7a00"
  readonly property color cool: "#a12bff"
  function blend(k) {
    k = Math.max(0, Math.min(1, k))
    return Qt.rgba(hot.r + (cool.r - hot.r) * k, hot.g + (cool.g - hot.g) * k, hot.b + (cool.b - hot.b) * k, 1)
  }
  signal landed()
  signal finished()

  anchors { top: true; bottom: true; left: true; right: true }
  color: "transparent"
  exclusionMode: ExclusionMode.Ignore
  WlrLayershell.layer: WlrLayer.Overlay
  WlrLayershell.namespace: "omamove-welcome"
  WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
  mask: Region {}

  // Progress along the flight, 0..1. The path is a curve that swings out
  // sideways first, so it reads as flying rather than sliding.
  property real t: 0
  readonly property real bendX: fromX + (toX - fromX) * 0.15 - (toY - fromY) * 0.35
  readonly property real bendY: fromY + (toY - fromY) * 0.55 + (toX - fromX) * 0.12
  function px(u) { u = Math.max(0, Math.min(1, u)); return (1 - u) * (1 - u) * fromX + 2 * (1 - u) * u * bendX + u * u * toX }
  function py(u) { u = Math.max(0, Math.min(1, u)); return (1 - u) * (1 - u) * fromY + 2 * (1 - u) * u * bendY + u * u * toY }

  readonly property real unit: Style.space(1)
  property real burst: 0
  property real labelOpacity: 0
  property real cometOpacity: 0

  // Tail: dots that sit a little further back along the same curve.
  Repeater {
    model: 120
    Rectangle {
      required property int index
      readonly property real u: win.t - index * 0.0032
      readonly property real fade: 1 - index / 120
      visible: u > 0 && win.t < 1
      width: Math.max(win.unit * 2.5, win.unit * 12 * fade)
      height: width
      radius: width / 2
      x: win.px(u) - width / 2
      y: win.py(u) - height / 2
      color: win.blend(index / 45)
      opacity: win.cometOpacity * Math.pow(fade, 0.8) * 0.95
    }
  }

  // Head: a white-hot core inside two soft halos.
  Repeater {
    model: [{ size: 34, alpha: 0.14, white: false }, { size: 20, alpha: 0.4, white: false }, { size: 9, alpha: 1, white: true }]
    Rectangle {
      required property var modelData
      visible: win.t < 1
      width: win.unit * modelData.size
      height: width
      radius: width / 2
      x: win.px(win.t) - width / 2
      y: win.py(win.t) - height / 2
      color: modelData.white ? "#fff3dc" : win.hot
      opacity: win.cometOpacity * modelData.alpha
    }
  }

  // Landing: two rings open out from the icon.
  Repeater {
    model: 2
    Rectangle {
      required property int index
      readonly property real b: Math.max(0, Math.min(1, win.burst * 1.4 - index * 0.4))
      visible: b > 0 && b < 1
      width: win.unit * (16 + 90 * b)
      height: width
      radius: width / 2
      x: win.toX - width / 2
      y: win.toY - height / 2
      color: "transparent"
      border.width: Math.max(1, win.unit * 2 * (1 - b))
      border.color: index === 0 ? win.hot : win.cool
      opacity: 1 - b
    }
  }

  // What to do next, tucked under (or beside) the icon.
  Rectangle {
    id: bubble
    readonly property real gap: win.unit * 26
    width: bubbleText.implicitWidth + win.unit * 28
    height: bubbleText.implicitHeight + win.unit * 16
    radius: height / 2
    x: Math.max(win.unit * 8, Math.min(win.width - width - win.unit * 8, win.toX - width / 2))
    y: win.toY < win.height / 2 ? win.toY + gap : win.toY - gap - height
    color: Commons.Color.popups.background
    border.width: Math.max(1, Math.round(win.unit * 1.5))
    border.color: win.hot
    opacity: win.labelOpacity
    scale: 0.92 + 0.08 * win.labelOpacity
    visible: opacity > 0 && win.label !== ""
    Text {
      id: bubbleText
      anchors.centerIn: parent
      textFormat: Text.PlainText
      text: win.label
      color: Commons.Color.popups.text
      font.family: Style.font.family
      font.pixelSize: Style.font.body
      font.bold: true
    }
  }

  SequentialAnimation {
    running: true
    NumberAnimation { target: win; property: "cometOpacity"; from: 0; to: 1; duration: 220 }
    NumberAnimation { target: win; property: "t"; from: 0; to: 1; duration: 1500; easing.type: Easing.InOutCubic }
    ScriptAction { script: win.landed() }
    ParallelAnimation {
      NumberAnimation { target: win; property: "burst"; from: 0; to: 1; duration: 900; easing.type: Easing.OutCubic }
      NumberAnimation { target: win; property: "labelOpacity"; from: 0; to: 1; duration: 350; easing.type: Easing.OutCubic }
    }
    PauseAnimation { duration: 6500 }
    NumberAnimation { target: win; property: "labelOpacity"; to: 0; duration: 500 }
    ScriptAction { script: win.finished() }
  }
}
