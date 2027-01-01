package com.lx04.pcbridge;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.os.SystemClock;
import android.view.View;
import android.util.LruCache;
import org.json.JSONObject;

final class ScreenMirror {
    static final ScreenMirror INSTANCE = new ScreenMirror();

    private final Object lock = new Object();
    private final Object inLock = new Object();
    private final Paint paint = new Paint();
    private final RectF dest = new RectF();
    private final Paint pointer = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path glyph = new Path();
    private String shape = "";
    private int pointerX, pointerY;
    private long pointerAt;
    private final CursorMotion motion = new CursorMotion();
    private byte[] motionKey;
    private int motionPackets;
    private final LruCache<Integer,CursorSprite> icons = new LruCache<>(16);
    private CursorSprite sprite;
    private long spriteStart;
    private long nextSpriteAt;
    private int spriteDraws;
    private int decodedFrames, drawnFrames, pointerMoves;
    private boolean freshFrame;
    private long statsAt;
    private final BitmapFactory.Options options = new BitmapFactory.Options();
    private final byte[] decodeScratch = new byte[32 * 1024];
    private Bitmap shown;
    private Bitmap scratch;
    private long frameAt;
    private byte[] pending;
    private Thread decoder;
    private volatile boolean running;
    private volatile int epoch;
    private volatile View host;

    private ScreenMirror() {
        options.inPreferredConfig = Bitmap.Config.ARGB_8888;
        options.inDither = false;
        options.inScaled = false;
        options.inMutable = true;
        options.inTempStorage = decodeScratch;
        paint.setFilterBitmap(false);
    }

    void attach(View view) {
        host = view;
    }

    void accept(byte[] jpeg, int format) {
        if (format != 0) {
            AvcVideo.INSTANCE.offer(jpeg,format);
            return;
        }
        AvcVideo.INSTANCE.reset(false);
        if (jpeg == null || jpeg.length < 24) {
            return;
        }
        synchronized (inLock) {
            if (!BridgeService.STATE.screenMirror) {
                return;
            }
            pending = jpeg;
            inLock.notify();
        }
        startDecoder();
    }

    void avcDisplayed() {
        boolean wake;
        synchronized (lock) {
            long now = SystemClock.elapsedRealtime();
            wake = frameAt == 0 || now - frameAt >= 1400;
            frameAt = now;
            freshFrame = true;
            decodedFrames++;
        }
        View view = host;
        if (wake && view != null) view.postInvalidateOnAnimation();
    }

    void clear() {
        AvcVideo.INSTANCE.reset(true);
        // Drop refs only. recycle() races the hardware render thread and leftover JPEG decodes.
        synchronized (inLock) {
            epoch++;
            pending = null;
            inLock.notifyAll();
        }
        synchronized (lock) {
            shown = null;
            scratch = null;
            frameAt = 0;
            shape = "";
            motion.clear();
            motionKey = null;
            BridgeService.STATE.lastCursorUdp = 0;
            sprite = null;
            nextSpriteAt = 0;
            spriteDraws = 0;
            if (!BridgeService.STATE.clientConnected) icons.evictAll();
            pointerAt = statsAt = 0;
            freshFrame = false;
            decodedFrames = drawnFrames = pointerMoves = 0;
        }
    }

    void cursor(JSONObject data) {
        int x = data.optInt("x", -1), y = data.optInt("y", -1);
        String kind = data.optString("shape", "");
        boolean extended = data.optBoolean("extended");
        int id = data.optInt("icon", 0);
        CursorSprite incoming = id > 0 ? CursorSprite.decode(data.optJSONObject("art")) : null;
        byte[] key = null;
        String encoded = data.optString("motion", "");
        if (encoded.length() == 24) {
            try {
                byte[] k = android.util.Base64.decode(encoded, android.util.Base64.DEFAULT);
                if (k.length == 16) key = k;
            } catch (IllegalArgumentException ignored) {}
        }
        synchronized (lock) {
            BridgeState s = BridgeService.STATE;
            if (!s.clientConnected || !s.screenMirror || s.virtualDesktop != extended) return;
            if (x < 0 || y < 0 || x >= 800 || y >= 480) kind = "";
            if (kind.isEmpty() || !s.clientIsLan) key = null;
            if (kind.isEmpty() || shape.isEmpty()) motion.clear();
            long now = SystemClock.elapsedRealtime();
            if (!motion.accept(data.optLong("tick", 0), x, y, now, data.optBoolean("still"))) return;
            motionKey = key;
            if (incoming != null) icons.put(id, incoming);
            CursorSprite next = id > 0 && !kind.isEmpty() ? icons.get(id) : null;
            boolean expired = now - pointerAt > 1100;
            pointerAt = now;
            if (!expired && pointerX == x && pointerY == y && shape.equals(kind) && sprite == next) return;
            if (sprite != next) {
                sprite = next;
                spriteStart = pointerAt;
                nextSpriteAt = 0;
            }
            pointerX = x;
            pointerY = y;
            shape = kind;
            pointerMoves++;
        }
        View view = host;
        if (view != null) view.postInvalidateOnAnimation();
    }

