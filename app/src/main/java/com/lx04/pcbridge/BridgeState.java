package com.lx04.pcbridge;

final class BridgeState {
    volatile boolean usbConnected;
    volatile boolean usbAdb;
    volatile boolean clientConnected;
    volatile boolean recording;
    volatile boolean micMuted;
    volatile boolean spkMuted;
    // A display mask only: bit 0 = mic, bit 1 = speaker. -1 is a legacy peer.
    volatile int audioControls;
    private long audioControlsRevision = -1;
    private long peerEpoch;
    volatile boolean upsideDown;
    volatile int sysRotation;
    volatile boolean uiHidden;
    volatile boolean lightTheme;
    volatile boolean screenMirror;
    volatile boolean avcReady, avcPlaying;
    volatile int videoReady, videoCodec, videoWaitMs = -1;
    volatile long lastCursorUdp;
    // Keep the PC display alive independently of the page currently visible here.
    volatile boolean desktopActive;
    volatile boolean desktopFailed;
    volatile boolean desktopTouchEnabled;
    volatile long desktopTouchSession, desktopTouchView;
    volatile long desktopClose, desktopRetry;
    volatile boolean virtualDesktop;
    // First upward swipe requests the extended screen. Later swipes resume the selected source.
    volatile boolean lastDesktop = true;
    volatile org.json.JSONObject desktopOptions;
    volatile org.json.JSONObject desktopRequest;
    volatile boolean toastOverlay;
    volatile boolean autoHideMute;
    volatile boolean playMeter;
    volatile boolean bootStart;
    volatile boolean clockDate = true;
    volatile boolean clockHour = true;
    volatile boolean clockMinute = true;
    volatile boolean clockSecond = true;
    volatile boolean flushStatus;
    volatile String mirrorTitle = "";
    volatile String toastTitle = "";
    volatile String toastApp = "";
    volatile String toastBody = "";
    volatile String[] toastButtonIds = new String[0];
    volatile String[] toastButtonLabels = new String[0];
    volatile boolean permissionDenied;
    /** WiFi（局域网）配对相关状态，USB 模式下这些字段保持 false/空。 */
    volatile boolean wifiPairing;
    volatile boolean wifiOn;
    volatile boolean wifiPaired;
    volatile boolean clientIsLan;
    volatile String wifiIp = "";
    volatile String wifiPairCode = "";
    volatile float level;
    volatile float playLevel;
    volatile float volume = 1f;
    volatile float gain = 1f;
    volatile long frames;
    volatile long dropped;
    volatile int sampleRate = 48000;
    volatile int channels = 1;
    volatile String audioSource = "";
    volatile String androidRelease = "";
    volatile String pcName = "";
    volatile String apkVersion = "";
    volatile String headline = "等待 USB";
    volatile String detail = "请用数据线连接电脑并打开 USB 调试";

    volatile boolean pcStatsValid;
    volatile long pcStatsAt;
    volatile String pcCpuName = "";
    volatile boolean argus;
    volatile float pcDiskRead = Float.NaN;
    volatile float pcDiskWrite = Float.NaN;
    // Keep the two rates and their drive label together across a UI redraw.
    static final class FooterDisk {
        final String name;
        final float read, write;

        FooterDisk(String name, float read, float write) {
            boolean valid = name != null && name.length() == 2 && name.charAt(1) == ':'
                    && name.charAt(0) >= 'A' && name.charAt(0) <= 'Z';
            this.name = valid ? name : "";
            this.read = valid ? read : Float.NaN;
            this.write = valid ? write : Float.NaN;
        }
    }
    volatile FooterDisk footerDisk;
    volatile float pcVramUsed = Float.NaN;
    volatile float pcVramTotal = Float.NaN;
    volatile float pcCpu = Float.NaN;
    volatile float pcCpuTemp = Float.NaN;
    volatile float pcGpu = Float.NaN;
    volatile float pcGpuTemp = Float.NaN;
    volatile float pcVram = Float.NaN;
    volatile float pcGpuWatts = Float.NaN;
    volatile PlugReading plug;

    /** The plug is polled separately. A new CPU sample cannot refresh an old wattage. */
    static final class PlugReading {
        private final long validUntil;
        private final String watts;
        private final float power;
        final float energy;
        final String today, energyLabel;

        PlugReading(float power, float energy, float age, long now) {
            boolean fresh = age >= 0 && age <= 30 && power >= 0 && power <= 10_000;
            this.power = fresh ? power : Float.NaN;
            this.energy = energy >= 0 && Float.isFinite(energy) ? energy : Float.NaN;
            validUntil = fresh ? now + Math.round((30f - age) * 1000f) : -1;
            watts = !fresh ? "—" : power == (int) power ? Integer.toString((int) power)
                    : String.format(java.util.Locale.US, "%.1f", power);
            energyLabel = Float.isNaN(this.energy) ? "—"
                    : String.format(java.util.Locale.US, "%.2f kWh", Math.max(0f, energy));
            today = Float.isNaN(this.energy) ? "今日 — kWh" : "今日 " + energyLabel;
        }

