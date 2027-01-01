package com.lx04.pcbridge;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.view.animation.DecelerateInterpolator;
import android.widget.FrameLayout;

/** In-app only. The video surface and status UI stay in their original session. */
final class ClockDrawer extends FrameLayout {
    private final ScreenSlide page;
    private final StatusHudView hud;
    private final View scrim, face;
    private final ClockPull pull = new ClockPull();
    private long touchSession;
    private MotionEvent edgeDown;
    private final TouchGesture touch = new TouchGesture((action, x, y) ->
            touchSession != 0 && ("cancel".equals(action) || touchSession == BridgeService.STATE.desktopTouchSession)
                    && BridgeService.sendDesktopTouch(action, x, y));
    private final Runnable pulse = new Runnable() {
        @Override public void run() {
            if (!canTouch(BridgeService.STATE) || !touch.pulse()) stopTouch();
            else postDelayed(this, TouchGesture.KEEPALIVE_MS);
        }
    };
    private final float density;
    private final ValueAnimator settle = new ValueAnimator();
    private float fraction;
    private boolean open, tracking, dragging, owned, flipped, offline, towardSettings, lifting;

    ClockDrawer(Context context, ScreenSlide page, StatusHudView hud) {
        super(context);
        this.hud = hud;
        this.page = page;
        density = getResources().getDisplayMetrics().density;
        setBackgroundColor(0xff070e1a);
        addView(page, -1, -1);
        scrim = new View(context);
        scrim.setBackgroundColor(0xff030915);
        scrim.setVisibility(INVISIBLE);
        addView(scrim, -1, -1);
        face = new View(context) {
            private final StandbyClock clock = new StandbyClock();
            private final Paint grip = new Paint(Paint.ANTI_ALIAS_FLAG);
            @Override protected void onDraw(Canvas canvas) {
                BridgeState state = BridgeService.STATE;
                clock.drawFace(canvas, getWidth(), getHeight(), state);
                float x = getWidth() / 2f, y = getHeight() - 12f * density;
                float r = 1.6f * density, half = 22f * density;
                grip.setColor(0xbbe1f5ff);
                canvas.drawRoundRect(x - half, y - r, x + half, y + r, r, r, grip);
            }
        };
        face.setVisibility(INVISIBLE);
        face.setOutlineProvider(ViewOutlineProvider.BOUNDS);
        face.setElevation(10f * density);
        addView(face, -1, -1);
        settle.setInterpolator(new DecelerateInterpolator(1.45f));
        settle.addUpdateListener(a -> render((float) a.getAnimatedValue()));
    }

    private void render(float t) {
        fraction = Math.max(0f, Math.min(1f, t));
        float depth = fraction * (2f - fraction);
        float scale = 1f - .075f * depth;
        float down = flipped ? -getHeight() : getHeight();
        page.setScaleX(scale);
        page.setScaleY(scale);
        page.setTranslationY(down * .035f * depth);
        scrim.setAlpha(.24f * depth);
        face.setTranslationY((towardSettings ? down : -down) * (1f - fraction));
        int visibility = fraction > 0f ? VISIBLE : INVISIBLE;
        scrim.setVisibility(visibility);
        face.setVisibility(visibility);
    }

    private void slideTo(boolean expanded) {
        settle.cancel();
        open = expanded;
        float target = open ? 1f : 0f;
        float remaining = Math.abs(fraction - target);
        if (remaining < .001f) {
            render(target);
        } else {
            settle.setFloatValues(fraction, target);
            settle.setDuration(105L + (long) (165f * remaining));
            settle.start();
        }
        if (!open) hud.invalidate();
        MainActivity.refreshHud();
    }

    // Called on the main activity's ticker. The open clock needs only a 1 Hz tick.
    boolean tick(boolean connected, boolean inverted) {
        if (touch.active() && !canTouch(BridgeService.STATE)) stopTouch();
        if (!connected && (open || page.busy() || fraction > 0 || settle.isRunning())) reset();
        if (inverted != flipped) {
            flipped = inverted;
            face.setRotation(flipped ? 180f : 0f);
            render(fraction);
        }
        if (fraction > 0f) face.invalidate();
        return open && fraction >= 1f;
    }

