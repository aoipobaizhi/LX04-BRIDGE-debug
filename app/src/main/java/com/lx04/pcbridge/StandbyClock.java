package com.lx04.pcbridge;

import android.content.Context;
import android.content.Intent;
import android.graphics.Canvas;
import android.graphics.RectF;
import android.net.Uri;
import android.os.SystemClock;
import android.widget.Toast;
import android.graphics.Paint;
import android.graphics.Typeface;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Locale;

/** Offline clock. All coordinates are in a centered 800 x 480 design space. */
final class StandbyClock {
    private static final DateTimeFormatter DATE =
            DateTimeFormatter.ofPattern("M月d日    EEEE", Locale.CHINA);
    private static final DateTimeFormatter TIME = DateTimeFormatter.ofPattern("HH:mm", Locale.US);
    private static final DateTimeFormatter SS = DateTimeFormatter.ofPattern("ss", Locale.US);
    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Typeface digits = Typeface.create("sans-serif", Typeface.NORMAL);
    private final Typeface medium = Typeface.create("sans-serif-medium", Typeface.NORMAL);
    private long lastSecond = -1;
    private String timeLabel, secondLabel, date;
    private int seconds;
    private final RectF startRect = new RectF();
    private boolean pressed;
    private float downX, downY;
    // Only suppress accidental double taps. Opening XiaoAI gives no power-on acknowledgement.
    private static final long TAP_GUARD_MS = 2_000L;
    private static final long RETRY_LABEL_MS = 2_000L;
    private static long retryAt;
    private static final String POWER_COMMAND = "打开我的电脑";

    private static boolean ready(BridgeState state) {
        return !state.clientConnected && !state.wifiPairing && !state.uiHidden
                && SystemClock.elapsedRealtime() >= retryAt;
    }

    void down(float x, float y) {
        pressed = ready(BridgeService.STATE) && startRect.contains(x, y);
        downX = x;
        downY = y;
    }

    boolean move(float x, float y) {
        if (Math.abs(x - downX) > 16 || Math.abs(y - downY) > 16) return cancel();
        return false;
    }

    boolean cancel() {
        boolean changed = pressed;
        pressed = false;
        return changed;
    }

    void connected() {
        pressed = false;
        retryAt = 0;
    }

