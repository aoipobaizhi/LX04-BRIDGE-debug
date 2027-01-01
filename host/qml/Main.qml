import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Lx04 1.0

ApplicationWindow {
    id: win
    visible: false
    title: "LX04 PC Bridge"
    width: 800
    height: 600
    minimumWidth: 560
    minimumHeight: 420
    font.family: "Microsoft YaHei"
    color: chrome
    property bool navOpen: true
    property int uptimeSec: 0
    readonly property bool linkActive: host.connected
    onLinkActiveChanged: uptimeSec = 0
    property var logLines: []
    property int logFilterIndex: 0
    property int scrollTick: 0
    function noteScroll() { scrollTick++ }
    readonly property bool dark: palette.window.hslLightness < 0.5
    readonly property color chrome: dark ? "#202020" : "#F3F3F3"
    readonly property color surface: dark ? "#2C2C2C" : "#FFFFFF"
    readonly property color stroke: dark ? "#3F3F3F" : "#E6E6E6"
    readonly property color muted: dark ? "#9A9A9A" : "#6B6B6B"
    readonly property color ink: dark ? "#F0F0F0" : "#1A1A1A"
    readonly property color accent: "#0078D4"
    readonly property color ok: "#107C10"
    readonly property color warn: "#9D5D00"
    readonly property color err: "#C42B1C"
    readonly property color sel: dark ? "#3B3B3B" : "#E6E6E6"
    readonly property color hover: dark ? "#333333" : "#EEEEEE"
    readonly property var navPages: [
        // lucide-static 1.54.0: house, music, monitor, settings, file-text, info.
        { title: "总览", sub: "连接状态与诊断", glyph: "\ue0f5" },
        { title: "音频", sub: "麦克风与扬声器", glyph: "\ue122" },
        { title: "屏幕", sub: "LX04   ·   800 × 480   ·   " + (host.connected ? (host.uiHidden ? "后台运行" : "已连接") : "未连接"), glyph: "\ue11d" },
        { title: "设置", sub: "监控与系统", glyph: "\ue154" },
        { title: "日志", sub: "调试信息", glyph: "\ue0cc" },
        { title: "关于", sub: "LX04 PC Bridge", glyph: "\ue0f9" }
    ]

    function installNote(tone) {
        if (tone === "ok") return "已安装"
        if (tone === "off") return "未检测"
        return "未安装"
    }
    function toneColor(tone) {
        if (tone === "ok") return win.ok
        if (tone === "warn") return win.warn
        if (tone === "error") return win.err
        return win.muted
    }
    function toneGlyph(tone) {
        if (tone === "ok") return "\ue06c" // check
        if (tone === "warn") return "\ue193" // triangle-alert
        if (tone === "error") return "\ue1b2" // x
        return "\ue076" // circle
    }
    function fmtUptime(sec) {
        const h = Math.floor(sec / 3600)
        const m = Math.floor((sec % 3600) / 60)
        const s = sec % 60
        const z = (n) => (n < 10 ? "0" : "") + n
        return z(h) + ":" + z(m) + ":" + z(s)
    }
    function applyLog() {
        const keys = ["", "INFO", "WARN", "ERROR"]
        const key = keys[win.logFilterIndex] || ""
        const out = []
        for (let i = 0; i < win.logLines.length; i++) {
            const line = win.logLines[i]
            if (!key || line.indexOf("  " + key + "  ") >= 0)
                out.push(line)
        }
        logArea.text = out.join("\n")
    }

    onClosing: (event) => { event.accepted = host.onWindowClosing() }

    FontLoader { id: lucideFont; objectName: "lucideFont"; source: "../assets/lucide.ttf" }

    Timer {
        interval: 1000
        running: host.connected
        repeat: true
        onTriggered: win.uptimeSec += 1
    }
    Timer {
        interval: 2000
        running: win.visible && pages.currentIndex === 2
        repeat: true
        triggeredOnStart: true
        onTriggered: { host.refreshStats(); previewBox.tick() }
    }

    component LucideIcon: Text {
        property string glyph: ""
        font.family: lucideFont.name
        font.pixelSize: 15
        text: glyph
        color: win.ink
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    component HostCombo: ComboBox {
        required property var hostModel
        required property int hostIndex
        property string emptyText: ""
        Layout.fillWidth: true
        font.family: "Microsoft YaHei"
        model: hostModel
        textRole: "display"
        currentIndex: hostIndex
        displayText: count ? currentText : emptyText
        enabled: count > 0
        popup.parent: Overlay.overlay
        popup.closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        function pinPopup() {
            const overlay = Overlay.overlay
            if (overlay === null)
                return
            const p = mapToItem(overlay, 0, height)
            popup.x = p.x
            popup.y = p.y
            if (popup.visible && (p.y < 0 || p.y > overlay.height))
                popup.close()
        }
        popup.onAboutToShow: pinPopup()
        popup.onOpened: pinPopup()
        Connections {
            target: win
            function onScrollTickChanged() { pinPopup() }
        }
    }

    component PageScroll: ScrollView {
        clip: true
        rightPadding: 16
        Layout.minimumWidth: 0
        contentWidth: availableWidth
        visible: StackLayout.isCurrentItem
        enabled: StackLayout.isCurrentItem
        property real _bar: ScrollBar.vertical.position
        on_BarChanged: win.noteScroll()
        Component.onCompleted: {
            const f = contentItem
            if (f && f.contentYChanged)
                f.contentYChanged.connect(win.noteScroll)
        }
    }

    component LevelMeter: Rectangle {
        property real level: 0
        implicitHeight: 22
        Layout.fillWidth: true
        color: "#1E2A44"
        radius: 3
        clip: true
        Rectangle {
            width: Math.max(4, parent.width * Math.min(1.0, parent.level * 2.2))
            height: parent.height
            color: parent.level < 0.35 ? "#3DDC97" : (parent.level < 0.7 ? "#FFB020" : "#FF5C7A")
        }
    }

    component NavBtn: Rectangle {
        required property int pageIndex
        Layout.fillWidth: true
        implicitHeight: 40
        radius: 4
        readonly property var page: win.navPages[pageIndex]
        color: pages.currentIndex === pageIndex ? win.sel : (navHover.containsMouse ? win.hover : "transparent")
        Rectangle {
            width: 3
            height: parent.height - 16
            x: 0
            y: 8
            radius: 1
            color: pages.currentIndex === pageIndex ? win.accent : "transparent"
        }
        LucideIcon {
            x: 11
            width: 22
            height: parent.height
            glyph: page.glyph
        }
        Label {
            x: 37
            width: Math.max(0, parent.width - 45)
            height: parent.height
            verticalAlignment: Text.AlignVCenter
            text: page.title
            color: win.ink
            visible: win.navOpen
            elide: Text.ElideRight
        }
        MouseArea {
            id: navHover
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: pages.currentIndex = pageIndex
        }
    }

    component PageHead: ColumnLayout {
        required property string title
        required property string subtitle
        spacing: 2
        Label {
            text: title
            color: win.ink
            font.pixelSize: 26
            font.bold: true
        }
        Label {
            text: subtitle
            color: win.muted
            font.pixelSize: 13
        }
    }


    component ScreenButton: AbstractButton {
        id: mode
        property int symbol: -1
        property bool selected: false
        property bool tab: false
        property bool showIcon: symbol >= 0 && width > 118
        property color accentInk: win.dark ? "#73C4FF" : "#0064B1"
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.minimumWidth: 0
        implicitHeight: tab ? 36 : (symbol < 0 ? 34 : 56)
        hoverEnabled: true
        Accessible.name: text
        opacity: enabled ? 1 : .55
        background: Rectangle {
            radius: 7
            color: mode.down ? win.sel : mode.tab ? (mode.hovered ? win.hover : "transparent")
                   : mode.selected ? (win.dark ? "#183950" : "#EAF5FF")
                   : mode.hovered ? win.hover : win.surface
            border.color: mode.visualFocus || (mode.selected && !mode.tab) ? mode.accentInk
                        : mode.tab ? "transparent" : win.stroke
            Rectangle {
                visible: mode.tab && mode.selected
                anchors.bottom: parent.bottom
                anchors.horizontalCenter: parent.horizontalCenter
                height: 3
                radius: 2
                width: Math.min(parent.width - 8, caption.implicitWidth)
                color: mode.accentInk
            }
        }
        contentItem: Item {
            readonly property color ink: mode.selected ? mode.accentInk : win.ink
            Row {
                anchors.centerIn: parent
                spacing: 9
                Item {
                    id: sketch
                    width: 25; height: 22
                    visible: mode.showIcon
                    property color tint: mode.selected ? mode.accentInk : win.muted
                    Rectangle {
                        x: 1; y: 2; width: mode.symbol === 2 ? 13 : 22; height: 15; radius: 3
                        color: "transparent"; border.color: sketch.tint; border.width: 1.5
                    }
                    Rectangle { visible: mode.symbol === 1; x: 8; y: 7; width: 17; height: 13; radius: 2; border.color: sketch.tint; color: mode.background.color }
                    Rectangle { visible: mode.symbol === 2; x: 16; y: 5; width: 9; height: 12; radius: 2; border.color: sketch.tint; color: "transparent" }
                    Repeater {
                        model: mode.symbol === 0 ? [5, 9, 7] : []
                        Rectangle { width: 3; height: modelData; x: 6 + index * 5; y: 14-height; radius: 1; color: sketch.tint }
                    }
                    Rectangle { visible: mode.symbol !== 1; x: 7; y: 19; width: 10; height: 1.5; color: sketch.tint }
                }
                Text {
                    id: caption
                    height: 22; verticalAlignment: Text.AlignVCenter
                    font.pixelSize: mode.symbol >= 0 ? 14 : 13
                    font.weight: mode.selected ? Font.DemiBold : Font.Normal
                    color: mode.selected ? mode.accentInk : win.ink
                    text: mode.text
                }
            }
        }
    }

    component ScreenNote: Label {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        color: win.muted
        font.pixelSize: 12
        lineHeight: 1.12
    }

    component FieldName: Label {
        color: win.ink
        font.pixelSize: 13
        Layout.preferredWidth: 78
    }
    component GroupCard: Rectangle {
        id: card
        default property alias extra: body.data
        property string title: ""
        property string status: ""
        property color statusColor: win.ok
        Layout.fillWidth: true
        radius: 6
        border.color: win.stroke
        color: "transparent"
        implicitHeight: inner.implicitHeight + 24
        ColumnLayout {
            id: inner
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.margins: 12
            spacing: 8
            RowLayout {
                visible: card.title.length > 0
                Layout.fillWidth: true
                Label {
                    text: card.title
                    font.bold: true
                    font.pixelSize: 16
                    color: win.ink
                }
                Item { Layout.fillWidth: true }
                Label {
                    text: card.status
                    visible: card.status.length > 0
                    color: card.statusColor
                    font.pixelSize: 13
                }
            }
            ColumnLayout {
                id: body
                Layout.fillWidth: true
                spacing: 8
            }
        }
    }

    component DiagRow: RowLayout {
        property string tone: "off"
        property string label: ""
        property string note: ""
        spacing: 8
        Layout.fillWidth: true
        LucideIcon {
            glyph: win.toneGlyph(tone)
            color: win.toneColor(tone)
            Layout.preferredWidth: 18
        }
        Label {
            text: label
            color: win.ink
            Layout.fillWidth: true
        }
        Label {
            text: note
            color: win.toneColor(tone)
            visible: note.length > 0
            font.pixelSize: 12
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            id: nav
            objectName: "navPane"
            Layout.fillHeight: true
            // Reserve room for the four quality choices and their live readings.
            Layout.preferredWidth: win.navOpen ? Math.min(200, Math.max(136, win.width - 424)) : 52
            color: win.chrome
            clip: true

            ColumnLayout {
                anchors.fill: parent
                anchors.topMargin: 8
                anchors.bottomMargin: 12
                anchors.leftMargin: 6
                anchors.rightMargin: 6
                spacing: 2

                Item {
                    objectName: "navToggle"
                    Layout.fillWidth: true
                    implicitHeight: 40
                    LucideIcon {
                        x: 11
                        width: 22
                        height: parent.height
                        glyph: "\ue115" // menu
                        font.pixelSize: 16
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: win.navOpen = !win.navOpen
                    }
                }

                NavBtn { pageIndex: 0 }
                NavBtn { pageIndex: 1 }
                NavBtn { pageIndex: 2 }
                NavBtn { pageIndex: 3 }
                NavBtn { pageIndex: 4 }
                NavBtn { pageIndex: 5 }

                Item { Layout.fillHeight: true }

                Rectangle {
                    Layout.fillWidth: true
                    height: 1
                    color: win.stroke
                    visible: win.navOpen
                }

                Item {
                    Layout.fillWidth: true
                    Layout.topMargin: 8
                    implicitHeight: 40
                    LucideIcon {
                        x: 11
                        width: 22
                        height: parent.height
                        glyph: host.connected ? "\ue226" : "\ue076" // circle-check / circle
                        color: host.connected ? win.ok : win.muted
                    }
                    ColumnLayout {
                        x: 37
                        width: Math.max(0, parent.width - 45)
                        spacing: 0
                        visible: win.navOpen
                        Label { text: host.connected ? "已连接" : "未连接"; color: win.ink }
                        Label {
                            text: host.connected ? (host.transportIndex > 0 ? "LX04 · WiFi" :
                                  (nav.width < 150 ? "USB / ADB" : "LX04 · USB / ADB")) : "请连接 LX04"
                            color: win.muted
                            font.pixelSize: 11
                            wrapMode: Text.NoWrap
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                    }
                }
            }
        }

        ColumnLayout {
            id: content
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: 12
            spacing: 8

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 6
                color: win.surface
                border.color: win.stroke
                clip: true

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 20
                    anchors.rightMargin: 4
                    spacing: 14

                    PageHead {
                        Layout.rightMargin: 16
                        title: win.navPages[pages.currentIndex].title
                        subtitle: win.navPages[pages.currentIndex].sub
                    }

                    StackLayout {
                        id: pages
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        PageScroll {
                            ColumnLayout {
                                width: parent.width
                                spacing: 16

                                Rectangle {
                                    objectName: "overviewStatus"
                                    Layout.fillWidth: true
                                    radius: 6
                                    color: host.connected ? (win.dark ? "#1C3B2A" : "#E6F4EA") : (host.headline === "连接失败" ? (win.dark ? "#3B1C1F" : "#FDE7E9") : (win.dark ? "#3A3416" : "#FFF4D6"))
                                    implicitHeight: statusCol.implicitHeight + 20
                                    ColumnLayout {
                                        id: statusCol
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.verticalCenter: parent.verticalCenter
                                        anchors.margins: 12
                                        spacing: 4
                                        Label { text: "连接状态"; font.bold: true; font.pixelSize: 16; color: win.ink }
                                        RowLayout {
                                            LucideIcon {
                                                glyph: host.connected ? "\ue226" : "\ue076"
                                                color: host.connected ? win.ok : (host.headline === "连接失败" ? win.err : win.warn)
                                            }
                                            Label {
                                                text: host.disconnecting ? "正在断开…" : host.connected ? "已连接" :
                                                      host.waitingToReconnect ? "等待自动重连" : host.connecting ? "正在连接…" :
                                                      host.headline === "连接失败" ? "连接失败" : "未连接"
                                                font.bold: true
                                                font.pixelSize: 18
                                                color: win.ink
                                            }
                                        }
                                        Label {
                                            text: host.connected ? (host.transportIndex > 0 ? "LX04 · WiFi" : "LX04 · USB / ADB") :
                                                  host.waitingToReconnect ? "30 秒后自动重试，也可立即重试或停止重连。" :
                                                  host.disconnecting ? "正在释放连接和音频设备。" : host.connecting ? "正在连接音箱。" :
                                                  host.headline === "连接失败" ? "无法连接到 LX04。" : "请连接 LX04 设备后开始使用"
                                            wrapMode: Text.Wrap
                                            color: win.ink
                                            Layout.fillWidth: true
                                            Layout.leftMargin: 26
                                        }
                                        Label {
                                            visible: host.connected
                                            text: "连接时间：" + win.fmtUptime(win.uptimeSec)
                                            color: win.muted
                                            Layout.leftMargin: 26
                                        }
                                        Label {
                                            visible: host.connected && host.detail.length > 0
                                            text: host.detail
                                            wrapMode: Text.Wrap
                                            color: win.muted
                                            Layout.fillWidth: true
                                            Layout.leftMargin: 26
                                        }
                                    }
                                }

                                GroupCard {
                                    title: "设备"
                                    Label {
                                        text: host.transportIndex > 0
                                              ? (host.connected ? (host.wifiIp || "LX04") : "WiFi · " + (host.wifiIp || "未填写 IP"))
                                              : (host.connected ? (host.hasDevice ? usbBox.displayText : "LX04") : (host.hasDevice ? usbBox.displayText : "未检测到 LX04"))
                                        font.bold: true
                                        color: win.ink
                                        Layout.fillWidth: true
                                    }
                                    Label {
                                        text: host.connected
                                              ? (host.transportIndex === 2 ? "局域网直连 · 不占用数据线" : (host.transportIndex === 1 ? "无线 ADB · 不占用数据线" : "ADB 已连接 · USB 数据通道正常"))
                                              : (host.transportIndex === 2 ? (host.wifiPaired ? "已配对，可直接连接" : "尚未配对") : (host.transportIndex === 1 ? "无线 ADB · 需要先激活一次" : (host.hasDevice ? "ADB · USB" : "")))
                                        visible: host.connected || host.hasDevice || host.transportIndex > 0
                                        color: win.muted
                                        wrapMode: Text.Wrap
                                        Layout.fillWidth: true
                                    }
                                    HostCombo {
                                        id: usbBox
                                        objectName: "usbBox"
                                        visible: !host.connected && host.transportIndex === 0
                                        hostModel: host.deviceModel
                                        hostIndex: host.deviceIndex
                                        emptyText: "未检测到 LX04"
                                        onActivated: (i) => host.setDeviceIndex(i)
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Button { text: "刷新设备"; visible: host.transportIndex === 0; onClicked: host.refreshDevices() }
                                        Item { Layout.fillWidth: true }
                                        Button {
                                            objectName: "connectButton"
                                            text: host.waitingToReconnect ? "立即重试" : host.headline === "连接失败" ? "重试" : "连接"
                                            highlighted: true
                                            visible: !host.connected && !host.connecting && !host.disconnecting
                                            enabled: host.transportIndex > 0 ? host.wifiIp.length > 0 : host.hasDevice
                                            onClicked: host.connectDevice()
                                        }
                                        Button {
                                            objectName: "disconnectButton"
                                            text: host.waitingToReconnect ? "停止重连" : host.connecting ? "取消连接" : "断开连接"
                                            highlighted: !host.waitingToReconnect
                                            visible: !host.disconnecting && (host.connected || host.connecting || host.waitingToReconnect)
                                            onClicked: host.disconnectDevice()
                                        }
                                    }
                                }

                                GroupCard {
                                    title: "连接方式"
                                    enabled: !host.connecting && !host.waitingToReconnect && !host.disconnecting
                                    ComboBox {
                                        id: transportBox
                                        Layout.fillWidth: true
                                        model: host.transportLabels
                                        currentIndex: host.transportIndex
                                        enabled: !host.connected
                                        onActivated: (i) => host.setTransportIndex(i)
                                    }
                                    Label {
                                        visible: host.transportIndex > 0
                                        text: host.transportIndex === 1
                                              ? "无线 ADB：靠音箱自己的 adb 服务走 WiFi，功能与数据线完全一样（硬件麦、小爱让麦、系统旋转都能用）。首次需要插一次线点「激活无线 ADB」；音箱重启后要再激活一次。"
                                              : "直连模式：不走 adb，只连 17890/17891/17892 三条 TCP 口。不需要数据线，但硬件麦直采、小爱让麦、整机旋转受限（麦克风退回 App 采集）。"
                                        color: win.muted
                                        wrapMode: Text.Wrap
                                        Layout.fillWidth: true
                                    }
                                    RowLayout {
                                        visible: host.transportIndex > 0
                                        Layout.fillWidth: true
                                        TextField {
                                            id: wifiIpField
                                            Layout.fillWidth: true
                                            placeholderText: "音箱 IP，例如 192.168.1.23"
                                            text: host.wifiIp
                                            enabled: !host.connected
                                            onEditingFinished: host.setWifiIp(text)
                                        }
                                        Button {
                                            text: host.wifiBusy ? "…" : "扫描"
                                            visible: host.transportIndex === 2
                                            enabled: !host.connected && !host.wifiBusy
                                            onClicked: host.scanWifi()
                                        }
                                        Button {
                                            text: "读出音箱 IP"
                                            visible: host.transportIndex === 1
                                            enabled: !host.connected
                                            onClicked: host.enableWifiAdb()
                                        }
                                    }
                                    ListView {
                                        visible: host.transportIndex === 2 && host.wifiDevices.length > 0
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: Math.min(120, host.wifiDevices.length * 34)
                                        clip: true
                                        model: host.wifiDevices
                                        delegate: ItemDelegate {
                                            width: ListView.view.width
                                            text: modelData.label
                                            onClicked: host.useWifiDevice(modelData.ip)
                                        }
                                    }
                                    RowLayout {
                                        visible: host.transportIndex === 2
                                        Layout.fillWidth: true
                                        TextField {
                                            id: wifiCodeField
                                            Layout.fillWidth: true
                                            placeholderText: "音箱屏幕上显示的 6 位配对码"
                                            inputMethodHints: Qt.ImhDigitsOnly
                                            text: host.wifiCode
                                            enabled: !host.connected
                                            onEditingFinished: host.setWifiCode(text)
                                        }
                                        Button {
                                            text: "配对"
                                            highlighted: true
                                            enabled: !host.connected && !host.wifiBusy
                                            onClicked: host.pairWifi()
                                        }
                                        Button {
                                            text: "清除配对"
                                            visible: host.wifiPaired
                                            onClicked: host.forgetWifi()
                                        }
                                    }
                                    Label {
                                        visible: host.transportIndex > 0 && host.wifiStatus.length > 0
                                        text: host.wifiStatus
                                        color: win.muted
                                        wrapMode: Text.Wrap
                                        Layout.fillWidth: true
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 12
                                    GroupCard {
                                        objectName: "diagBox"
                                        title: "连接诊断"
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                        Layout.preferredWidth: 1
                                        DiagRow { visible: host.transportIndex !== 2; tone: host.diagAdb; label: "LX04 ADB"; note: host.diagAdb === "warn" ? "未检测到" : (host.diagAdb === "error" ? "未找到 adb" : "") }
                                        DiagRow { tone: host.diagUsb; label: host.transportIndex === 2 ? "WiFi 直连" : (host.transportIndex === 1 ? "无线 ADB 通道" : "USB 数据通道"); note: host.diagUsb === "error" ? "已断开" : (host.diagUsb === "off" ? "未检测" : "") }
                                        DiagRow { tone: host.diagAudio; label: "音频通道"; note: host.diagAudio === "warn" ? "已关闭" : (host.diagAudio === "off" ? "未检测" : "") }
                                        DiagRow { tone: host.diagVb; label: "VB-CABLE"; note: host.diagVb === "warn" ? "未安装" : (host.diagVb === "off" ? "未检测" : "") }
                                        DiagRow { tone: host.diagHifi; label: "Hi-Fi Cable"; note: host.diagHifi === "warn" ? "未安装" : (host.diagHifi === "off" ? "未检测" : "") }
                                        DiagRow { tone: host.diagMirror; label: "镜像通道"; note: host.diagMirror === "warn" ? "未打开" : (host.diagMirror === "off" ? "未检测" : "") }
                                        DiagRow { tone: host.diagToast; label: "系统弹窗通道"; note: host.diagToast === "warn" ? "走 17890" : (host.diagToast === "off" ? "未检测" : "") }
                                        Label {
                                            text: host.diagHint
                                            visible: host.diagHint.length > 0
                                            wrapMode: Text.Wrap
                                            color: win.warn
                                            Layout.fillWidth: true
                                        }
                                        Button { text: "重新检测"; onClicked: host.redetect() }
                                    }
                                    GroupCard {
                                        title: "音频"
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                        Layout.preferredWidth: 1
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: "麦克风"; color: win.muted; font.pixelSize: 12; Layout.fillWidth: true }
                                            Button {
                                                text: host.micMuted ? "取消静音" : "静音麦克风"
                                                enabled: host.connected
                                                onClicked: host.toggleMicMute()
                                                ToolTip.visible: hovered && !enabled
                                                ToolTip.text: "请先连接 LX04"
                                            }
                                        }
                                        LevelMeter { objectName: "micMeter"; level: host.micLevel }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: "扬声器"; color: win.muted; font.pixelSize: 12; Layout.fillWidth: true }
                                            Button {
                                                text: host.spkMuted ? "取消静音" : "静音扬声器"
                                                enabled: host.connected
                                                onClicked: host.toggleSpkMute()
                                                ToolTip.visible: hovered && !enabled
                                                ToolTip.text: "请先连接 LX04"
                                            }
                                        }
                                        LevelMeter { objectName: "spkMeter"; level: host.spkLevel }
                                    }
                                }

                                GroupCard {
                                    objectName: "installPanel"
                                    title: "安装"
                                    status: host.diagVb === "off" ? "未检测" : (host.installOkCount === 3 ? "已全部安装" : host.installOkCount + "/3 已安装")
                                    statusColor: host.diagVb === "off" ? win.muted : (host.installOkCount === 3 ? win.ok : win.warn)
                                    Label {
                                        text: "这些只打开官网下载页，本软件不附带任何安装程序。"
                                        wrapMode: Text.Wrap
                                        color: win.muted
                                        Layout.fillWidth: true
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: "VB-CABLE"; font.bold: true; color: win.ink; Layout.fillWidth: true }
                                        Label {
                                            objectName: "installVbStatus"
                                            text: win.installNote(host.diagVb)
                                            color: win.toneColor(host.diagVb)
                                            font.pixelSize: 12
                                        }
                                    }
                                    Label {
                                        text: "给微信 / QQ 当麦克风。装完官方虚拟声卡后需要重启电脑。"
                                        wrapMode: Text.Wrap
                                        color: win.muted
                                        Layout.fillWidth: true
                                    }
                                    Button { text: "打开 VB-CABLE 官网"; onClicked: host.installVb() }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: "Hi-Fi Cable"; font.bold: true; color: win.ink; Layout.fillWidth: true }
                                        Label {
                                            objectName: "installHifiStatus"
                                            text: win.installNote(host.diagHifi)
                                            color: win.toneColor(host.diagHifi)
                                            font.pixelSize: 12
                                        }
                                    }
                                    Label {
                                        text: "把电脑正在播放的声音送到音箱喇叭。和 VB-CABLE 不是同一根线，装完也要重启。"
                                        wrapMode: Text.Wrap
                                        color: win.muted
                                        Layout.fillWidth: true
                                    }
                                    Button { text: "打开 Hi-Fi Cable 官网"; onClicked: host.installHifi() }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: "MSI Afterburner"; font.bold: true; color: win.ink; Layout.fillWidth: true }
                                        Label {
                                            objectName: "installAfterStatus"
                                            text: win.installNote(host.diagAfter)
                                            color: win.toneColor(host.diagAfter)
                                            font.pixelSize: 12
                                        }
                                    }
                                    Label {
                                        text: "可选。音箱上的 CPU 封装温度要靠它。本程序不能内置，将启动已安装的程序或打开 MSI 官网。"
                                        wrapMode: Text.Wrap
                                        color: win.muted
                                        Layout.fillWidth: true
                                    }
                                    Button { text: "CPU 温度 / Afterburner"; onClicked: host.afterburner() }
                                    Button { text: "重新检测"; onClicked: host.redetect() }
                                }
                            }
                        }

                        PageScroll {
                            ColumnLayout {
                                width: parent.width
                                spacing: 12

                                GroupCard {
                                    title: "麦克风"
                                    status: !host.micEnabled ? "关闭" : (host.xiaoaiIdle ? "交还小爱" : (host.micMuted ? "静音" : "正常"))
                                    statusColor: host.micEnabled && !host.micMuted && !host.xiaoaiIdle ? win.ok : win.muted
                                    LevelMeter { level: host.micLevel }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Switch {
                                            checked: host.micEnabled
                                            onClicked: host.setMicEnabled(checked)
                                        }
                                        HostCombo {
                                            hostModel: host.injectModel
                                            hostIndex: host.injectIndex
                                            emptyText: "暂无设备"
                                            onActivated: (i) => host.setInjectIndex(i)
                                        }
                                    }
                                    Label {
                                        text: "输出到  " + (host.injectLabel || "—")
                                        color: win.muted
                                        wrapMode: Text.Wrap
                                        Layout.fillWidth: true
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Switch {
                                            objectName: "xiaoaiYieldSwitch"
                                            checked: host.xiaoaiYield
                                            onClicked: host.setXiaoaiYield(checked)
                                        }
                                        Label {
                                            text: "空闲时交还小爱麦"
                                            color: win.ink
                                            wrapMode: Text.Wrap
                                            Layout.fillWidth: true
                                        }
                                    }
                                    Label {
                                        text: "电脑没有软件占用麦克风时，可喊「小爱同学」。微信按住说话会抢回，开头可能空一小段。"
                                        wrapMode: Text.Wrap
                                        color: win.muted
                                        Layout.fillWidth: true
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: "微信请选麦克风"; color: win.ink }
                                        Label { text: host.wechatMic; color: win.muted }
                                        Item { Layout.fillWidth: true }
                                        Button {
                                            text: host.micMuted ? "取消静音" : "静音麦克风"
                                            enabled: host.connected
                                            onClicked: host.toggleMicMute()
                                            ToolTip.visible: hovered && !enabled
                                            ToolTip.text: "请先连接 LX04"
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: "麦克风增益"; color: win.ink }
                                        Slider {
                                            Layout.fillWidth: true
                                            from: 0
                                            to: 300
                                            value: host.gainPercent
                                            onMoved: host.setGain(value)
                                        }
                                        Label { text: host.gainLabel; color: win.muted }
                                    }
                                }

                                GroupCard {
                                    title: "扬声器"
                                    status: host.spkEnabled ? (host.spkMuted ? "静音" : "正常") : "关闭"
                                    statusColor: host.spkEnabled && !host.spkMuted ? win.ok : win.muted
                                    LevelMeter { level: host.spkLevel }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Switch {
                                            checked: host.spkEnabled
                                            onClicked: host.setSpkEnabled(checked)
                                        }
                                        HostCombo {
                                            hostModel: host.spkModel
                                            hostIndex: host.spkIndex
                                            emptyText: "暂无设备"
                                            onActivated: (i) => host.setSpkIndex(i)
                                        }
                                    }
                                    Label {
                                        text: "来源  " + (host.spkLabel || "—")
                                        color: win.muted
                                        wrapMode: Text.Wrap
                                        Layout.fillWidth: true
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Switch {
                                            text: "设为默认播放"
                                            checked: host.setDefaultSpk
                                            onClicked: host.setSetDefaultSpk(checked)
                                        }
                                        Item { Layout.fillWidth: true }
                                        Button {
                                            text: host.spkMuted ? "取消静音" : "静音扬声器"
                                            enabled: host.connected
                                            onClicked: host.toggleSpkMute()
                                            ToolTip.visible: hovered && !enabled
                                            ToolTip.text: "请先连接 LX04"
                                        }
                                    }
                                }

                                GroupCard {
                                    title: "其他"
                                    Switch {
                                        text: "同步系统音量"
                                        checked: host.volumeSync
                                        onClicked: host.setVolumeSync(checked)
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Button { text: "试音"; onClicked: host.testTone() }
                                        Button { text: "音箱试音"; onClicked: host.speakerTest() }
                                    }
                                }
                            }
                        }

                        PageScroll {
                            id: screenPage
                            objectName: "screenPage"
                            property int section: 0
                            readonly property bool viewing: host.connected && !host.uiHidden
                            readonly property bool retained: host.extendedDesktop || host.viewingDesktop || !!host.desktopError
                            readonly property bool monitoring: viewing && !host.viewingDesktop && !host.mirrorRunning && host.pcStatsEnabled
                            readonly property var bg: host.hudBackground
                            readonly property bool canSetBg: host.connected && bg.ready && !bg.busy
                            onSectionChanged: contentItem.contentY = 0

                            ColumnLayout {
                                width: screenPage.availableWidth
                                spacing: 10
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    ScreenButton {
                                        objectName: "showStats"
                                        symbol: 0; text: "状态监视"
                                        selected: screenPage.monitoring
                                        enabled: host.connected
                                        onClicked: { screenPage.section = 1; host.showStats() }
                                    }
                                    ScreenButton {
                                        objectName: "showMirror"
                                        symbol: 1; text: "屏幕镜像"
                                        selected: screenPage.viewing && host.mirrorRunning && !host.viewingDesktop
                                        enabled: host.connected
                                        onClicked: { screenPage.section = 0; host.setMirrorEnabled(true) }
                                    }
                                    ScreenButton {
                                        objectName: "viewExtendedDesktop"
                                        symbol: 2
                                        text: host.desktopRestoring ? "恢复中…" : host.desktopError ? "重试扩展屏" : "扩展桌面"
                                        selected: screenPage.viewing && host.viewingDesktop && !host.desktopError
                                        enabled: host.connected && !host.desktopRestoring
                                        onClicked: { screenPage.section = 0; host.setExtendedDesktop(true) }
                                    }
                                }

                                RowLayout {
                                    spacing: 10
                                    Layout.fillWidth: true
                                    Rectangle {
                                        width: 7; height: 7; radius: 4
                                        color: host.desktopError ? "#D58A24" : host.connected ? "#16A271" : win.muted
                                    }
                                    ScreenNote {
                                        objectName: "desktopStatusHint"
                                        text: host.desktopRestoring ? "正在恢复扩展屏，可随时关闭。"
                                            : host.desktopError ? "扩展屏异常 · " + host.desktopError
                                            : !host.connected ? (screenPage.retained ? "扩展屏已保留，连接后可继续查看。" : "连接音箱后可切换画面。")
                                            : host.uiHidden ? "LX04 在后台，选择上方画面即可返回。"
                                            : host.viewingDesktop && host.mirrorRunning ? "扩展屏使用中，可用 Win + Shift + 方向键移动窗口。"
                                            : host.viewingDesktop ? "正在连接扩展屏…"
                                            : screenPage.retained ? "扩展屏已保留，切换画面不会关闭它。"
                                            : host.mirrorRunning ? "正在镜像，点击「状态监视」停止投屏。"
                                            : "选择上方画面即可在音箱显示。"
                                    }
                                    Button {
                                        objectName: "closeExtendedDesktop"
                                        text: "关闭扩展屏"
                                        visible: screenPage.retained
                                        onClicked: host.closeExtendedDesktop()
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    ScreenButton { objectName: "screenStreamTab"; tab: true; text: "投屏设置"; selected: screenPage.section === 0; onClicked: screenPage.section = 0 }
                                    ScreenButton { objectName: "screenHudTab"; tab: true; text: "卡片与背景"; selected: screenPage.section === 1; onClicked: screenPage.section = 1 }
                                    ScreenButton { objectName: "screenDeviceTab"; tab: true; text: "音箱显示"; selected: screenPage.section === 2; onClicked: screenPage.section = 2 }
                                }

                                GroupCard {
                                    id: desktopPanel
                                    objectName: "desktopPanel"
                                    property var config: host.desktopOptions
                                    title: "扩展屏设置"
                                    visible: screenPage.section === 0 && host.extendedDesktop && !host.desktopError && !!config.size
                                    enabled: host.connected && !host.desktopRestoring && !config.busy
                                    status: !host.connected ? "已保留" : config.busy ? "正在应用…" : ""
                                    RowLayout {
                                        Layout.fillWidth: true
                                        FieldName { text: "分辨率" }
                                        ComboBox {
                                            objectName: "desktopSize"
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            model: desktopPanel.config.sizes || []
                                            currentIndex: model.indexOf(desktopPanel.config.size)
                                            popup.height: Math.min(200, popup.contentItem.contentHeight + popup.topPadding + popup.bottomPadding)
                                            onActivated: (i) => host.changeDesktop("size", model[i])
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        FieldName { text: "文字和应用" }
                                        ComboBox {
                                            objectName: "desktopScale"
                                            Layout.fillWidth: true
                                            model: desktopPanel.config.scales || []
                                            currentIndex: model.indexOf(desktopPanel.config.scale)
                                            enabled: count > 1
                                            displayText: count ? currentText : "系统管理"
                                            onActivated: (i) => host.changeDesktop("scale", model[i])
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Repeater {
                                            model: ["800×480", "1000×600", "1440×900"]
                                            ScreenButton {
                                                visible: (desktopPanel.config.sizes || []).indexOf(modelData) >= 0
                                                text: ["原生大字","更多空间","可调缩放"][index]
                                                selected: desktopPanel.config.size === modelData
                                                onClicked: host.changeDesktop("size", modelData)
                                            }
                                        }
                                    }
                                    ScreenNote {
                                        text: desktopPanel.config.note || ((desktopPanel.config.scales || []).length === 1
                                            ? "Windows 在此分辨率只提供一个缩放比例。"
                                            : "更改分辨率后优先使用最大缩放，调整结果自动保存。")
                                    }
                                }
                                GroupCard {
                                    visible: screenPage.section === 0
                                    title: "画面来源"
                                    RowLayout {
                                        Layout.fillWidth: true
                                        FieldName { text: "镜像显示器" }
                                        HostCombo {
                                            objectName: "monitorBox"
                                            Layout.minimumWidth: 0
                                            hostModel: host.monitorModel
                                            hostIndex: host.monitorIndex
                                            emptyText: "未找到显示器"
                                            onActivated: (i) => host.setMonitorIndex(i)
                                        }
                                        Button {
                                            objectName: "refreshMonitors"
                                            text: "刷新"
                                            onClicked: host.refreshScreenSources()
                                        }
                                    }
                                    ScreenNote {
                                        text: host.extendedDesktop ? "此选择仅用于屏幕镜像，扩展桌面使用独立显示器。"
                                            : "开启「扩展桌面」后，可在这里调整分辨率和缩放。"
                                    }
                                }
                                GroupCard {
                                    title: "串流画质"
                                    visible: screenPage.section === 0
                                    RowLayout {
                                        Layout.fillWidth: true
                                        FieldName { text: "编码偏好" }
                                        ComboBox {
                                            objectName: "videoModeBox"
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            model: ["自动（硬件优先）", "优先 H.265 · 硬件", "优先 VP8 · CPU", "优先 H.264 · 硬件", "JPEG · 兼容"]
                                            currentIndex: host.videoMode
                                            onActivated: (i) => host.setVideoMode(i)
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Repeater {
                                            model: host.qualityModel
                                            ScreenButton {
                                                objectName: "quality" + index
                                                text: model.display
                                                selected: host.qualityIndex === index
                                                onClicked: host.setQualityIndex(index)
                                            }
                                        }
                                    }
                                    ScreenNote { objectName: "videoDelivery"; text: host.videoFormat }
                                }

                                GroupCard {
                                    title: "监视卡片"
                                    visible: screenPage.section === 1
                                    status: screenPage.monitoring ? "音箱显示中" : "布局预览"
                                    statusColor: screenPage.monitoring ? (win.dark ? "#63DFA4" : win.ok) : win.muted
                                    GridLayout {
                                        Layout.fillWidth: true
                                        columns: screenPage.availableWidth >= 480 ? 2 : 1
                                        columnSpacing: 16
                                        rowSpacing: 9
                                        HudView {
                                            id: previewBox
                                            objectName: "previewBox"
                                            Layout.fillWidth: true
                                            Layout.maximumWidth: 470
                                            Layout.preferredWidth: 300
                                            Layout.minimumWidth: 0
                                            Layout.preferredHeight: width * 0.6
                                            Layout.alignment: Qt.AlignHCenter
                                            samples: host.hudSamples
                                            light: host.lightTheme
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 165
                                            Layout.preferredWidth: 182
                                            spacing: 8
                                            Button {
                                                objectName: "editHudButton"
                                                Layout.fillWidth: true
                                                text: "编辑卡片"
                                                highlighted: true
                                                onClicked: host.openHudPreview()
                                            }
                                            Button {
                                                objectName: "syncHudButton"
                                                Layout.fillWidth: true
                                                text: "应用到音箱"
                                                enabled: host.connected
                                                onClicked: host.applyHud()
                                            }
                                            ScreenNote { text: host.hudSyncNote }
                                        }
                                    }
                                }
                                GroupCard {
                                    id: backPanel
                                    title: "监视页背景"
                                    visible: screenPage.section === 1
                                    RowLayout {
                                        Layout.fillWidth: true
                                        ScreenButton {
                                            objectName: "hudBgDefault"
                                            text: "默认"
                                            enabled: screenPage.canSetBg
                                            selected: screenPage.bg.ready && screenPage.bg.sel === -1
                                            onClicked: host.selectHudBackground(-1)
                                        }
                                        Repeater {
                                            model: 3
                                            ScreenButton {
                                                objectName: "hudBg" + index
                                                enabled: screenPage.canSetBg && !!screenPage.bg.used[index]
                                                selected: screenPage.bg.sel === index
                                                text: screenPage.bg.used[index] ? "背景 " + (index+1) : "空位 " + (index+1)
                                                onClicked: host.selectHudBackground(index)
                                            }
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Button {
                                            objectName: "uploadHudButton"
                                            text: "上传背景"
                                            enabled: screenPage.canSetBg
                                            onClicked: host.uploadHudBg()
                                        }
                                        ScreenNote {
                                            text: screenPage.bg.note || "仅改变音箱监视页，时钟壁纸保持不变。"
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: "信息层不透明度"; color: win.ink }
                                        Slider {
                                            id: hudOpacity
                                            objectName: "hudOpacity"
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 80
                                            enabled: screenPage.canSetBg
                                            from: 20; to: 100; stepSize: 1
                                            snapMode: Slider.SnapAlways
                                            value: screenPage.bg.alpha
                                            onPressedChanged: if (!pressed && enabled) host.setHudOpacity(Math.round(value))
                                            onMoved: if (!pressed && enabled) host.setHudOpacity(Math.round(value))
                                        }
                                        Label { text: Math.round(hudOpacity.value) + "%"; color: win.ink; Layout.preferredWidth: 40 }
                                    }
                                }
                                GroupCard {
                                    title: "硬盘监测"
                                    visible: screenPage.section === 1
                                    RowLayout {
                                        Layout.fillWidth: true
                                        FieldName { text: "主监测盘" }
                                        HostCombo {
                                            objectName: "diskBox"
                                            Layout.minimumWidth: 0
                                            hostModel: host.diskModel
                                            hostIndex: host.diskIndex
                                            emptyText: "未发现硬盘"
                                            onActivated: (i) => host.setDiskIndex(i)
                                        }
                                        Button { text: "刷新"; onClicked: host.refreshScreenSources() }
                                    }
                                    ScreenNote { text: "单盘时底部读写速度跟随主盘，多盘时跟随卡片中 I/O 最忙的盘。" }
                                    Switch {
                                        objectName: "diskMultiSwitch"
                                        text: "多盘显示"
                                        visible: host.diskCardAvailable
                                        checked: host.diskMulti
                                        onClicked: host.setDiskMulti(checked)
                                    }
                                    ScreenNote {
                                        visible: !host.diskCardAvailable
                                        text: "将任一卡片的主指标改为磁盘类指标，即可启用多盘。"
                                    }
                                    GridLayout {
                                        Layout.fillWidth: true
                                        visible: host.diskMulti
                                        columns: 3
                                        columnSpacing: 8
                                        Repeater {
                                            model: 3
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                Layout.preferredWidth: 1
                                                Layout.minimumWidth: 0
                                                Label { text: "位置 " + (index + 2); color: win.muted; font.pixelSize: 12 }
                                                HostCombo {
                                                    objectName: "diskSlot" + index
                                                    Layout.minimumWidth: 0
                                                    hostModel: host.diskSlotModel
                                                    hostIndex: host.diskSlotIndexes[index]
                                                    onActivated: (i) => host.setDiskSlotIndex(index, i)
                                                }
                                            }
                                        }
                                    }
                                }
                                GroupCard {
                                    title: "方向与外观"
                                    visible: screenPage.section === 2
                                    Switch {
                                        objectName: "lightThemeSwitch"
                                        text: "浅色模式"
                                        checked: host.lightTheme
                                        onClicked: host.setLightTheme(checked)
                                    }
                                    RowLayout {
                                        objectName: "sysRotationRow"
                                        Layout.fillWidth: true
                                        FieldName { text: "屏幕方向" }
                                        Repeater {
                                            model: host.rotationModel
                                            ScreenButton {
                                                objectName: "rotation" + index
                                                text: model.display
                                                selected: host.rotationIndex === index
                                                onClicked: host.setRotationIndex(index)
                                            }
                                        }
                                    }
                                    ScreenNote {
                                        text: host.transportIndex === 2 ? "WiFi 直连下可旋转 LX04 界面。整机旋转需系统权限或 ADB。"
                                              : "屏幕方向会同步到音箱系统。"
                                    }
                                    Switch {
                                        objectName: "upsideDownSwitch"
                                        text: "单独翻转 LX04 画面"
                                        checked: host.upsideDown
                                        onClicked: host.setUpsideDown(checked)
                                    }
                                    ScreenNote {
                                        text: host.upsideDown && host.rotationIndex === 1 ? "两项都已倒转，画面会恢复正向。"
                                               : "吊装时可用，额外旋转 180°，不影响其他应用。"
                                    }
                                }
                                GroupCard {
                                    title: "后台与通知"
                                    visible: screenPage.section === 2
                                    Switch {
                                        objectName: "uiHiddenSwitch"
                                        text: "音箱端后台运行"
                                        checked: host.uiHidden
                                        onClicked: host.setUiHidden(checked)
                                    }
                                    ScreenNote { text: "将屏幕交还给小爱，音频连接保留。选择上方任一画面可再次打开 LX04。" }
                                    Switch {
                                        objectName: "toastMirrorSwitch"
                                        text: "同步系统弹窗（实验性）"
                                        checked: host.toastMirror
                                        onClicked: host.setToastMirror(checked)
                                    }
                                }
                            }
                        }

                        PageScroll {
                            ColumnLayout {
                                width: parent.width
                                spacing: 12

                                GroupCard {
                                    id: loginPanel
                                    objectName: "loginPanel"
                                    title: "登录时启动"
                                    property var saved: host.loginState
                                    property string choice: "off"
                                    readonly property bool busy: !!saved.busy
                                    readonly property bool ready: saved.mode !== "unknown"
                                    readonly property bool dirty: choice !== saved.mode || !!saved.repair
                                        || (choice === "task" && secondsBox.value !== saved.delay)
                                    status: busy ? "正在处理…" : saved.error ? "设置失败"
                                        : saved.repair ? "需要修复" : dirty && ready ? "尚未应用"
                                        : saved.mode === "task" ? "计划启动已启用"
                                        : saved.mode === "regular" ? "常规启动已启用" : ""
                                    statusColor: saved.error ? (win.dark ? "#FF9FA8" : win.err)
                                        : saved.repair || dirty ? (win.dark ? "#FFCC73" : win.warn)
                                        : (win.dark ? "#69D6A0" : win.ok)
                                    onVisibleChanged: if (visible) host.refreshLogin()
                                    onSavedChanged: {
                                        if (!saved.busy && saved.mode !== "unknown") {
                                            choice = saved.mode
                                            secondsBox.value = saved.delay
                                        }
                                    }
                                    Flow {
                                        Layout.fillWidth: true
                                        spacing: 6
                                        enabled: loginPanel.ready && !loginPanel.busy
                                        Repeater {
                                            model: [{key: "off", label: "关闭"},
                                                    {key: "regular", label: "常规启动"},
                                                    {key: "task", label: "计划启动"}]
                                            RadioButton {
                                                objectName: "login_" + modelData.key
                                                text: modelData.label
                                                checked: loginPanel.choice === modelData.key
                                                onClicked: loginPanel.choice = modelData.key
                                            }
                                        }
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        color: win.muted
                                        wrapMode: Text.Wrap
                                        text: loginPanel.choice === "task"
                                            ? "由 Windows 任务计划程序在当前用户登录后启动，自动连接音箱并驻留托盘。"
                                            : loginPanel.choice === "regular" ? "使用 Windows 常规启动项，登录后自动运行。"
                                            : "登录后不自动运行，可手动打开软件。"
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        visible: loginPanel.choice === "task"
                                        enabled: !loginPanel.busy
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: "延迟启动"; color: win.ink }
                                            SpinBox {
                                                id: secondsBox
                                                objectName: "loginSeconds"
                                                editable: true
                                                from: 0
                                                to: 3600
                                                Layout.preferredWidth: 150
                                                textFromValue: (value, locale) => String(value)
                                                valueFromText: (text, locale) => Number(text)
                                            }
                                            Label { text: "秒"; color: win.ink }
                                        }
                                        Flow {
                                            Layout.fillWidth: true
                                            spacing: 6
                                            Repeater {
                                                model: [0, 15, 30, 60]
                                                Button {
                                                    objectName: "delay_" + modelData
                                                    implicitWidth: Math.max(64, contentItem.implicitWidth + 22)
                                                    text: modelData === 0 ? "立即" : modelData + " 秒"
                                                    highlighted: secondsBox.value === modelData
                                                    onClicked: secondsBox.value = modelData
                                                }
                                            }
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            wrapMode: Text.Wrap
                                            color: win.muted
                                            text: "可设 0 到 3600 秒。设为 0 时登录后立即启动。"
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Button {
                                            objectName: "applyLogin"
                                            text: "应用设置"
                                            highlighted: true
                                            enabled: loginPanel.ready && !loginPanel.busy
                                            onClicked: {
                                                forceActiveFocus()
                                                host.applyLogin(loginPanel.choice, secondsBox.value)
                                            }
                                        }
                                        Button {
                                            objectName: "refreshLogin"
                                            text: "刷新"
                                            enabled: !loginPanel.busy
                                            onClicked: host.refreshLogin()
                                        }
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        visible: text.length > 0
                                        wrapMode: Text.Wrap
                                        color: loginPanel.saved.error ? (win.dark ? "#FF9FA8" : win.err) : win.muted
                                        text: loginPanel.saved.error || (loginPanel.dirty && loginPanel.ready && !loginPanel.saved.repair
                                            ? "点击「应用设置」保存更改。" : loginPanel.saved.message || "")
                                    }
                                }
                                GroupCard {
                                    title: "米家插座"
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            text: host.plugState.detail
                                            textFormat: Text.PlainText
                                            color: host.plugState.enabled ? win.ink : win.muted
                                            wrapMode: Text.Wrap
                                        }
                                        Button {
                                            objectName: "setupPlug"
                                            text: host.plugState.enabled ? "管理插座" : "连接插座"
                                            onClicked: host.setupPlug()
                                        }
                                    }
                                }
                                GroupCard {
                                    title: "系统"
                                    Switch {
                                        text: "关闭后最小化到托盘"
                                        checked: host.minimizeToTray
                                        onClicked: host.setMinimizeToTray(checked)
                                    }
                                }
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            visible: StackLayout.isCurrentItem
                            enabled: StackLayout.isCurrentItem
                            spacing: 10
                            onVisibleChanged: if (visible) win.applyLog()

                            RowLayout {
                                ComboBox {
                                    id: logFilter
                                    objectName: "logFilter"
                                    model: ["全部", "INFO", "WARN", "ERROR"]
                                    Layout.preferredWidth: 120
                                    popup.closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
                                    onActivated: (i) => { win.logFilterIndex = i; win.applyLog() }
                                }
                                Item { Layout.fillWidth: true }
                                Button {
                                    text: "复制"
                                    onClicked: host.copyText(win.logLines.join("\n"))
                                }
                                Button {
                                    text: "清空"
                                    onClicked: { win.logLines = []; win.applyLog() }
                                }
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                radius: 6
                                border.color: win.stroke
                                color: win.surface
                                TextArea {
                                    id: logArea
                                    objectName: "logArea"
                                    anchors.fill: parent
                                    anchors.margins: 4
                                    readOnly: true
                                    wrapMode: TextEdit.Wrap
                                    font.family: "Microsoft YaHei"
                                    color: win.ink
                                    background: null
                                }
                            }
                        }

                        PageScroll {
                            objectName: "aboutPage"
                            ColumnLayout {
                                width: parent.width
                                spacing: 12

                                Image {
                                    source: appIconUrl
                                    Layout.preferredWidth: 96
                                    Layout.preferredHeight: 96
                                    fillMode: Image.PreserveAspectFit
                                    smooth: true
                                }
                                Label {
                                    text: "LX04 PC Bridge"
                                    font.pixelSize: 20
                                    font.bold: true
                                    color: win.ink
                                }
                                Label {
                                    text: "版本 v" + host.appVersion
                                    color: win.muted
                                }
                                Label {
                                    text: "用 USB 把小爱触屏音箱 LX04 接到电脑：麦克风、扬声器和屏幕都可以走这条线。\n没有数据线时，把连接方式切成「WiFi 局域网」：音箱上打开 WiFi 配对模式，电脑扫描到后输入屏幕上的 6 位配对码即可。"
                                    wrapMode: Text.Wrap
                                    color: win.ink
                                    Layout.fillWidth: true
                                }
                                Text {
                                    objectName: "aboutLicense"
                                    Layout.fillWidth: true
                                    wrapMode: Text.Wrap
                                    color: win.muted
                                    font.pixelSize: 12
                                    font.family: "Microsoft YaHei"
                                    linkColor: win.accent
                                    textFormat: Text.RichText
                                    text: "Copyright © 2026 LX04 PC Bridge<br/>" +
                                          "作者 <a href=\"https://github.com/ndpyzwy-0w0\">ndpyzwy-0w0</a><br/>" +
                                          "本 fork 分支来自 <a href=\"https://github.com/aoipobaizhi\">aoipobaizhi</a><br/>" +
                                          "原创源码 <a href=\"https://www.apache.org/licenses/LICENSE-2.0\">Apache License 2.0</a>。<br/><br/>" +
                                          "本软件使用：Python、" +
                                          "<a href=\"https://www.qt.io/\">Qt / PySide6</a>（The Qt Company，FluentWinUI3）、" +
                                          "<a href=\"https://lucide.dev/license\">Lucide</a>（ISC，部分图标源自 MIT 许可的 Feather）、" +
                                          "Android platform-tools adb（Apache 2.0）、psutil、sounddevice、pycaw、tkinter。<br/><br/>" +
                                          "<a href=\"https://www.vb-cable.com/\">VB-CABLE</a> 与 " +
                                          "<a href=\"https://vb-audio.com/Cable/\">Hi-Fi Cable</a> 是 VB-Audio（Vincent Burel）的捐赠软件；" +
                                          "<a href=\"https://www.msi.com/Landing/afterburner\">MSI Afterburner</a> 是 MSI 的专有软件。" +
                                          "本程序不附带安装包，只打开官网下载页；已安装 Afterburner 时则启动本机程序。<br/><br/>" +
                                          "本 fork 的改动：WiFi 配对 / 无线 ADB / 磁盘多盘卡片等。"
                                    onLinkActivated: (link) => Qt.openUrlExternally(link)
                                }
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 16
                Label {
                    text: (host.micEnabled || host.spkEnabled ? "●" : "○") + "  音频：" + (host.micEnabled || host.spkEnabled ? "正常" : "—")
                    color: win.muted
                    font.pixelSize: 12
                }
                Label {
                    text: "●  屏幕：" + host.screenMode
                    color: win.muted
                    font.pixelSize: 12
                }
                Label {
                    text: (host.toastMirror ? "●" : "○") + "  弹窗同步：" + (host.toastMirror ? "已开启" : "关")
                    color: win.muted
                    font.pixelSize: 12
                }
                Item { Layout.fillWidth: true }
                Label {
                    text: win.logLines.length ? ("最近日志 " + String(win.logLines[win.logLines.length - 1]).slice(0, 5)) : ""
                    color: win.muted
                    font.pixelSize: 12
                }
            }
        }
    }

    Connections {
        target: host
        function onLogLine(line) {
            win.logLines = win.logLines.concat([line])
            win.applyLog()
        }
    }
}