    boolean closeIfShown() {
        if (touch.active()) stopTouch();
        if (!open && !dragging && fraction == 0f) return false;
        tracking = dragging = false;
        if (lifting) {
            lifting = false;
            page.lift.settle(false);
            return true;
        }
        if (open && !settle.isRunning()) towardSettings = false;
        slideTo(false);
        return true;
    }

    void reset() {
        stopTouch();
        settle.cancel();
        open = tracking = dragging = towardSettings = lifting = false;
        page.reset();
        render(0f);
        hud.invalidate();
    }

    @Override protected void onSizeChanged(int w, int h, int oldW, int oldH) {
        super.onSizeChanged(w, h, oldW, oldH);
        stopTouch();
        render(fraction);
    }

    @Override public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (!hasFocus) stopTouch();
    }

    @Override protected void onDetachedFromWindow() {
        stopTouch();
        super.onDetachedFromWindow();
    }

    private boolean canTouch(BridgeState state) {
        org.json.JSONObject options = state.desktopOptions;
        return touchSession != 0 && state.desktopTouchSession == touchSession
                && state.desktopTouchEnabled && state.clientConnected && state.screenMirror
                && state.virtualDesktop && state.desktopActive && !state.desktopFailed
                && state.desktopRequest == null && (options == null || !options.optBoolean("busy"))
                && state.upsideDown == flipped && !open && fraction == 0 && !settle.isRunning()
                && (!page.busy() || lifting) && !page.lift.waiting() && hud.canPullClock()
                && getWidth() > 0 && getHeight() > 0 && isShown() && hasWindowFocus()
                && ScreenMirror.INSTANCE.hasFrame() && !ScreenMirror.INSTANCE.stale();
    }

    private void stopTouch() {
        removeCallbacks(pulse);
        if (touch.paired() && lifting) {
            lifting = false;
            page.lift.settle(false);
        }
        touch.cancel();
        touchSession = 0;
        if (edgeDown != null) {
            edgeDown.recycle();
            edgeDown = null;
        }
    }

    private boolean desktopEvent(MotionEvent e, int action, float x, float y) {
        if (action == MotionEvent.ACTION_CANCEL || e.getPointerCount() > 2
                || !canTouch(BridgeService.STATE)) {
            stopTouch();
            return true;
        }
        if (e.getPointerCount() == 2) {
            float x2 = flipped ? getWidth() - e.getX(1) : e.getX(1);
            float y2 = flipped ? getHeight() - e.getY(1) : e.getY(1);
            float cx = (x + x2) * .5f, cy = (y + y2) * .5f;
            if (action == MotionEvent.ACTION_POINTER_DOWN) {
                removeCallbacks(pulse);
                touch.pair();
                pull.beginPair(cx, cy, getWidth(), getHeight(), density);
            } else if (touch.paired()) {
                if (pull.move(cx, cy) && pull.action() == ClockPull.STATUS) {
                    lifting = true;
                    page.lift.drag(ClockPull.STATUS, pull.slideProgress());
                }
                if (action == MotionEvent.ACTION_POINTER_UP) {
                    release();
                    // Keep ownership of the remaining finger through its final UP.
                    stopTouch();
                }
            } else stopTouch();
            return true;
        }
        if (touch.paired()) {
            stopTouch();
        } else if (action == MotionEvent.ACTION_MOVE || action == MotionEvent.ACTION_UP) {
            if (touch.move(x, y)) {
                if (edgeDown != null && action == MotionEvent.ACTION_MOVE) {
                    super.dispatchTouchEvent(edgeDown);
                    owned = false;
                    super.dispatchTouchEvent(e);
                }
                stopTouch();
            } else if (action == MotionEvent.ACTION_UP) {
                touch.finish();
                stopTouch();
            } else if (!touch.active()) stopTouch();
        }
        return true;
    }

    private void release() {
        BridgeState s = BridgeService.STATE;
        int action = pull.action();
        if (lifting) {
            lifting = false;
            page.lift.settle(pull.commit());
            return;
        }
        if (action == ClockPull.CLOCK) {
            if (!offline) slideTo(pull.commit() ? !open : open);
            return;
        }
        if (!pull.commit() || s.uiHidden || s.toastOverlay) return;
        if (action == ClockPull.SETTINGS) {
            hud.openQuickSettings(offline ? null : () -> {
                if (BridgeService.STATE.clientConnected && !BridgeService.STATE.uiHidden) {
                    towardSettings = true;
                    slideTo(true);
                }
            });
            if (!offline) {
                towardSettings = true;
                slideTo(false);
            }
        } else if (s.clientConnected && !open) {
            if (s.screenMirror && (action == ClockPull.LEFT || action == ClockPull.RIGHT)) {
                page.change(!s.virtualDesktop, action == ClockPull.LEFT ? -1 : 1);
            }
        }
    }

    @Override public boolean dispatchTouchEvent(MotionEvent e) {
        int action = e.getActionMasked();
        float x = flipped ? getWidth() - e.getX() : e.getX();
        float y = flipped ? getHeight() - e.getY() : e.getY();
        if (action == MotionEvent.ACTION_DOWN) {
            stopTouch();
            BridgeState state = BridgeService.STATE;
            boolean waiting = page.lift.waiting();
            if (waiting) page.lift.reset();
            lifting = false;
            offline = !state.clientConnected;
            owned = open || settle.isRunning() || fraction > 0 || page.busy();
            dragging = false;
            tracking = !settle.isRunning() && !page.busy() && (open || hud.canPullClock());
            if (tracking && !owned && !waiting && state.virtualDesktop && state.desktopTouchEnabled) {
                touchSession = state.desktopTouchSession;
                if (canTouch(state)) {
                    tracking = false;
                    owned = true;
                    int delay = touch.begin(x, y, getWidth(), getHeight(), density);
                    if (touch.edge()) edgeDown = MotionEvent.obtain(e);
                    postDelayed(pulse, delay);
                    return true;
                }
                touchSession = 0;
            }
            if (tracking) {
                towardSettings = false;
                pull.begin(x, y, getWidth(), getHeight(), density, open || offline,
                        state.screenMirror, state.lastDesktop);
            }
        } else if (touch.active()) {
            return desktopEvent(e, action, x, y);
        } else if (tracking) {
            if (action == MotionEvent.ACTION_CANCEL || e.getPointerCount() != 1
                    || offline == BridgeService.STATE.clientConnected || (!owned && !hud.canPullClock())) {
                tracking = false;
                if (dragging) {
                    dragging = false;
                    if (lifting) {
                        lifting = false;
                        page.lift.settle(false);
                    } else if (!offline) slideTo(open && BridgeService.STATE.clientConnected);
                }
            } else if (action == MotionEvent.ACTION_MOVE || action == MotionEvent.ACTION_UP) {
                if (pull.move(x, y)) {
                    if (!owned) {
                        // Cancel the original tap/long press before taking over the drag.
                        MotionEvent cancel = MotionEvent.obtain(e);
                        cancel.setAction(MotionEvent.ACTION_CANCEL);
                        super.dispatchTouchEvent(cancel);
                        cancel.recycle();
                        owned = true;
                    }
                    if (!dragging && open) hud.invalidate();
                    if (!dragging && !offline) {
                        lifting = pull.action() == ClockPull.MIRROR || pull.action() == ClockPull.EXTEND_UP
                                || pull.action() == ClockPull.STATUS;
                    }
                    dragging = true;
                    if (lifting) page.lift.drag(pull.action(), pull.slideProgress());
                    if (!offline && pull.action() == ClockPull.CLOCK) render(pull.progress());
                }
                if (action == MotionEvent.ACTION_UP) {
                    tracking = false;
                    if (dragging) release();
                    dragging = false;
                }
            }
        }
        return owned || super.dispatchTouchEvent(e);
    }
}