    // Only an authenticated TCP cursor update can select a graphic, enable
    // motion or change its per-shape key. Datagrams can only move that overlay.
    void motionPacket(byte[] packet) {
        synchronized (lock) {
            BridgeState state = BridgeService.STATE;
            if (motionKey == null || !state.clientConnected || !state.clientIsLan ||
                    !state.screenMirror || state.toastOverlay || shape.isEmpty()) return;
            int diff = 0;
            for (int i = 0; i < 16; i++) diff |= motionKey[i] ^ packet[4+i];
            if (diff != 0) return;
            java.nio.ByteBuffer buf = java.nio.ByteBuffer.wrap(packet).order(java.nio.ByteOrder.LITTLE_ENDIAN);
            long tick = buf.getLong(20);
            int x = buf.getShort(28), y = buf.getShort(30);
            if (tick <= 0 || x < 0 || y < 0 || x >= 800 || y >= 480) return;
            long now = SystemClock.elapsedRealtime();
            if (!motion.accept(tick, x, y, now, false)) return;
            state.lastCursorUdp = now;
            boolean unchanged = x == pointerX && y == pointerY && now - pointerAt <= 1100;
            pointerAt = now;
            if (unchanged) return;
            pointerX = x;
            pointerY = y;
            pointerMoves++;
            motionPackets++;
        }
        View view = host;
        if (view != null) view.postInvalidateOnAnimation();
    }

    // The pointer is a separate layer for either video format. Align samples to
    // the UI frame start so extra work before a draw does not move the pointer.
    private void drawPointer(Canvas c, int w, int h) {
        if (shape.isEmpty() || SystemClock.elapsedRealtime() - pointerAt > 1100) return;
        int save = c.save();
        c.scale(w / 800f, h / 480f);
        long now = SystemClock.elapsedRealtime();
        View target = host;
        long age = target == null ? 0 : SystemClock.uptimeMillis() - target.getDrawingTime();
        motion.sampleAt(age > 0 && age < 17 ? now-age : now);
        // Draw the trailing interpolated position even when input has stopped.
        if (target != null && motion.hasPendingSample()) target.postInvalidateOnAnimation();
        c.translate(motion.x(), motion.y());
        if (sprite != null) {
            int delay = sprite.draw(c, now - spriteStart);
            if (target != null && sprite.frames() > 1 && !motion.hasPendingSample()
                    && (now >= nextSpriteAt || now + delay < nextSpriteAt)) {
                nextSpriteAt = now + delay;
                target.postInvalidateDelayed(delay);
            }
            spriteDraws++;
            c.restoreToCount(save);
            return;
        }
        glyph.rewind();
        boolean solid = false;
        switch (shape) {
            case "text":
                glyph.moveTo(-4,-9); glyph.lineTo(4,-9);
                glyph.moveTo(0,-9); glyph.lineTo(0,9);
                glyph.moveTo(-4,9); glyph.lineTo(4,9);
                break;
            case "cross":
                glyph.moveTo(-10,0); glyph.lineTo(10,0);
                glyph.moveTo(0,-10); glyph.lineTo(0,10);
                break;
            case "ew": case "ns": case "nwse": case "nesw": case "move":
                if ("ns".equals(shape)) c.rotate(90);
                if ("nwse".equals(shape)) c.rotate(45);
                if ("nesw".equals(shape)) c.rotate(-45);
                glyph.moveTo(-10,0); glyph.lineTo(10,0);
                glyph.moveTo(-6,-4); glyph.lineTo(-10,0); glyph.lineTo(-6,4);
                glyph.moveTo(6,-4); glyph.lineTo(10,0); glyph.lineTo(6,4);
                if ("move".equals(shape)) {
                    glyph.moveTo(0,-10); glyph.lineTo(0,10);
                    glyph.moveTo(-4,-6); glyph.lineTo(0,-10); glyph.lineTo(4,-6);
                    glyph.moveTo(-4,6); glyph.lineTo(0,10); glyph.lineTo(4,6);
                }
                break;
            case "hand":
                solid = true;
                glyph.moveTo(-2,10); glyph.lineTo(-2,2); glyph.quadTo(0,-2,2,2);
                glyph.lineTo(2,7); glyph.quadTo(5,5,6,8); glyph.quadTo(9,6,10,9);
                glyph.quadTo(14,8,13,13); glyph.lineTo(11,21); glyph.lineTo(0,21);
                glyph.lineTo(-7,12); glyph.quadTo(-8,8,-5,9); glyph.lineTo(-2,12);
                glyph.close();
                break;
            case "wait": case "no":
                glyph.addCircle(0,0,8,Path.Direction.CW);
                if ("no".equals(shape)) { glyph.moveTo(-6,-6); glyph.lineTo(6,6); }
                else { glyph.moveTo(0,-5); glyph.lineTo(0,0); glyph.lineTo(3,2); }
                break;
            default:
                solid = true;
                glyph.moveTo(0,0); glyph.lineTo(0,20); glyph.lineTo(5,15);
                glyph.lineTo(9,23); glyph.lineTo(13,21); glyph.lineTo(9,13);
                glyph.lineTo(16,13); glyph.close();
        }
        pointer.setStyle(Paint.Style.STROKE);
        pointer.setStrokeJoin(Paint.Join.ROUND);
        pointer.setStrokeCap(Paint.Cap.ROUND);
        pointer.setStrokeWidth(solid ? 3.1f : 4f);
        pointer.setColor(0xFF10141B);
        c.drawPath(glyph, pointer);
        pointer.setColor(0xFFFFFFFF);
        pointer.setStrokeWidth(1.7f);
        if (solid) pointer.setStyle(Paint.Style.FILL);
        c.drawPath(glyph, pointer);
        c.restoreToCount(save);
    }

