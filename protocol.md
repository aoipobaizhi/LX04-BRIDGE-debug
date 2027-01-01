# LX04 PC Bridge 协议（USB 数据线 / WiFi 局域网）

二进制小端帧，走 TCP。默认端口 **17890**。

### v179 监控与时钟

`pc_stats` 仅携带时钟字段时只同步时间，不延长旧读数的 12 秒有效期，也不追加曲线采样。收到 `enabled: false` 时立即清空监控数据。断开连接或更换已授权的客户端时清除旧会话的读数。

`diskN`、`diskIo`、`diskRead` 和 `diskWrite` 对应卡片选定的主盘。`disks` 行内的 `-1` 表示该项不可用，`0` 为有效读数。

底栏使用独立的 `ioDisk`（如 `D:`）、`ioRead` 和 `ioWrite`（B/s）。单盘时只跟随该盘。多盘时仅从卡片显示的盘符中选择 I/O 活跃率最高者。同值时先比较读写总速率，再优先沿用上次的盘符，最后优先主盘。若所有活跃率缺失则按读写总速率选择。缺失速率显示横线，无法选定盘符时发送空盘符。旧版电脑端未发送 `ioDisk` 时，音箱沿用原有读写字段。

## 两种传输方式

| 方式 | 怎么连 | 说明 |
|------|--------|------|
| USB 数据线 | `adb forward tcp:17890 tcp:17890`（17891/17892 同理），再连 `127.0.0.1` | 默认方式，功能最全（可直采硬件麦、小爱让位、写系统旋转） |
| WiFi 局域网 | 直接连音箱的局域网 IP 同一组端口，先做一次配对 | 不用数据线；需要先配对，见下节 |

电脑用 USB 连音箱后，上位机执行：

```text
adb forward tcp:17890 tcp:17890
adb forward tcp:17891 tcp:17891
adb forward tcp:17892 tcp:17892
```

然后连接 `127.0.0.1:17890`（音频、音量、状态、控制）、`127.0.0.1:17891`（屏幕镜像）和 `127.0.0.1:17892`（系统弹窗）。三条隧道都走 USB 上的 ADB，不依赖 Wi-Fi。镜像和弹窗都不占用音频通道。

## WiFi（局域网）配对

服务端在 **UDP 17893** 上应答发现与配对请求（音箱端 `WifiPairServer`），报文一律是
UTF-8 JSON 且带 `"magic": "LXB1"`：

| 方向 | 报文 | 说明 |
|------|------|------|
| 电脑→音箱（广播/单播） | `{"cmd":"discover","magic":"LXB1","nonce":"…"}` | 探测同网段的 LX04 |
| 音箱→电脑 | `{"cmd":"offer","device":"LX04","model":…,"ip":…,"port":17890,"videoPort":17891,"toastPort":17892,"pairing":true,"paired":false,"nonce":"…"}` | 设备信息，**不含配对码** |
| 电脑→音箱 | `{"cmd":"pair","code":"123456","name":"PC-NAME","nonce":"…"}` | 提交音箱屏幕上显示的 6 位配对码 |
| 音箱→电脑 | `{"cmd":"pair_ok","token":"<32 位十六进制>","ip":…}` | 配对成功，保存 token 以后免配对码 |
| 音箱→电脑 | `{"cmd":"pair_deny","reason":"bad_code\|cooldown\|off","left":3}` | 失败；连错 5 次冷却 30 秒 |

配对码只在音箱屏幕上显示、由人工输入电脑，不随广播外发。配对成功后，电脑把 token
保存在本地（`host/audio_routes.json` 的 `wifi_token`）。

局域网客户端连上 17890 后必须**先发一帧鉴权 CONTROL**，否则 6 秒内被断开：

```json
{"cmd": "wifi_auth", "token": "…", "name": "PC-NAME"}
{"cmd": "wifi_auth", "code": "123456", "name": "PC-NAME"}
```

