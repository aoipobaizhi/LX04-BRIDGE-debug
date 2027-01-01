package com.lx04.pcbridge;

import android.animation.Animator;
import android.animation.AnimatorListenerAdapter;
import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Shader;
import android.os.SystemClock;
import android.view.View;
import android.view.animation.PathInterpolator;

/** One translation for the outgoing video and HUD. The incoming page shares its edge. */
final class DesktopLift extends View {
    private static final int IDLE = 0, DRAG = 1, SETTLE = 2, WAIT = 3, FADE = 4;
    private final StatusHudView hud;
    private final View layers;
    private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint background = new Paint();
    private final PathInterpolator ease = new PathInterpolator(.21f, .6f, .28f, 1f);
    private final Runnable check = this::checkFrame;
    private final Runnable reveal = this::reveal;
    private int phase, sign;
    private boolean light, inverted, fromVideo, extended;
    private long deadline;
    private float position;
    private ValueAnimator travel;

    DesktopLift(Context context, View layers, StatusHudView hud) {
        super(context);
        this.hud = hud;
        this.layers = layers;
        setVisibility(INVISIBLE);
        ink.setTextAlign(Paint.Align.CENTER);
        ink.setStrokeCap(Paint.Cap.ROUND);
    }

    boolean busy() {
        return phase == DRAG || phase == SETTLE;
    }

    boolean waiting() {
        return phase == WAIT || phase == FADE;
    }

    private boolean valid() {
        BridgeState s = BridgeService.STATE;
        return s.clientConnected && !s.toastOverlay && !s.uiHidden && s.upsideDown == inverted
                && (waiting() ? s.screenMirror && s.virtualDesktop == extended
                              : s.screenMirror == fromVideo && (!fromVideo || s.virtualDesktop == extended));
    }

    void drag(int action, float progress) {
        if (phase == IDLE) {
            BridgeState s = BridgeService.STATE;
            if (getHeight() == 0) return;
            fromVideo = action == ClockPull.STATUS;
            extended = fromVideo ? s.virtualDesktop : action == ClockPull.EXTEND_UP;
            inverted = s.upsideDown;
            sign = (inverted ? -1 : 1) * (fromVideo ? -1 : 1);
            light = s.lightTheme;
            if (!valid()) return;
            phase = DRAG;
            background.setShader(new LinearGradient(0, 0, getWidth() * .65f, getHeight(),
                    light ? 0xffe2f5f3 : 0xff19364b, light ? 0xffedf2fd : 0xff0e1729, Shader.TileMode.CLAMP));
            setRotation(inverted ? 180f : 0f);
            invalidate();
            setVisibility(VISIBLE);
        }
        if (phase != DRAG) return;
        if (!valid()) { reset(); return; }
        move(progress);
    }

    private void move(float p) {
        position = p;
        int offset = Math.round(p * getHeight());
        (fromVideo ? layers : hud).setTranslationY(-sign * offset);
        setTranslationY(sign * (getHeight() - offset));
    }

    void settle(boolean commit) {
        if (phase != DRAG) return;
        if (!valid()) { reset(); return; }
        phase = SETTLE;
        float dest = commit ? 1f : 0f;
        float left = Math.abs(position - dest);
        if (left * getHeight() < 1f) {
            finish(commit);
            return;
        }
        travel = ValueAnimator.ofFloat(position, dest);
        travel.setDuration(85 + Math.round(235f * left));
        travel.setInterpolator(ease);
        travel.addUpdateListener(a -> {
            if (!valid()) reset();
            else move((float) a.getAnimatedValue());
        });
        travel.addListener(new AnimatorListenerAdapter() {
            @Override public void onAnimationEnd(Animator animator) {
                if (phase == SETTLE && travel == animator) finish(commit);
            }
        });
        travel.start();
    }

    private void finish(boolean commit) {
        travel = null;
        if (!commit || !valid()) { reset(); return; }
        // Reuse the incoming page as a cover until the first *new* frame has been presented.
        move(1f);
        layers.setTranslationY(0);
        hud.setTranslationY(0);
        if (fromVideo) {
            BridgeService.setDisplayMode(getContext(), false, false);
            reset();
            return;
        }
        phase = WAIT;
        BridgeService.setDisplayMode(getContext(), true, extended);
        deadline = SystemClock.uptimeMillis() + 4500;
        postDelayed(check, 40);
    }

    private void checkFrame() {
        if (phase != WAIT) return;
        if (!valid()) { reset(); return; }
        if (ScreenMirror.INSTANCE.hasFrame() || BridgeService.STATE.desktopFailed
                || SystemClock.uptimeMillis() >= deadline) {
            hud.invalidate();
            postOnAnimation(reveal);
        } else postDelayed(check, 42);
    }

    private void reveal() {
        if (phase != WAIT) return;
        if (!valid()) { reset(); return; }
        phase = FADE;
        animate().alpha(0f).setStartDelay(30).setDuration(115).withEndAction(this::reset).start();
    }

    void reset() {
        if (phase == IDLE) return;
        phase = IDLE;
        if (travel != null) {
            travel.cancel();
            travel = null;
        }
        removeCallbacks(check);
        removeCallbacks(reveal);
        animate().cancel();
        setVisibility(INVISIBLE);
        setAlpha(1f);
        layers.setTranslationY(0);
        hud.setTranslationY(0);
        setTranslationY(0);
        position = 0f;
        hud.invalidate();
    }

    @Override protected void onDraw(Canvas c) {
        int w = getWidth(), h = getHeight();
        if (fromVideo) {
            hud.drawDetails(c, w, h, BridgeService.STATE);
            return;
        }
        c.drawRect(0, 0, w, h, background);
        int saved = c.save();
        c.translate(w / 2f, h / 2f);
        float unit = Math.min(w / 800f, h / 480f);
        c.scale(unit, unit);
        ink.setColor(light ? 0xff00795e : 0xff76e7c2);
        ink.setStyle(Paint.Style.STROKE);
        ink.setStrokeWidth(4f);
        c.drawRoundRect(-40,-79,40,-28,8,8,ink);
        c.drawLine(0,-28,0,-17,ink);
        c.drawLine(-17,-17,17,-17,ink);
        ink.setStyle(Paint.Style.FILL);
        ink.setTextSize(32);
        ink.setColor(light ? 0xff1a3345 : 0xffeff6ff);
        c.drawText(extended ? "扩展桌面" : "屏幕镜像",0,37,ink);
        ink.setTextSize(20);
        ink.setColor(light ? 0xff536579 : 0xffb4c8de);
        c.drawText(extended && BridgeService.STATE.desktopTouchEnabled
                ? "单指操作电脑  ·  双指横滑切屏  ·  双指下滑返回"
                : "左右滑动切屏  ·  下滑返回详情",0,78,ink);
        c.restoreToCount(saved);
    }
}