    boolean hasFrame() {
        synchronized (lock) {
            return BridgeService.STATE.avcPlaying || (shown != null && !shown.isRecycled());
        }
    }

    boolean stale() {
        synchronized (lock) {
            return frameAt != 0 && SystemClock.elapsedRealtime() - frameAt > 1500;
        }
    }

    void draw(Canvas canvas, int w, int h) {
        synchronized (lock) {
            if (!BridgeService.STATE.avcPlaying) {
                if (shown == null || shown.isRecycled()) return;
                dest.set(0, 0, w, h);
                boolean scale = shown.getWidth() != w || shown.getHeight() != h;
                paint.setFilterBitmap(scale);
                canvas.drawBitmap(shown, null, dest, paint);
            }
            drawPointer(canvas, w, h);
            if (freshFrame) {
                drawnFrames++;
                freshFrame = false;
            }
            long now = SystemClock.elapsedRealtime();
            if (statsAt == 0) statsAt = now;
            if (now - statsAt >= 5000) {
                android.util.Log.d("LX04Stream", "ms=" + (now - statsAt) + " decoded=" +
                        decodedFrames + " drawn=" + drawnFrames + " cursor=" + pointerMoves +
                        " spriteDraws=" + spriteDraws + " frames=" + (sprite == null ? 0 : sprite.frames()) +
                        " udp=" + motionPackets);
                motionPackets = 0;
                statsAt = now;
                spriteDraws = 0;
                decodedFrames = drawnFrames = pointerMoves = 0;
            }
        }
    }

    private void startDecoder() {
        synchronized (this) {
            if (decoder != null && decoder.isAlive()) {
                return;
            }
            running = true;
            decoder = new Thread(this::decodeLoop, "lx04-mirror");
            decoder.start();
        }
    }

    /** 没有新帧这么久就退出解码线程：不再常驻一个线程 + 解码器实例，
     *  accept() 收到新帧会自动 startDecoder() 重新拉起。 */
    private static final long DECODER_IDLE_MS = 15_000L;

    private void decodeLoop() {
        while (running) {
            byte[] jpeg;
            int myEpoch;
            synchronized (inLock) {
                long idleUntil = android.os.SystemClock.elapsedRealtime() + DECODER_IDLE_MS;
                while (running && pending == null) {
                    long left = idleUntil - android.os.SystemClock.elapsedRealtime();
                    if (left <= 0) {
                        running = false;
                        return;
                    }
                    try {
                        inLock.wait(left);
                    } catch (InterruptedException e) {
                        return;
                    }
                }
                if (pending == null) {
                    continue;
                }
                jpeg = pending;
                pending = null;
                myEpoch = epoch;
            }
            if (!running || jpeg == null) {
                continue;
            }
            Bitmap reuse;
            synchronized (lock) {
                if (myEpoch != epoch) {
                    continue;
                }
                reuse = scratch;
            }
            options.inBitmap = (reuse != null && !reuse.isRecycled() && reuse.isMutable()) ? reuse : null;
            Bitmap decoded = decode(jpeg);
            if (decoded == null && options.inBitmap != null) {
                options.inBitmap = null;
                decoded = decode(jpeg);
            }
            if (decoded == null) {
                continue;
            }
            synchronized (lock) {
                if (myEpoch != epoch) {
                    continue;
                }
                Bitmap oldShown = shown;
                shown = decoded;
                scratch = (oldShown != null && oldShown != decoded) ? oldShown : null;
                frameAt = SystemClock.elapsedRealtime();
                decodedFrames++;
                freshFrame = true;
            }
            View view = host;
            if (view != null) {
                view.postInvalidateOnAnimation();
            }
        }
    }

    private Bitmap decode(byte[] jpeg) {
        try {
            return BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, options);
        } catch (RuntimeException e) {
            return null;
        }
    }
}