音箱回一帧 EVENT `{"cmd":"wifi_auth","ok":true,"token":"…"}`（用配对码鉴权时会带回新
token）。回环地址（USB / adb forward）的客户端视为本机，永远放行、无需鉴权。17891 /
17892 只接受已授权或已配对主机的连接。

USB 模式下不需要配对；`WifiPairServer` 在音箱菜单里「WiFi 配对 → 配对模式」打开后才
接受局域网的新配对，已完成过一次配对的音箱（有 token）仍允许老主机直接连入。

## 帧头 16 字节

| 偏移 | 类型 | 说明 |
|------|------|------|
| 0 | 4s | 魔数 `LXB1` |
| 4 | u8 | 消息类型 |
| 5 | u8 | 标志（bit0=静音） |
| 6 | u16 | 序号 |
| 8 | u32 | 设备 `elapsedRealtime` 毫秒 |
| 12 | u32 | payload 长度 |

## 类型

| 值 | 名称 | 方向 | payload |
|----|------|------|---------|
| 0x01 | HELLO | 音箱→电脑 | UTF-8 JSON |
| 0x02 | HELLO_ACK | 电脑→音箱 | UTF-8 JSON |
| 0x03 | AUDIO | 音箱→电脑 | PCM S16LE |
| 0x04 | STATUS | 音箱→电脑 | UTF-8 JSON |
| 0x05 | CONTROL | 电脑→音箱 | UTF-8 JSON |
| 0x06 | PING | 双向 | 空 |
| 0x07 | PONG | 双向 | 空 |
| 0x08 | PLAY | 电脑→音箱 | PCM S16LE 48 kHz 立体声 |
| 0x09 | VIDEO | 电脑→音箱 **17891** | 800×480。flags=0 为 JPEG，1 为 H.264，2 为 H.265，3 为 VP8 |
| 0x0A | VIDEO_ACK | 音箱→电脑 **17891** | 空（收到一帧 VIDEO 立刻回，seq 与该帧相同） |
| 0x0B | FILE | 电脑→音箱 | JPEG（800×480，监视页背景）。`flags` 为背景槽 0–2 |
| 0x0C | EVENT | 音箱→电脑 | UTF-8 JSON（触控等即时事件）。系统弹窗的 `toast_action` / `toast_dismiss` / `toast_ack` 优先走 **17892** |

## HELLO JSON

```json
{
  "device": "LX04",
  "model": "Xiaomi LX04",
  "android": "8.1.0",
  "sampleRate": 48000,
  "channels": 1,
  "bits": 16,
  "encoding": "pcm_s16le",
  "port": 17890
}
```

## STATUS JSON

```json
{
  "usbConnected": true,
  "usbAdb": true,
  "recording": true,
  "muted": false,
  "micMuted": false,
  "spkMuted": false,
  "level": 0.42,
  "frames": 1200,
  "dropped": 0,
  "sampleRate": 48000,
  "channels": 1,
  "playLevel": 0.18,
  "volume": 0.55,
  "lightTheme": false,
  "sysRotation": 0,
  "uiHidden": false,
  "screenMirror": false,
  "toastOverlay": false,
  "clientIsLan": false,
  "wifiOn": false,
  "wifiPairing": false,
  "wifiPaired": false,
  "wifiIp": "192.168.1.23",
  "wifiPort": 17893,
  "wifiPairCode": "",
  "hudBg": {"sel": 0, "used": [true, false, false], "alpha": 85},
  "hudStyle": {
    "rev": 1710000000000,
    "reset": false,
    "cards": [{"key": "cpu", "title": "CPU", "metric": "cpu", "subMetric": "cpuT", "titleColor": "#8FA0BE", "valueColor": "#3DDC97", "valueShift": true, "valueColorTo": "#FF5C7A", "valueSize": 32, "subSize": 12}]
  }
}
```

## CONTROL JSON

`audio_controls` 仅决定音箱状态页显示哪些静音按钮，不会启动采集、播放、调音量或改变静音状态。电脑在建立连接、恢复连接和切换通路时发送完整的 `mask`，0 隐藏两项，1 仅麦克风，2 仅扬声器，3 显示两项。`rev` 在单次连接中递增，音箱忽略迟到的旧值。每次换连接先隐藏按钮，若 8 秒内一直未收到该消息，按旧版电脑端的行为显示两项。

