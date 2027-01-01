package com.lx04.pcbridge;

import android.media.MediaCodec;
import android.media.MediaFormat;
import android.os.SystemClock;
import android.util.Log;
import android.view.Surface;
import android.view.SurfaceHolder;
import java.nio.ByteBuffer;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

/** The hardware compositor displays video below the independently drawn HUD and pointer. */
final class AvcVideo implements SurfaceHolder.Callback {
    static final AvcVideo INSTANCE = new AvcVideo();
    private static final String TAG = "LX04Avc";
    private SurfaceHolder display;
    private final Object codecLock = new Object();
    private volatile Session active;
    private int failed;
    private static final String[] TYPES = {"", "video/avc", "video/hevc", "video/x-vnd.on2.vp8"};

    private void publish() {
        BridgeState s = BridgeService.STATE;
        s.videoReady = display != null && display.getSurface().isValid() ? 14 & ~failed : 0;
        s.avcReady = (s.videoReady & 2) != 0;
        s.flushStatus = true;
    }

    @Override public synchronized void surfaceCreated(SurfaceHolder holder) {
        reset(false);
        display = holder;
        failed = 0;
        publish();
    }
    @Override public void surfaceChanged(SurfaceHolder holder, int format, int w, int h) {}
    @Override public synchronized void surfaceDestroyed(SurfaceHolder holder) {
        if (display == holder) {
            display = null;
            reset(false);
            publish();
        }
    }
    synchronized void updateRotation() {
        if (active != null && active.rotated != BridgeService.STATE.upsideDown) reset(true);
    }

    private synchronized void submitted(Session session) {
        if (session != active) return;
        session.lastDraw = SystemClock.elapsedRealtime();
        if (!BridgeService.STATE.avcPlaying) {
            BridgeService.STATE.videoCodec = session.format;
            BridgeService.STATE.avcPlaying = true;
            BridgeService.STATE.flushStatus = true;
            MainActivity.refreshHud();
            Log.i(TAG,"First direct frame submitted in " + (session.lastDraw-session.start) + " ms");
        }
        ScreenMirror.INSTANCE.avcDisplayed();
    }

    synchronized void reset(boolean retry) {
        Session old = active;
        active = null;
        if (old != null) old.interrupt();
        if (BridgeService.STATE.avcPlaying) {
            BridgeService.STATE.avcPlaying = false;
            BridgeService.STATE.videoCodec = 0;
            BridgeService.STATE.videoWaitMs = -1;
            BridgeService.STATE.flushStatus = true;
            MainActivity.refreshHud();
        }
        if (retry && failed != 0) {
            failed = 0;
            publish();
        }
    }

    private synchronized void fail(Session session, String reason) {
        if (session != active) return;
        failed |= (1 << session.format);
        reset(false);
        publish();
        Log.w(TAG,"Disabled " + TYPES[session.format] + ": " + reason);
    }

    synchronized void offer(byte[] data, int format) {
        if (!BridgeService.STATE.screenMirror || !BridgeService.STATE.clientConnected ||
                display == null || format < 1 || format > 3 || (failed & (1 << format)) != 0) return;
        if (active != null && active.format != format) reset(false);
        if (active == null) {
            active = new Session(display.getSurface(), format);
            active.start();
        }
        Session current = active;
        long now = SystemClock.elapsedRealtime();
        if (now - current.lastDraw > 2500 && now - current.lastInput < 1200) {
            fail(current,"no output");
            return;
        }
        if (now - current.lastInput >= 1200) current.lastDraw = now;
        current.lastInput = now;
        if (!current.queue.offer(new Packet(data))) fail(current,"decoder queue full");
    }

    private static final class Packet {
        final byte[] data;
        final long receivedUs = System.nanoTime()/1000;
        Packet(byte[] bytes) { data = bytes; }
    }

    private final class Session extends Thread {
        final Surface surface;
        final int format;
        final boolean rotated = BridgeService.STATE.upsideDown;
        final ArrayBlockingQueue<Packet> queue = new ArrayBlockingQueue<>(8);
        final long start = SystemClock.elapsedRealtime();
        volatile long lastDraw = start, lastInput = start;
        Session(Surface target, int format) {
            super("lx04-video-decode");
            surface = target;
            this.format = format;
        }