    void up(Context context, float x, float y) {
        move(x, y);
        boolean tap = pressed && startRect.contains(x, y);
        pressed = false;
        if (!tap || !ready(BridgeService.STATE)) return;
        Uri uri = Uri.parse("mico://homepage/nlp_request").buildUpon()
                .appendQueryParameter("query", POWER_COMMAND).build();
        Intent ask = new Intent(Intent.ACTION_VIEW, uri).setPackage("com.xiaomi.micolauncher")
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            context.startActivity(ask);
        } catch (RuntimeException unsupported) {
            Toast.makeText(context, "未能打开小爱，可再次点击或说「打开我的电脑」", Toast.LENGTH_SHORT).show();
            return;
        }
        long deadline = SystemClock.elapsedRealtime() + TAP_GUARD_MS;
        retryAt = deadline;
        // Schedule both text changes from the tap, independent of the whole-second clock tick.
        android.os.Handler handler = new android.os.Handler(android.os.Looper.getMainLooper());
        handler.postDelayed(() -> {
            if (retryAt != deadline) return;
            BridgeState state = BridgeService.STATE;
            if (state.clientConnected || state.uiHidden || state.wifiPairing) return;
            MainActivity.refreshHud();
            if (!(context instanceof MainActivity)) return;
            MainActivity activity = (MainActivity) context;
            if (activity.isFinishing() || activity.isDestroyed() || activity.hasWindowFocus()) return;
            // Some firmwares put XiaoAI in a separate foreground activity.
            try {
                android.app.ActivityManager manager = (android.app.ActivityManager)
                        context.getSystemService(Context.ACTIVITY_SERVICE);
                for (android.app.ActivityManager.AppTask task : manager.getAppTasks()) {
                    if (task.getTaskInfo().id == activity.getTaskId()) {
                        task.moveToFront();
                        return;
                    }
                }
            } catch (RuntimeException ignored) {}
            BridgeService.showUi(context.getApplicationContext());
        }, TAP_GUARD_MS);
        handler.postDelayed(() -> {
            // A new tap owns its own deadlines. Never change focus when only the label expires.
            if (retryAt == deadline && ready(BridgeService.STATE)) MainActivity.refreshHud();
        }, TAP_GUARD_MS + RETRY_LABEL_MS);
    }

    void draw(Canvas canvas, int w, int h, BridgeState state) {
        drawClock(canvas, w, h, state, false);
    }

    /** Display only the clock. A gesture from the previous page must not reach the power button. */
    void drawFace(Canvas canvas, int w, int h, BridgeState state) {
        cancel();
        startRect.setEmpty();
        drawClock(canvas, w, h, state, true);
    }

    private void drawClock(Canvas canvas, int w, int h, BridgeState state, boolean faceOnly) {
        if (w <= 0 || h <= 0) return;
        long now = System.currentTimeMillis() / 1000;
        if (lastSecond != now) {
            LocalDateTime time = LocalDateTime.now();
            timeLabel = TIME.format(time);
            secondLabel = SS.format(time);
            date = DATE.format(time);
            seconds = time.getSecond();
            lastSecond = now;
        }
        int ink = 0xfff7fbff;
        int accent = 0xffd9edff;
        float scale = Math.min(w / 800f, h / 480f);
        ClockWallpaper.draw(canvas, w, h);
        canvas.save();
        canvas.translate(w / 2f, h / 2f);
        canvas.scale(scale, scale);
        canvas.translate(-400, -240);
        // The open sky on the left leaves the sunlit ridge unobstructed.
        p.setStyle(Paint.Style.FILL);
        p.setTextAlign(Paint.Align.LEFT);
        p.setTypeface(digits);
        p.setTextSize(150);
        p.setLetterSpacing(-.055f);
        p.setColor(ink);
        canvas.drawText(timeLabel, 36, 168, p);
        p.setLetterSpacing(.035f);
        p.setTypeface(medium);
        p.setTextSize(26);
        canvas.drawText(date, 49, 221, p);
        float cx = 49 + p.measureText(date) + 41;
        p.setLetterSpacing(0);
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeCap(Paint.Cap.ROUND);
        p.setStrokeWidth(2.6f);
        p.setColor(0x4cffffff);
        canvas.drawCircle(cx, 211, 18, p);
        p.setColor(0xffffd4b9);
        canvas.drawArc(cx - 18, 193, cx + 18, 229, -90, seconds * 6f, false, p);
        p.setStyle(Paint.Style.FILL);
        p.setTextAlign(Paint.Align.CENTER);
        p.setTextSize(16);
        p.setColor(ink);
        canvas.drawText(secondLabel, cx, 211 - (p.ascent() + p.descent()) / 2, p);
        p.setColor(accent);
        if (faceOnly) {
            canvas.restore();
            return;
        }
        startRect.setEmpty();
        if (!state.wifiPairing) {
            startRect.set(w / 2f - 121 * scale, h / 2f + 139 * scale,
                    w / 2f + 121 * scale, h / 2f + 211 * scale);
            long elapsed = SystemClock.elapsedRealtime();
            long left = Math.max(0, (retryAt - elapsed + 999) / 1000);
            boolean recent = retryAt != 0 && elapsed < retryAt + RETRY_LABEL_MS;
            p.setColor(pressed ? 0xff284d7e : 0xff122b50);
            canvas.drawRoundRect(279, 379, 521, 451, 36, 36, p);
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(1.6f);
            p.setColor(0x99cde8ff);
            canvas.drawRoundRect(279, 379, 521, 451, 36, 36, p);
            p.setColor(accent);
            if (left == 0) {
                p.setStrokeCap(Paint.Cap.ROUND);
                p.setStrokeWidth(3.4f);
                canvas.drawArc(312, 402, 338, 428, -52, 284, false, p);
                canvas.drawLine(325, 399, 325, 413, p);
            }
            p.setStyle(Paint.Style.FILL);
            p.setTypeface(medium);
            p.setTextSize(left == 0 ? 27 : 22);
            String label = left > 0 ? "已请求 · " + left + " 秒" : (recent ? "重试开机" : "启动电脑");
            canvas.drawText(label, left == 0 ? 421 : 400, 415 - (p.ascent() + p.descent()) / 2, p);
        } else if (!state.wifiPairCode.isEmpty()) {
            p.setColor(ink);
            p.setTypeface(Typeface.DEFAULT);
            p.setTextSize(24);
            canvas.drawText(state.wifiIp + "    配对码  " + state.wifiPairCode, 400, 438, p);
        }
        canvas.restore();
    }
}