```json
{"cmd": "audio_controls", "mask": 0, "rev": 1}
{"cmd": "mute"}
{"cmd": "unmute"}
{"cmd": "toggle_spk_mute"}
{"cmd": "upside_down", "on": true}
{"cmd": "sys_rotation", "rot": 2}
{"cmd": "hide_ui", "on": true}
{"cmd": "light_theme", "on": true}
{"cmd": "hud_style", "rev": 1710000000000, "cards": [{"key": "cpu", "metric": "cpuT", "subMetric": "cores", "subMetrics": ["cores", "cpu"], "titleColor": "#8FA0BE", "valueColor": "#3DDC97", "valueShift": true, "valueColorTo": "#FF5C7A", "valueSize": 32, "subSize": 12}]}
{"cmd": "hud_style", "reset": true, "rev": 1710000000001}
{"cmd": "ping"}
{"cmd": "volume", "level": 0.55}
{"cmd": "wifi_auth", "token": "…", "name": "PC-NAME"}
{"cmd": "wifi_pair", "on": true}
{"cmd": "wifi_forget"}
{"cmd": "link", "via": "wifiadb"}
{"cmd": "pc_stats", "cpuN": "Xeon E5-2680 v4", "diskRead": 1048576, "cpu": 34, "cpuT": 59, "gpu": 12, "gpuT": 49, "gpuN": "RTX 4070 SUPER", "vram": 28, "gpuW": 32, "ram": 35, "ramU": 22.2, "ramT": 63.8, "disk": 42, "diskN": "D:", "diskU": 400, "diskT": 931, "netD": 1500, "netU": 120, "up": 3600, "cores": 24, "now": 1710000000000, "tz": 480}
{"cmd": "mirror_info", "title": "1  1920×1080  主屏"}
{"cmd": "toast_overlay", "on": true, "app": "Cursor", "title": "申请权限", "body": "想要使用麦克风", "buttons": [{"id": "0", "label": "拒绝"}, {"id": "1", "label": "允许"}]}
{"cmd": "hud_bg", "op": "select", "slot": 0}
{"cmd": "hud_bg", "op": "delete", "slot": 1}
{"cmd": "hud_opacity", "alpha": 85}
```

`pc_stats` 由电脑每秒推一次，音箱屏幕画 CPU / GPU / 内存 / 磁盘。`now` 是电脑 Unix 毫秒时间，`tz` 是电脑本地相对 UTC 的分钟偏移（含夏令时）；音箱 HUD 时钟用这两项跟电脑走，未连接时才用音箱自己的时间。占用用打包进 EXE 的采集器 + 系统 API / 显卡驱动，不要求接收方再装 Python 或监控软件。`diskN` / `diskU` / `diskT` 是上位机所选盘符和已用/总量 GB。温度字段在读不到时省略（不要发假的 ACPI 27°C）。GPU 温度优先用本机 NVIDIA NVML；CPU 封装温度仅在本机已开 MSI Afterburner 时补充。上位机可打开 MSI 官网下载页或启动本机已安装的 Afterburner，但不随包分发。

v145 的 `pc_stats` 新增可选字段 `source`（使用 Argus 时为 Argus）、`vramU` 和 `vramT`（专用显存已用和总量，MiB）、 `cpuN`（CPU 型号）和 `diskRead`（全机物理磁盘总读取字节数每秒）。读取不到时省略。

v148 将扩展屏的存在和当前画面分开。STATUS 的 `desktopActive` 为 true 表示保留本次会话的扩展屏，`virtualDesktop` 为 true 表示正在观看。切回状态监视或普通镜像时只停用扩展视频流。音箱主动关闭或收到 `{"cmd":"screen_mode","mode":"close_extended"}` 后清空两个标记，回到状态监视。电脑与音箱断开时也会释放。旧客户端缺少 desktopActive 时沿用离开即释放的行为。