        @Override public void run() {
            // A single Surface can have only one producer, even during a fast restart.
            synchronized (codecLock) {
                if (active == this) decode();
            }
        }
        private void decode() {
            MediaCodec codec = null;
            try {
                MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
                Packet packet = null;
                long pts = 0;
                int pendingOutput = 0;
                long statsStart = start, totalUs = 0;
                int outputs = 0, submissions = 0;
                long waitStart = start, waitUs = 0, previousPts = 0;
                int waitCount = 0;
                while (active == this && !isInterrupted()) {
                    // An idle MTK decoder can retain reference frames indefinitely.
                    // Block on new input after the output has had time to drain.
                    if (packet == null) {
                        long gap = SystemClock.elapsedRealtime() - lastInput;
                        packet = queue.poll(pendingOutput > 0 && gap < 100 ? 1 : 100, TimeUnit.MILLISECONDS);
                    }
                    if (active != this) break;
                    byte[] pending = packet == null ? null : packet.data;
                    if (codec == null) {
                        if (pending == null) continue;
                        MediaFormat fmt = MediaFormat.createVideoFormat(TYPES[format],800,480);
                        if (!configureHeaders(fmt,pending,format)) {
                            packet = null;
                            continue;
                        }
                        fmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE,256*1024);
                        fmt.setInteger(MediaFormat.KEY_PRIORITY,0);
                        fmt.setInteger(MediaFormat.KEY_OPERATING_RATE,57);
                        if (android.os.Build.VERSION.SDK_INT >= 30) fmt.setInteger("low-latency",1);
                        if (rotated) fmt.setInteger(MediaFormat.KEY_ROTATION,180);
                        if (!surface.isValid()) throw new IllegalStateException("invalid video surface");
                        codec = MediaCodec.createDecoderByType(TYPES[format]);
                        if (codec.getName().startsWith("OMX.MTK.") && android.os.Build.VERSION.SDK_INT >= 24)
                            fmt.setInteger("vdec-lowlatency", 1);
                        codec.configure(fmt,surface,null,0);
                        codec.start();
                        Log.i(TAG,"Started " + codec.getName());
                    }
                    if (pending != null) {
                        int in = codec.dequeueInputBuffer(1500);
                        if (in >= 0) {
                            ByteBuffer buf = codec.getInputBuffer(in);
                            if (buf == null || buf.capacity()<pending.length) throw new IllegalStateException("input");
                            buf.clear();
                            buf.put(pending);
                            pts = Math.max(pts+1,packet.receivedUs);
                            codec.queueInputBuffer(in,0,pending.length,pts,0);
                            packet = null;
                            pendingOutput++;
                        }
                    }
                    int newest = -1;
                    long newestPts = 0;
                    for (;;) {
                        int out = codec.dequeueOutputBuffer(info,0);
                        if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED ||
                                out == MediaCodec.INFO_OUTPUT_BUFFERS_CHANGED) continue;
                        if (out < 0) break;
                        if (newest >= 0) codec.releaseOutputBuffer(newest,false);
                        newest = out;
                        newestPts = info.presentationTimeUs;
                        outputs++;
                        pendingOutput = Math.max(0,pendingOutput-1);
                    }
                    if (newest >= 0) {
                        long delayUs = Math.max(0,System.nanoTime()/1000 - newestPts);
                        totalUs += delayUs;
                        if (newestPts > previousPts && newestPts - previousPts < 100000) {
                            waitUs += delayUs;
                            waitCount++;
                        }
                        previousPts = newestPts;
                        submissions++;
                        if (active != this) break;
                        // Collapse stale decoder outputs above. Preserve the remaining
                        // frames in delivery order when Wi-Fi delivers a short burst.
                        // Zero disables timestamp-based coalescing in SurfaceFlinger.
                        codec.releaseOutputBuffer(newest, 0L);
                        submitted(this);
                        long now = SystemClock.elapsedRealtime();
                        if (now - waitStart >= 2000) {
                            synchronized (AvcVideo.this) {
                                if (active == this)
                                    BridgeService.STATE.videoWaitMs = waitCount >= 15 ?
                                        (int)(waitUs / waitCount / 1000) : -1;
                            }
                            waitStart = now;
                            waitUs = waitCount = 0;
                        }
                        if (now - statsStart >= 5000) {
                            Log.d("LX04Stream","decoderMs=" + (now-statsStart) + " outputs=" + outputs +
                                " submitted=" + submissions + " pending=" + pendingOutput +
                                " queued=" + queue.size() + " averageWaitMs=" + totalUs/submissions/1000);
                            statsStart = now;
                            totalUs = outputs = submissions = 0;
                        }
                    }
                }
            } catch (InterruptedException ignored) {
            } catch (Exception e) {
                fail(this,e.toString());
            } finally {
                if (codec != null) {
                    try { codec.stop(); } catch (Exception ignored) {}
                    try { codec.release(); } catch (Exception ignored) {}
                }
                // SurfaceHolder owns this surface.
            }
        }
    }

    static boolean configureHeaders(MediaFormat fmt, byte[] au, int format) {
        if (format == 3) {
            // Raw VP8 key frame. No IVF header or codec-specific data.
            return au.length >= 10 && (au[0] & 1) == 0 &&
                (au[3] & 255) == 0x9d && au[4] == 1 && au[5] == 0x2a;
        }
        boolean hevc = format == 2;
        ByteBuffer sps = nal(au,hevc ? 33 : 7,hevc);
        ByteBuffer pps = nal(au,hevc ? 34 : 8,hevc);
        if (sps == null || pps == null) return false;
        if (hevc) {
            ByteBuffer vps = nal(au,32,true);
            if (vps == null) return false;
            ByteBuffer all = ByteBuffer.allocate(vps.remaining()+sps.remaining()+pps.remaining());
            all.put(vps).put(sps).put(pps);
            all.flip();
            fmt.setByteBuffer("csd-0", all);
        } else {
            fmt.setByteBuffer("csd-0",sps);
            fmt.setByteBuffer("csd-1",pps);
        }
        return true;
    }

    static ByteBuffer nal(byte[] au, int type, boolean hevc) {
        int from = -1;
        for (int i = 0; i+3 < au.length; i++) {
            if (au[i] != 0 || au[i+1] != 0 || au[i+2] != 1) continue;
            int start = i > 0 && au[i-1] == 0 ? i-1 : i;
            if (from >= 0) return ByteBuffer.wrap(au,from,start-from).slice();
            if ((hevc ? (au[i+3] >> 1) & 63 : au[i+3] & 31) == type) from = start;
        }
        return from < 0 ? null : ByteBuffer.wrap(au,from,au.length-from).slice();
    }
}
