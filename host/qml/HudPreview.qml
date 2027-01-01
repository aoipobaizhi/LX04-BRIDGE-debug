import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Lx04 1.0

ApplicationWindow {
    id: win
    objectName: "hudPreviewWin"
    title: "编辑监视卡片  ·  LX04"
    visible: true
    width: 1050; height: 675
    minimumWidth: 720; minimumHeight: 420
    font.family: "Microsoft YaHei"
    color: chrome
    readonly property bool dark: palette.window.hslLightness < 0.5
    readonly property color chrome: dark ? "#202020" : "#F4F5F7"
    readonly property color panel: dark ? "#2C2C2C" : "white"
    readonly property color stroke: dark ? "#444444" : "#DDDFE3"
    readonly property color muted: dark ? "#B3B5BC" : "#636772"
    readonly property color ink: dark ? "#F3F5F9" : "#172235"
    readonly property color accent: dark ? "#72C7FF" : "#0064AC"
    readonly property int gen: hud.gen
    property int card: 0
    readonly property bool isMulti: { win.gen; return hud.multiDisk(card) }
    readonly property var subs: { win.gen; return hud.subMetricIndexes(card) }
    readonly property bool shift: { win.gen; return hud.valueShift(card) }
    function swap(i) {
        if (i < 0 || i > 3) return
        hud.swapCards(card, i)
        card = i
    }
    onClosing: hud.closePreview()
    Timer {
        interval: 1200; running: win.visible; repeat: true
        onTriggered: hud.tick()
    }

    component Paper: Rectangle {
        id: paper
        default property alias contents: column.data
        Layout.fillWidth: true
        color: win.panel
        radius: 9; border.color: win.stroke
        implicitHeight: column.implicitHeight + 26
        ColumnLayout {
            id: column
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 13 }
            spacing: 10
        }
    }
    component RowName: Label {
        color: win.ink; font.pixelSize: 13; Layout.preferredWidth: 64
    }
    component Hint: Label {
        Layout.fillWidth: true; Layout.minimumWidth: 0
        font.pixelSize: 12; color: win.muted; wrapMode: Text.Wrap
    }
    component Combo: ComboBox {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        popup.height: Math.min(255, win.height - 80, popup.contentItem.contentHeight + popup.topPadding + popup.bottomPadding)
    }
    component Swatch: AbstractButton {
        id: swatch
        required property string which
        required property string label
        Layout.preferredWidth: 35
        implicitHeight: 32
        Accessible.name: label
        hoverEnabled: true
        ToolTip.visible: hovered
        ToolTip.text: label
        onClicked: hud.pickColor(win.card, which)
        background: Rectangle {
            color: "transparent"; border.color: swatch.hovered || swatch.visualFocus ? win.accent : win.stroke
            radius: 6
            Rectangle {
                anchors.fill: parent; anchors.margins: 5; radius: 3
                color: {
                    win.gen
                    if (swatch.which === "title") return hud.titleColor(win.card)
                    if (swatch.which === "valueTo") return hud.valueColorTo(win.card)
                    return hud.valueColor(win.card)
                }
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent; anchors.margins: 16; spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Label { text: "监视卡片"; font.pixelSize: 22; font.bold: true; color: win.ink }
            Item { Layout.fillWidth: true }
            Switch {
                text: "浅色"
                checked: { win.gen; return hud.light }
                onClicked: hud.setLight(checked)
            }
            Button { text: "恢复默认"; onClicked: resetDialog.open() }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            Repeater {
                model: 4
                AbstractButton {
                    id: tile
                    objectName: "cardSlot" + index
                    property bool active: win.card === index
                    Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.minimumWidth: 0
                    implicitHeight: 56
                    hoverEnabled: true
                    text: { win.gen; return hud.metricLabels[hud.metricIndex(index)] || "" }
                    onClicked: win.card = index
                    background: Rectangle {
                        radius: 8
                        border.color: tile.active || tile.visualFocus ? win.accent : win.stroke
                        color: tile.active ? (win.dark ? "#17374D" : "#E7F4FF") : tile.hovered ? win.stroke : win.panel
                    }
                    contentItem: RowLayout {
                        spacing: 8
                        Rectangle {
                            Layout.leftMargin: 11; width: 25; height: 25; radius: 6
                            color: tile.active ? win.accent : win.chrome
                            Text { anchors.centerIn: parent; text: index + 1; color: tile.active ? win.panel : win.ink; font.bold: true }
                        }
                        Label {
                            Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.rightMargin: 6
                            text: tile.text; font.pixelSize: 13; font.bold: tile.active
                            elide: Text.ElideRight; color: tile.active ? win.accent : win.ink
                        }
                    }
                }
            }
        }
        RowLayout {
            Layout.fillHeight: true; Layout.fillWidth: true; spacing: 14
            ColumnLayout {
                Layout.preferredWidth: win.width * .46
                Layout.fillHeight: true; Layout.fillWidth: true; Layout.minimumWidth: 270
                spacing: 8
                HudView {
                    id: preview
                    objectName: "hudView"
                    editor: hud
                    samples: host.hudSamples
                    light: hud.light
                    Layout.fillWidth: true; Layout.minimumWidth: 0
                    Layout.preferredHeight: Math.max(160, Math.min(width * .6, win.height - 265))
                    Layout.minimumHeight: 148
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: mouse => {
                            const w = Math.min(width, height * 5 / 3)
                            const x = (mouse.x - (width - w) / 2) / w
                            if (x >= 0 && x < 1) win.card = Math.floor(x * 4)
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Label { text: "位置 " + (win.card + 1) + " / 4"; color: win.ink }
                    Item { Layout.fillWidth: true }
                    Button { objectName: "moveLeft"; text: "左移"; enabled: win.card > 0; onClicked: win.swap(win.card - 1) }
                    Button { objectName: "moveRight"; text: "右移"; enabled: win.card < 3; onClicked: win.swap(win.card + 1) }
                }
                Hint {
                    visible: win.height > 510
                    text: "点击卡片选择位置，左右移动会一并交换指标、标题和样式。预览不包含音箱背景。"
                }
                Item { Layout.fillHeight: true }
            }

            ScrollView {
                id: hudEditor
                objectName: "hudEditor"
                Layout.fillWidth: true; Layout.fillHeight: true
                Layout.preferredWidth: win.width * .50; Layout.minimumWidth: 350
                clip: true; rightPadding: 14; contentWidth: availableWidth
                ColumnLayout {
                    width: hudEditor.availableWidth
                    spacing: 10
                    Paper {
                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: "卡片内容"; color: win.ink; font.bold: true; font.pixelSize: 16 }
                            Item { Layout.fillWidth: true }
                            Button { objectName: "chooseCard"; text: "更换卡片  ·  " + hud.metricLabels.length; onClicked: picker.open() }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            RowName { text: "主指标" }
                            Combo {
                                objectName: "mainMetric"
                                model: hud.metricLabels
                                currentIndex: { win.gen; return hud.metricIndex(win.card) }
                                onActivated: i => hud.setMetric(win.card, i)
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            RowName { text: "标题" }
                            TextField {
                                id: titleField
                                objectName: "cardTitle"
                                Layout.fillWidth: true; Layout.minimumWidth: 0
                                maximumLength: 8
                                placeholderText: "自动标题"
                                text: { win.gen; return hud.cardTitle(win.card) }
                                onTextEdited: hud.setTitle(win.card, text)
                            }
                            Swatch { which: "title"; label: "标题颜色" }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            RowName { text: "数字字号" }
                            SpinBox {
                                objectName: "mainSize"
                                from: 12; to: 56; editable: true
                                value: { win.gen; return hud.valueSize(win.card) }
                                onValueModified: hud.setValueSize(win.card, value)
                            }
                            Item { Layout.fillWidth: true }
                            Swatch { which: "value"; label: "数值颜色" }
                            Swatch { which: "valueTo"; label: "高负载颜色"; visible: win.shift }
                        }
                        Switch {
                            text: "按使用率渐变"
                            checked: win.shift
                            onClicked: hud.setValueShift(win.card, checked)
                        }
                        Hint {
                            visible: win.isMulti
                            text: "多盘卡片使用独立布局。可在「卡片与背景」设置盘符及顺序。"
                        }
                    }
                    Paper {
                        visible: !win.isMulti
                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: "辅助信息"; font.bold: true; color: win.ink; font.pixelSize: 16 }
                            Item { Layout.fillWidth: true }
                            Button {
                                objectName: "addSub"
                                text: "添加一行"
                                enabled: win.subs.length < 4
                                onClicked: hud.addSub(win.card)
                            }
                        }
                        Repeater {
                            model: win.subs.length
                            RowLayout {
                                Layout.fillWidth: true
                                RowName { text: "第 " + (index + 1) + " 行" }
                                Combo {
                                    objectName: "subMetric" + index
                                    model: hud.subLabels
                                    currentIndex: win.subs[index] === undefined ? -1 : win.subs[index]
                                    onActivated: i => hud.setSubMetric(win.card, index, i)
                                }
                                Button {
                                    text: "移除"; Layout.preferredWidth: 60
                                    onClicked: hud.removeSub(win.card, index)
                                }
                            }
                        }
                        RowLayout {
                            RowName { text: "小字字号" }
                            SpinBox {
                                from: 8; to: 28; editable: true
                                value: { win.gen; return hud.subSize(win.card) }
                                onValueModified: hud.setSubSize(win.card, value)
                            }
                        }
                    }
                    Paper {
                        visible: !win.isMulti
                        RowLayout {
                            Layout.fillWidth: true
                            Switch {
                                id: chart
                                objectName: "showChart"
                                text: "折线"
                                checked: { win.gen; return hud.chartOn(win.card) }
                                onClicked: hud.setChart(win.card, checked)
                            }
                            Combo {
                                objectName: "chartMetric"
                                enabled: chart.checked
                                model: hud.chartLabels
                                currentIndex: { win.gen; return hud.chartIndex(win.card) }
                                onActivated: i => hud.setChartMetric(win.card, i)
                            }
                        }
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Hint { text: host.hudSyncNote }
            Button {
                objectName: "applyLayout"
                text: "应用到音箱"; highlighted: true; enabled: host.connected
                onClicked: { hud.saveNow(); host.applyHud() }
            }
            Button { text: "完成"; onClicked: win.close() }
        }
    }
    Popup {
        id: picker
        objectName: "cardLibrary"
        anchors.centerIn: parent
        width: Math.min(win.width - 40, 910); height: Math.min(win.height - 42, 638)
        padding: 18
        modal: true; focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle { color: win.chrome; radius: 12; border.color: win.stroke }
        contentItem: ColumnLayout {
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                Label { text: "替换第 " + (win.card + 1) + " 张卡片"; font.bold: true; font.pixelSize: 20; color: win.ink }
                Item { Layout.fillWidth: true }
                Button { text: "取消"; onClicked: picker.close() }
            }
            Hint { text: "选择一个指标，同时替换标题、辅助信息和折线，保留配色与字号。缺少读数时显示 —。" }
            ScrollView {
                id: cardGrid
                clip: true; rightPadding: 12
                Layout.fillWidth: true; Layout.fillHeight: true
                contentWidth: availableWidth
                GridLayout {
                    width: cardGrid.availableWidth
                    columns: width >= 775 ? 5 : 4
                    rowSpacing: 8; columnSpacing: 8
                    Repeater {
                        model: hud.gallery
                        AbstractButton {
                            id: pick
                            property string key: modelData.key
                            property bool active: { win.gen; return hud.metricLabels[hud.metricIndex(win.card)] === modelData.label }
                            objectName: "pick_" + key
                            Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.minimumWidth: 0
                            implicitHeight: 76
                            hoverEnabled: true
                            text: modelData.label
                            onClicked: { hud.replaceCard(win.card, key); picker.close() }
                            background: Rectangle {
                                color: pick.active ? (win.dark ? "#193A52" : "#E2F3FF") : pick.hovered ? win.stroke : win.panel
                                radius: 8; border.color: pick.active || pick.hovered || pick.visualFocus ? win.accent : win.stroke
                            }
                            contentItem: ColumnLayout {
                                spacing: 3
                                Label {
                                    Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.leftMargin: 10; Layout.rightMargin: 8
                                    Layout.topMargin: 9
                                    text: pick.text; elide: Text.ElideRight
                                    font.pixelSize: 12; color: pick.active ? win.accent : win.muted
                                }
                                Label {
                                    Layout.leftMargin: 10; Layout.rightMargin: 8; Layout.bottomMargin: 9
                                    Layout.minimumWidth: 0; Layout.fillWidth: true
                                    text: {
                                        let value = host.hudSamples[pick.key]
                                        if (pick.key === "disks") return value && value.length ? value.map(row => row[0]).join("  ") : "—"
                                        return value || "—"
                                    }
                                    font.pixelSize: 17; font.bold: true; elide: Text.ElideRight; color: win.ink
                                    ToolTip.visible: pick.hovered && truncated
                                    ToolTip.text: text
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    Dialog {
        id: resetDialog
        anchors.centerIn: parent
        title: "恢复四张卡片的默认布局？"
        modal: true
        standardButtons: Dialog.Ok | Dialog.Cancel
        onAccepted: hud.reset()
    }
}