v147 为扩展桌面增加 `CONTROL` 消息 `desktop_options`。电脑回传 `sizes`、`size`、`scales`、`scale`（例如 `800×480` 和 `100%`），可选 `busy`、`note`。音箱在 STATUS 通过 `desktopRequest` 请求更改，例如 `{"id":123,"field":"size","value":"1440×900"}`。id 为本次会话递增序号，电脑只处理当前音箱独立扩展屏的有效档位。时钟页的开机按钮仅通过机内小爱处理，不经电脑或 TCP 指令触发。

v146 的 `pc_stats.diskWrite` 为全机物理磁盘总写入字节数每秒，缺失时显示横线。`CONTROL` 可发送 `{"cmd":"screen_mode","mode":"extended"}`，另支持 `mirror`、`status`。音箱通过 STATUS 回传 `screenMirror` 和 `virtualDesktop`。两者均为 true 时电脑为该会话申请独立扩展屏，沿用视频通道。扩展屏创建失败时通过 `mirror_info` 提示。退出扩展模式或断开连接即释放虚拟屏。

`mute` / `unmute` / `toggle_mute` 只切麦克风。扬声器用 `mute_spk` / `unmute_spk` / `toggle_spk_mute`。STATUS 里 `micMuted` / `spkMuted` 分开报；`muted` 仍表示麦克风静音（兼容旧上位机）。`upside_down` 由上位机切换吊装倒转（只转桥接 HUD）。`sys_rotation` 锁定整机 Android 界面正向或倒转：`rot` 为 `0`（0°）或 `2`（180°）。音箱没有陀螺仪，不会自动转；上位机写入 `Settings.System.USER_ROTATION` 并关掉加速度计旋转，APK 再 `setRequestedOrientation` 跟上。STATUS `sysRotation` 回传当前值。`hide_ui` 为 true 时关掉桥接 Activity，服务继续跑，屏幕还给小爱原界面；false 再拉起监视屏。STATUS `uiHidden` 与上位机「后台运行」同步；音箱系统设置里也可切「显示 / 后台」。点桌面图标或通知会重新打开监视屏。`light_theme` 切换浅色/深色底；音箱从右侧滑出菜单进入「系统设置」也可改，两边通过 STATUS `lightTheme` 与 CONTROL `light_theme` 实时同步。`hud_style` 同步各板块标题、大字颜色、大字号（`valueSize`，默认 28）和小字号（`subSize`，默认 11），以及大字（`metric`）和小字。小字默认一条（`subMetric`）；也可发 `subMetrics` 数组，每个板块最多 4 条，从上往下排。可选数据：cpu / cpuT / gpu / gpuT / gpuW / gpuFan / vram / ram / ramGB / disk / diskGB / diskIo / netD / netU / cores / gpuN；小字还可 `none` 不显示。每个板块可开 `valueShift`：大字按占用从 `valueColor`（默认 `#3DDC97`）线性过渡到 `valueColorTo`（默认 `#FF5C7A`）；关闭则大字固定为 `valueColor`。每个板块下半空位可画折线：`chart` 默认开启，`chart: false` 关闭；`chartMetric` 选折线数据，省略则跟随大字。字号超出板块宽高时会自动缩小并裁切，不会画出格子。`rev` 为双方的样式版本，较大的覆盖较小的。音箱长按某一栏目可编辑，改动经 STATUS `hudStyle` 回传电脑；电脑预览的改动经 CONTROL 下发。两边实时同一套样式。音箱显示真实读数，预览只用示意数字。`reset: true` 恢复默认。未连接上位机时，音箱等待页有「重置样式」。