        float powerAt(long now) {
            return now <= validUntil ? power : Float.NaN;
        }

        String wattsAt(long now) {
            return now <= validUntil ? watts : "—";
        }
    }
    volatile float pcGpuFan = Float.NaN;
    volatile String pcGpuName = "";
    volatile float pcRam = Float.NaN;
    volatile float pcRamUsed = Float.NaN;
    volatile float pcRamTotal = Float.NaN;
    volatile float pcDisk = Float.NaN;
    volatile float pcDiskUsed = Float.NaN;
    volatile float pcDiskTotal = Float.NaN;
    volatile float pcDiskIo = Float.NaN;
    volatile String pcDiskName = "";
    volatile float pcNetDown = Float.NaN;
    volatile float pcNetUp = Float.NaN;
    volatile long pcUptime;
    volatile int pcCores;
    volatile long pcNowMs;
    volatile long pcNowAt;
    volatile int pcTzMin;
    final HudStyle hudStyle = new HudStyle();
    final SparkHistory sparks = new SparkHistory();

    boolean hasPcStats() {
        return pcStatsValid && pcStatsAt != 0
                && android.os.SystemClock.elapsedRealtime() - pcStatsAt < 12_000;
    }

    /** Publish the row count, drive names and both percentages together. */
    static final class DiskRow {
        final String name;
        final float io, used;

        DiskRow(String name, float io, float used) {
            this.name = name;
            this.io = io;
            this.used = used;
        }
    }
    volatile java.util.List<DiskRow> diskRows = java.util.Collections.emptyList();

    /** 默认显示 IO（磁盘忙时间），点一下卡片切成占用率。 */
    volatile boolean diskShowUsed;

    void clearPcStats() {
        pcStatsValid = false;
        pcStatsAt = 0;
        plug = null;
        pcCpuName = pcGpuName = pcDiskName = "";
        argus = false;
        pcCpu = pcCpuTemp = pcGpu = pcGpuTemp = pcGpuWatts = pcGpuFan = Float.NaN;
        pcVram = pcVramUsed = pcVramTotal = Float.NaN;
        pcRam = pcRamUsed = pcRamTotal = Float.NaN;
        pcDisk = pcDiskUsed = pcDiskTotal = pcDiskIo = Float.NaN;
        pcDiskRead = pcDiskWrite = pcNetDown = pcNetUp = Float.NaN;
        footerDisk = null;
        pcUptime = pcCores = 0;
        diskRows = java.util.Collections.emptyList();
        sparks.clear();
    }

    synchronized boolean updateAudioControls(int mask, long revision) {
        if (!clientConnected || mask < 0 || mask > 3 || revision <= audioControlsRevision) {
            return false;
        }
        audioControlsRevision = revision;
        audioControls = mask;
        return true;
    }

    synchronized boolean useLegacyAudioControls(long epoch) {
        if (peerEpoch != epoch || !clientConnected || audioControlsRevision >= 0) return false;
        audioControls = -1;
        return true;
    }

    synchronized long clearPeerData() {
        desktopTouchSession = 0;
        audioControls = 0;
        audioControlsRevision = -1;
        clearPcStats();
        pcName = "";
        pcNowMs = pcNowAt = 0;
        pcTzMin = 0;
        playLevel = 0f;
        return ++peerEpoch;
    }

    /** 上位机本次用的链路："usb" / "wifiadb" / "wifi"，空表示还没收到。 */
    volatile String linkVia = "";

    String formatLink() {
        if (clientIsLan || "wifi".equals(linkVia)) {
            return "WiFi 局域网";
        }
        if ("wifiadb".equals(linkVia)) {
            return "WiFi ADB";
        }
        if ("usb".equals(linkVia)) {
            return usbAdb ? "USB ADB" : "USB 已插入";
        }
        // 上位机还没告知链路：已连接但线拔了，只能是无线 ADB。
        if (clientConnected && !usbConnected) {
            return "WiFi ADB";
        }
        if (!usbConnected) {
            return "USB 未连接";
        }
        return usbAdb ? "USB ADB" : "USB 已插入";
    }

    String formatAudio() {
        String source = audioSource == null || audioSource.isEmpty() ? "" : " · " + audioSource;
        return sampleRate / 1000 + "kHz / 16bit / "
                + (channels == 1 ? "单声道" : channels + "声道") + source;
    }
}
