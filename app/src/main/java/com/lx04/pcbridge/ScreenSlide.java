package com.lx04.pcbridge;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.PixelCopy;
import android.view.Surface;
import android.view.SurfaceView;
import android.widget.FrameLayout;

/** Keep the live video Surface attached through each page change. */
final class ScreenSlide extends FrameLayout {
    private static final int COPY_MS = 80, SLIDE_MS = 280, WAIT_MS = 850, FADE_MS = 125;
    private final SurfaceView video;
    private final StatusHudView hud;
    final DesktopLift lift;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Runnable copyTimeout = () -> commit(null);
    private final Runnable timeout = this::reset;
    private boolean active, capturing, copying, fromMirror, fromDesktop, target, inverted;
    private int sequence, dx;
    private long started, reveal;
    private Bitmap outgoing;

    ScreenSlide(Context context, FrameLayout page, SurfaceView video, StatusHudView hud) {
        super(context);
        this.video = video;
        this.hud = hud;
        paint.setTextAlign(Paint.Align.CENTER);
        paint.setTextSize(17 * getResources().getDisplayMetrics().density);
        addView(page, -1, -1);
        lift = new DesktopLift(context, page, hud);
        addView(lift, -1, -1);
    }

    boolean busy() {
        return active || lift.busy();
    }

    void change(boolean extended, int direction) {
        BridgeState s = BridgeService.STATE;
        if (busy() || !available(s)) return;
        if (lift.waiting()) lift.reset();
        if (!s.screenMirror || s.virtualDesktop == extended || direction == 0) return;
        active = capturing = true;
        fromMirror = s.screenMirror;
        fromDesktop = s.virtualDesktop;
        target = extended;
        inverted = s.upsideDown;
        int sign = inverted ? -1 : 1;
        dx = sign * Integer.signum(direction) * getWidth();
        int w = getWidth(), h = getHeight();
        if (w <= 0 || h <= 0) {
            commit(null);
            reset();
            return;
        }
        if (!fromMirror || !s.avcPlaying) {
            Bitmap frame = null;
            try {
                frame = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
            } catch (RuntimeException | OutOfMemoryError ignored) {}
            commit(frame);
            return;
        }

        // Android 8 can block the caller in PixelCopy. Limit readback to one private
        // Surface at a time, and let the gesture proceed even if the driver stalls.
        Surface surface = video.getHolder().getSurface();
        if (copying || surface == null || !surface.isValid()) {
            commit(null);
            return;
        }
        copying = true;
        int id = ++sequence;
        main.postDelayed(copyTimeout, COPY_MS);
        try {
            new Thread(() -> {
                try {
                    Bitmap frame = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
                    PixelCopy.request(surface, frame, result ->
                            copied(id, result == PixelCopy.SUCCESS ? frame : null), main);
                } catch (RuntimeException | OutOfMemoryError failure) {
                    main.post(() -> copied(id, null));
                }
            }, "lx04-slide-copy").start();
        } catch (RuntimeException | OutOfMemoryError failure) {
            copied(id, null);
        }
    }

    private boolean available(BridgeState s) {
        return s.clientConnected && !s.uiHidden && !s.toastOverlay;
    }

    private void copied(int id, Bitmap frame) {
        copying = false;
        if (id == sequence && capturing) commit(frame);
    }

    private void commit(Bitmap frame) {
        if (!capturing) return;
        capturing = false;
        main.removeCallbacks(copyTimeout);
        BridgeState s = BridgeService.STATE;
        if (!available(s) || s.screenMirror != fromMirror || s.virtualDesktop != fromDesktop
                || inverted != s.upsideDown) {
            reset();
            return;
        }
        if (frame != null) {
            // AVC pixels already have the decoder's orientation. Rotate only the HUD.
            try {
                Canvas c = new Canvas(frame);
                if (inverted) c.rotate(180f, getWidth() / 2f, getHeight() / 2f);
                hud.draw(c);
                outgoing = frame;
            } catch (RuntimeException | OutOfMemoryError ignored) {}
        }
        BridgeService.setDisplayMode(getContext(), true, target);
        started = SystemClock.uptimeMillis();
        reveal = 0;
        main.postDelayed(timeout, WAIT_MS + FADE_MS + 100);
        invalidate();
    }

    @Override protected void dispatchDraw(Canvas canvas) {
        super.dispatchDraw(canvas);
        if (!active) return;
        BridgeState s = BridgeService.STATE;
        if (!available(s) || s.upsideDown != inverted) {
            reset();
            return;
        }
        if (capturing) return;
        if (!s.screenMirror || s.virtualDesktop != target) {
            reset();
            return;
        }
        long now = SystemClock.uptimeMillis(), elapsed = now - started;
        // Allow the new Surface buffer to reach the compositor before revealing it.
        if (reveal == 0 && (elapsed >= WAIT_MS ||
                (elapsed >= 65 && ScreenMirror.INSTANCE.hasFrame()))) reveal = now;
        float cover = reveal == 0 ? 1f : Math.max(0f, 1f - (now - reveal) / (float) FADE_MS);
        float remaining = Math.max(0f, 1f - elapsed / (float) SLIDE_MS);
        remaining *= remaining * remaining;
        if (cover > 0) {
            int save = canvas.save();
            canvas.translate(-dx * .24f * remaining, 0);
            drawPanel(canvas, target ? "正在准备扩展桌面…" : "正在连接屏幕镜像…", cover);
            canvas.restoreToCount(save);
        }
        if (remaining > 0) {
            int save = canvas.save();
            canvas.translate(dx * (1f - remaining), 0);
            if (outgoing != null) canvas.drawBitmap(outgoing, 0, 0, null);
            else drawPanel(canvas, fromDesktop ? "扩展桌面" : (fromMirror ? "屏幕镜像" : "状态监视"), 1f);
            canvas.restoreToCount(save);
        } else {
            outgoing = null;
            if (cover <= 0) {
                reset();
                return;
            }
        }
        postInvalidateOnAnimation();
    }

    private void drawPanel(Canvas c, String label, float opacity) {
        float x = getWidth() / 2f, y = getHeight() / 2f;
        boolean light = BridgeService.STATE.lightTheme;
        paint.setColor(light ? 0xffedf3fc : 0xff101c30);
        paint.setAlpha(Math.round(255 * opacity));
        c.drawRect(0, 0, getWidth(), getHeight(), paint);
        if (inverted) c.rotate(180f, x, y);
        paint.setColor(light ? 0xff294563 : 0xffdce9fb);
        paint.setAlpha(Math.round(255 * opacity));
        c.drawText(label, x, y - (paint.ascent() + paint.descent()) / 2f, paint);
    }

    void reset() {
        lift.reset();
        if (!active) return;
        active = capturing = false;
        sequence++;
        main.removeCallbacks(copyTimeout);
        main.removeCallbacks(timeout);
        // Do not recycle a bitmap still referenced by RenderThread or PixelCopy.
        outgoing = null;
        invalidate();
    }

    @Override protected void onDetachedFromWindow() {
        reset();
        super.onDetachedFromWindow();
    }

    @Override protected void onSizeChanged(int w, int h, int oldW, int oldH) {
        super.onSizeChanged(w, h, oldW, oldH);
        reset();
    }
}