`pc_stats` 可带 `disks` 字段（数组，最多 4 组 `[盘符, IO百分比, 占用百分比]`），供监视页把某张卡片的大字指标设为 `disks`（"多盘"）时使用：每个盘一个格子、自带底栏进度条，默认显示磁盘 IO，短按卡片在 IO 与占用率之间切换；这种卡片不画折线。`link` 由上位机在会话建立/重连时下发，`via` 为 `usb` / `wifiadb` / `wifi`；音箱端据此显示链路（避免无线 ADB 时显示成「USB 未连接」）。`FILE` 把一张 800×480 JPEG 写进音箱监视页背景库（最多 3 张）。`flags` 是槽位 0–2；库满时上位机让用户选替换哪一张。音箱系统设置里可选「默认」或已存背景，长按删除；「元素不透明度」`alpha` 为 20–100（STATUS `hudBg.alpha`，CONTROL `hud_opacity`），只作用于卡片/按钮，背景图保持清晰。`hud_bg` 的 `select`（`slot` -1 为默认纯色）和 `delete` 也可由电脑下发。

`PLAY` 是电脑正在播放的声音，送给音箱喇叭。与 `AUDIO`（音箱麦克风 → 电脑）方向相反。

`VIDEO` 使用独立的 **17891** 通道，音频、音量、STATUS 和 `mirror_info` 仍走 17890。音箱从右侧菜单选「屏幕镜像」或「扩展桌面」开始投屏，选「状态监视」停止抓屏，保留已创建的扩展屏。画质可选流畅 / 清晰 / 高清 / 最高。音箱每收到一帧回 `VIDEO_ACK`，仅表示收到数据。电脑端按 seq 跟踪确认。JPEG 最多两帧等待确认。v161 对 H.264、H.265 和 VP8 允许在短暂抖动时增加到三帧，最早一帧等待超过约 52 毫秒或平滑往返耗时达到 43 毫秒时不再追加第三帧。每帧 payload 上限 **256KB**。JPEG 在画面不变时约每 450 毫秒补一帧。

v155 在 HELLO 声明 `avcStream` 和 `cursorOverlay`，STATUS 报告 `avcReady` 时，电脑可发送 H.264。每帧为一个完整的 Annex B 访问单元，首帧含 SPS、PPS 和 IDR。编码端只保留最新待编码画面，使用一个参考帧，禁用 B 帧及前向分析。画面停止后短暂维持原速，随后约每 230 毫秒补一帧。音箱端通过 MediaCodec 解码，v155 使用 TextureView，从 v156 起直接输出至 SurfaceView。v157 每次取出当前可用的最新解码画面，按顺序提交到显示层，减少突发到达时的跳帧。首帧提交后报告 `avcPlaying`。解码异常时清除 `avcReady`，电脑回到 JPEG。两种格式均使用独立的光标图层。旧版未声明能力时保持 JPEG 协议。

v159 使用 HELLO 的 videoV2 和 STATUS 的 videoReady 协商新增格式。videoReady 是可接受格式的位掩码，按 1 << flags 计算，H.264、H.265、VP8 分别对应 2、4、8。JPEG 不依赖该字段。双方均支持时才使用 H.265（flags=2，Annex B，关键帧包含 VPS、SPS、PPS）或 VP8（flags=3，每包一帧，不含 IVF 头）。改变格式后从关键帧开始解码。没有 videoV2 时保持 v155 旧协商规则。

STATUS.videoCodec 报告当前播放的格式编号，0 表示没有活动的 MediaCodec 图层。videoWaitMs 是动态帧在音箱收包到解码器输出之间的平均毫秒数，静止或采样不足时为 -1。解码异常只清除对应的可用位。电脑自动模式优先 H.265，再尝试 H.264 和 JPEG。VP8 需手动选择，失败时按自动模式降级。重新投屏时重置失败记录。

若 HELLO 声明 _cursorOverlay_ 为 true，电脑使用不含系统指针的视频，在主通道 17890 发送 cursor 控制消息。x 和 y 是视频 800×480 坐标中的指针热点，包括黑边偏移。shape 为常用指针类型，空串表示隐藏。extended 区分镜像与扩展桌面，模式不同则丢弃。无此能力时电脑将鼠标画入视频。

v151 若 HELLO 同时声明 cursorSprite，cursor 消息可指定 icon（图像编号）。首次使用包含 art，其中 x、y 是以单帧像素表示的热点，ms 数组指定每帧毫秒数，png 是按帧垂直排列的透明 PNG 的 Base64 数据。最多 32 帧，每帧不超过 128×128，整张图不超过 65536 像素。后续位置更新只携带编号和备用样式。音箱在内存中缓存图像，按本地时钟播放，指针图像不可用时使用备用样式。

v152 通过 HELLO 的 cursorMotion 协商。cursor 控制消息携带单调毫秒时间 tick、停止标志 still 和短期随机标识 motion。局域网客户端可在现有 UDP 17893 上传递 32 字节的移动坐标（小端 LXC1、16 字节标识、uint64 时间、两个 int16 坐标）。音箱只接受来自已授权地址、匹配当前图标且更新的坐标。音箱 STATUS 的 cursorUdp 确认最近收到了坐标，电脑才减少 TCP 移动更新。图像、停止位置和隐藏始终走 TCP。

v155 光标沿用相同协议，在音箱端按显示时刻重采样。使用 15 毫秒的插值缓冲，只在已收到的相邻坐标间移动，排除乱序数据。

电脑端 v161 使用 Windows 高精度计时器记录采样时刻，在线路上仍以整数毫秒表示 tick。采样时间在读取光标图像前记录。接收端不需要与电脑校时。视频发送端从写入通道前开始计算回执耗时，排除初始化和编码时间。启动编码器期间有新画面时，使用最新画面生成首个关键帧。

上位机可选「同步系统弹窗」。打开后，电脑用系统 UI Automation 读取 Windows 原生通知的标题、正文和按钮（不是截图），经 **17892** 上的 `toast_overlay` 让音箱画出同样的卡片（17892 未通时退回 17890）。音箱点按钮时发 `toast_action`，电脑对系统通知执行 Invoke；点卡片外空白发 `toast_dismiss`。音箱收到 overlay 后立刻回 `toast_ack`，上位机调试窗口会写下同步、音箱点按、以及电脑是否点到了系统通知。全屏镜像进行中若出现通知，会暂停镜像改显示这张卡片。

## EVENT JSON

```json
{"cmd": "toast_action", "id": "1", "label": "允许"}
{"cmd": "toast_dismiss"}
{"cmd": "toast_ack", "on": true, "title": "申请权限"}
{"cmd": "pointer", "act": "down", "x": 0.42, "y": 0.31}
{"cmd": "pointer", "act": "up", "x": 0.42, "y": 0.31}
{"cmd": "pointer", "act": "cancel", "x": 0, "y": 0}
```

`x` / `y` 是音箱 800×480 画面的 0–1 归一化坐标，仅用于其它触控。系统弹窗用 `toast_action` / `toast_dismiss`，不再按截图像素点回去。

## 扩展桌面触控（v176）

HELLO 声明 `desktopTouch: true` 与 `videoSource: true`。音箱进入扩展屏后，STATUS 附带当前开关 `desktopTouch` 和这次进入的标识 `touchView`。电脑确认当前串流来自独立虚拟屏并已出帧后，通过主控制通道发送会话号。音箱只接受属于当前页面的会话，0 表示不可用。

```json
{"cmd":"touch_session","view":3,"session":452391}
```

主连接 EVENT 上报单个接触点，坐标为完整串流画布上的比例。每次按下使用递增的 `id`，在抬手或取消前保持一致。

```json
{"cmd":"desktop_touch","session":452391,"id":8,"act":"down","x":0.3,"y":0.5}
{"cmd":"desktop_touch","session":452391,"id":8,"act":"move","x":0.4,"y":0.5}
{"cmd":"desktop_touch","session":452391,"id":8,"act":"up","x":0.4,"y":0.5}
```

静止按住时每 200 ms 发送一次 `move`。第二指落下或系统取消触摸时发送 `cancel`，双指手势只控制音箱导航。电脑将坐标从画布映射回虚拟屏的物理像素，忽略黑边和过期事件。页面切换、暂停、连接中断或 1.2 秒未收到触点更新时取消接触。旧版通用 `pointer`、弹窗通道和主屏镜像均不接受桌面触控。
