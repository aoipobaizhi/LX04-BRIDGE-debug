package com.lx04.pcbridge;

import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.os.SystemClock;
import android.view.MotionEvent;
import android.view.VelocityTracker;
import android.view.ViewConfiguration;

final class AppMenu {
    private static final int PAGE_HUD = 0;
    private static final int PAGE_SETTINGS = 1;
    private static final int PAGE_BG = 2;
    private static final int PAGE_DESKTOP = 3;
    private final RectF[] desktopButtons = {new RectF(), new RectF(), new RectF(),
            new RectF(), new RectF(), new RectF(), new RectF()};
    private final String[] desktopValues = new String[7];
    private static final String[] QUICK_SIZES = {"800×480", "1000×600", "1440×900"};
    private static final String[] QUICK_NAMES = {"原生大字", "更多空间", "可调缩放"};

    private final StatusHudView view;
    private final int touchSlop;
    private final int minFling;
    private final Paint scrim = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint panel = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint card = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint dim = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path chevron = new Path();
    private final RectF drawerRect = new RectF();
    private final RectF settingsRow = new RectF();
    private final RectF hudRow = new RectF();
    private final RectF mirrorRow = new RectF();
    private final RectF desktopRow = new RectF();
    private final RectF closeDesktopRect = new RectF();
    private final RectF desktopTouchRect = new RectF();
    private final RectF touchTrack = new RectF();
    private final RectF backRect = new RectF();
    private final SettingsPane settings = new SettingsPane();
    private Runnable settingsBack;
    private boolean settingsMoved;
    private SettingsPane.Action settingsPress = SettingsPane.Action.NONE;
    private final RectF settingsPanel = new RectF();
    private final RectF[] slotRects = new RectF[] {
            new RectF(), new RectF(), new RectF(), new RectF()
    };
    private final RectF opacityTrack = new RectF();
    private final RectF opacityKnob = new RectF();
    private final Paint dash = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final DashPathEffect dashEffect = new DashPathEffect(new float[] {8f, 6f}, 0);

    private int page = PAGE_HUD;
    private float offset;
    private float target;
    private float drawerW;
    private float downX;
    private float downY;
    private float downOffset;
    private boolean tracking;
    private boolean dragging;
    private boolean animating;
    private boolean light;
    private boolean pageCapture;
    private boolean slidingOpacity;
    private boolean longFired;
    private int pressSlot = -1;
    private long lastAnimMs;
    private long lastOpenMs;
    private final int maxFling;
    private VelocityTracker velocity;

    AppMenu(StatusHudView view) {
        this.view = view;
        ViewConfiguration vc = ViewConfiguration.get(view.getContext());
        touchSlop = vc.getScaledTouchSlop();
        minFling = vc.getScaledMinimumFlingVelocity();
        maxFling = vc.getScaledMaximumFlingVelocity();
        text.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        dim.setTypeface(Typeface.create("sans-serif", Typeface.NORMAL));
        stroke.setStyle(Paint.Style.STROKE);
        stroke.setStrokeCap(Paint.Cap.ROUND);
        stroke.setStrokeJoin(Paint.Join.ROUND);
        dash.setStyle(Paint.Style.STROKE);
        dash.setPathEffect(dashEffect);
    }

    private final Runnable longDelete = new Runnable() {
        @Override
        public void run() {
            if (pressSlot >= 0) {
                BridgeService.deleteHudBg(view.getContext(), pressSlot);
                pressSlot = -1;
                longFired = true;
                view.invalidate();
            }
        }
    };

    boolean blocksHud() {
        return page != PAGE_HUD || dragging || offset > 1f || target > 1f;
    }

    boolean settingsVisible() {
        return page == PAGE_SETTINGS || page == PAGE_BG;
    }

    void close() {
        settingsBack = null;
        page = PAGE_HUD;
        tracking = false;
        dragging = false;
        pageCapture = false;
        slidingOpacity = false;
        pressSlot = -1;
        view.removeCallbacks(longDelete);
        recycleVelocity();
        animateTo(0);
        view.invalidate();
    }

    void handleBack() {
        if (dragging || tracking) {
            return;
        }
        if (page == PAGE_DESKTOP) {
            close();
            return;
        }
        if (page == PAGE_BG) {
            page = PAGE_SETTINGS;
            view.invalidate();
            return;
        }
        if (page == PAGE_SETTINGS) {
            exitSettings();
            return;
        }
        boolean open = offset > 1f || target > 1f;
        if (open) {
            if (SystemClock.uptimeMillis() - lastOpenMs < 500) {
                return;
            }
            animateTo(0);
            view.invalidate();
            return;
        }
        openDrawer();
    }

    private void openDrawer() {
        int w = view.getWidth();
        if (w <= 0) {
            w = 1;
        }
        drawerW = drawerWidth(w);
        animateTo(drawerW);
        view.invalidate();
    }

    boolean advance() {
        boolean more = false;
        if (animating) {
            long now = SystemClock.uptimeMillis();
            float dt = Math.min(0.05f, (now - lastAnimMs) / 1000f);
            lastAnimMs = now;
            float diff = target - offset;
            if (Math.abs(diff) < 1.5f) {
                offset = target;
                animating = false;
            } else {
                float step = Math.max(dp(420), Math.abs(diff) * 8f) * dt;
                offset += Math.signum(diff) * Math.min(Math.abs(diff), step);
                more = true;
            }
        }
        return more;
    }

    void draw(Canvas canvas, int w, int h, boolean lightTheme) {
        light = lightTheme;
        drawerW = Math.min(dp(208), w * 0.4f);
        if (page == PAGE_DESKTOP && !BridgeService.STATE.virtualDesktop) page = PAGE_HUD;
        if (page == PAGE_DESKTOP) {
            drawDesktop(canvas, w, h);
        } else if (page == PAGE_BG) {
            drawBgSettings(canvas, w, h);
        } else if (page == PAGE_SETTINGS) {
            settings.draw(canvas, w, h, lightTheme);
        }
        float shown = Math.max(0f, Math.min(drawerW, offset));
        if (shown < 0.5f) {
            return;
        }
        float t = shown / drawerW;
        scrim.setColor(((int) (0x88 * t) << 24));
        canvas.drawRect(0, 0, w, h, scrim);
        drawerRect.set(w - shown, 0, w, h);
        applyPanelColor();
        canvas.drawRoundRect(drawerRect, dp(18), dp(18), panel);
        canvas.drawRect(w - dp(18), 0, w, h, panel);

        float pad = dp(16);
        text.setTextSize(dp(18));
        text.setColor(colText());
        canvas.drawText("菜单", drawerRect.left + pad, dp(36), text);

        settingsRow.set(drawerRect.left + dp(10), dp(56), drawerRect.right - dp(10), dp(108));
        card.setColor(colCard());
        canvas.drawRoundRect(settingsRow, dp(12), dp(12), card);
        text.setTextSize(dp(16));
        canvas.drawText("系统设置", settingsRow.left + dp(14), settingsRow.top + dp(32), text);
        dim.setColor(colDim());
        dim.setTextSize(dp(11));
        canvas.drawText(BridgeService.STATE.desktopActive ? "关闭扩展屏 / 外观 / 时间" : "外观 / 时间 / 自启 / 背景",
                settingsRow.left + dp(14), settingsRow.top + dp(46), dim);
        drawChevron(canvas, settingsRow.right - dp(18), settingsRow.centerY(), dp(8), colDim(), false);

        boolean mirroring = BridgeService.STATE.screenMirror;
        boolean extended = BridgeService.STATE.virtualDesktop;
        float l = drawerRect.left + dp(10), r = drawerRect.right - dp(10);
        hudRow.set(l, dp(115), r, dp(169));
        mirrorRow.set(l, dp(175), r, dp(229));
        desktopRow.set(l, dp(235), r, dp(289));
        drawModeRow(canvas, hudRow, "状态监视", "电脑硬件与读写速度", !mirroring);
        drawModeRow(canvas, mirrorRow, "屏幕镜像", "同步现有显示器", mirroring && !extended);
        String desktopHint = BridgeService.STATE.desktopActive ? "已保留 · 点按返回" : "独立虚拟屏 · 放置窗口";
        drawModeRow(canvas, desktopRow, "扩展桌面",
                extended ? "触控 / 分辨率 / 缩放" : desktopHint, extended);
        if (extended) drawChevron(canvas, r - dp(18), desktopRow.centerY(), dp(7), colText(), false);

        String ver = formatVersion(BridgeService.STATE.apkVersion);
        dim.setColor(colDim());
        dim.setTextSize(dp(11));
        float vw = dim.measureText(ver);
        canvas.drawText(ver, drawerRect.centerX() - vw / 2f, h - dp(18), dim);
    }

    private void drawCloseDesktop(Canvas c, RectF rect, float right, float top) {
        rect.set(right - dp(112), top, right, top + dp(46));
        card.setColor(light ? 0xFFFFE2E2 : 0xFF482635);
        c.drawRoundRect(rect, dp(11), dp(11), card);
        text.setColor(light ? 0xFFA32137 : 0xFFFFABB5);
        text.setTextSize(dp(15));
        centerText(c, "关闭扩展屏", rect.centerX(), rect.centerY() + dp(5), text);
    }

    private boolean tappedDesktop(RectF rect, float x, float y) {
        return BridgeService.STATE.desktopActive && rect.contains(downX, downY)
                && rect.contains(x, y) && Math.abs(x - downX) <= touchSlop
                && Math.abs(y - downY) <= touchSlop;
    }

    private void drawDesktop(Canvas c, int w, int h) {
        BridgeState s = BridgeService.STATE;
        org.json.JSONObject cfg = s.desktopOptions;
        float left = dp(24), right = w - left;
        int accent = light ? 0xFF006D55 : 0xFF53E3AC;
        c.drawColor(light ? 0xFFF7F8FB : 0xFF10192B);
        backRect.set(dp(6), dp(4), dp(98), dp(56));
        drawChevron(c, dp(28), dp(30), dp(7), colText(), true);
        text.setColor(colText());
        text.setTextSize(dp(16));
        c.drawText("返回", dp(42), dp(36), text);
        text.setTextSize(dp(19));
        c.drawText("扩展屏设置", dp(105), dp(37), text);
        drawCloseDesktop(c, closeDesktopRect, right, dp(6));
        desktopTouchRect.set(right - dp(270), dp(6), right - dp(124), dp(52));
        card.setColor(colCard());
        c.drawRoundRect(desktopTouchRect, dp(11), dp(11), card);
        text.setColor(colText());
        text.setTextSize(dp(14));
        String touchLabel = s.desktopTouchEnabled && s.desktopTouchSession == 0
                ? "触控待连接" : "桌面触控";
        c.drawText(touchLabel, desktopTouchRect.left + dp(11), dp(34), text);
        touchTrack.set(desktopTouchRect);
        touchTrack.right -= dp(11);
        HudSwitch.draw(c, touchTrack, s.desktopTouchEnabled, light, dp(1), card, text);
        java.util.Arrays.fill(desktopValues, "");
        dim.setTextSize(dp(13));
        dim.setColor(colDim());
        if (cfg == null) {
            centerText(c, s.mirrorTitle.isEmpty() ? "正在获取 Windows 显示设置…" : s.mirrorTitle,
                       w / 2f, h / 2f, dim);
            return;
        }
        String size = cfg.optString("size");
        org.json.JSONArray sizes = cfg.optJSONArray("sizes");
        org.json.JSONArray scales = cfg.optJSONArray("scales");
        float tile = (right - left - dp(16)) / 3;
        for (int i = 0; i < QUICK_SIZES.length; i++) {
            float x = left + i * (tile + dp(8));
            RectF r = desktopButtons[i];
            r.set(x, dp(57), x + tile, dp(116));
            boolean selected = QUICK_SIZES[i].equals(size);
            boolean available = indexOf(sizes, QUICK_SIZES[i]) >= 0;
            if (available) desktopValues[i] = QUICK_SIZES[i];
            card.setColor(selected ? (light ? 0xFFD7F6E7 : 0xFF163E38) : colCard());
            c.drawRoundRect(r, dp(12), dp(12), card);
            if (selected) {
                stroke.setColor(accent);
                stroke.setStrokeWidth(dp(1.3f));
                c.drawRoundRect(r, dp(12), dp(12), stroke);
            }
            text.setTextSize(dp(16));
            text.setColor(selected ? accent : (available ? colText() : colDim()));
            centerText(c, QUICK_NAMES[i], r.centerX(), r.top + dp(24), text);
            dim.setColor(selected ? accent : colDim());
            centerText(c, available ? QUICK_SIZES[i] : "此电脑不支持", r.centerX(), r.top + dp(46), dim);
        }
        drawDesktopRow(c, left, right, dp(130), "分辨率", sizes, size, 3);
        drawDesktopRow(c, left, right, dp(194), "文字和应用缩放", scales, cfg.optString("scale"), 5);
        String hint = cfg.optString("note", "");
        if (s.desktopRequest != null || cfg.optBoolean("busy")) hint = "正在应用…";
        else if (hint.isEmpty()) {
            if (scales == null || scales.length() == 0) hint = "请在 Windows 显示设置中检查自定义缩放。";
            else if (scales.length() == 1) hint = "此分辨率只支持 100%。想调整比例，请选「可调缩放」。";
            else hint = "切换分辨率时默认使用最大缩放，调整后自动保存。";
        }
        dim.setColor(colDim());
        centerText(c, hint, w / 2f, dp(285), dim);
    }

    private static int indexOf(org.json.JSONArray values, String value) {
        if (values != null) for (int i = 0; i < values.length(); i++) {
            if (value.equals(values.optString(i))) return i;
        }
        return -1;
    }

    private void drawDesktopRow(Canvas c, float left, float right, float y, String title,
                                org.json.JSONArray values, String value, int id) {
        card.setColor(colCard());
        c.drawRoundRect(left, y, right, y + dp(56), dp(12), dp(12), card);
        text.setColor(colText());
        text.setTextSize(dp(16));
        c.drawText(title, left + dp(15), y + dp(34), text);
        text.setTextSize(dp(20));
        centerText(c, value.isEmpty() ? "系统管理" : value, right - dp(133), y + dp(35), text);
        int pos = indexOf(values, value);
        for (int i = 0; i < 2; i++) {
            int n = pos + (i == 0 ? -1 : 1);
            RectF b = desktopButtons[id+i];
            float x = right - dp(i == 0 ? 230 : 36);
            b.set(x - dp(32), y, x + dp(32), y + dp(56));
            boolean ok = pos >= 0 && n >= 0 && n < values.length();
            if (ok) desktopValues[id+i] = values.optString(n);
            card.setColor(ok ? (light ? 0xFFD5E2F0 : 0xFF2A3D5E) : (light ? 0xFFDEE5EF : 0xFF202D44));
            c.drawCircle(x, b.centerY(), dp(19), card);
            drawChevron(c, x, b.centerY(), dp(6), ok ? colText() : colDim(), i == 0);
        }
    }

    private static void centerText(Canvas c, String label, float x, float baseline, Paint paint) {
        c.drawText(label, x - paint.measureText(label) * .5f, baseline, paint);
    }

    private void tapDesktop(float x, float y) {
        BridgeState s = BridgeService.STATE;
        org.json.JSONObject cfg = s.desktopOptions;
        if (!s.desktopActive || cfg == null || cfg.optBoolean("busy")) return;
        long now = SystemClock.elapsedRealtime();
        org.json.JSONObject last = s.desktopRequest;
        if (last != null && now - last.optLong("id") < 4000) return;
        for (int i = 0; i < desktopButtons.length; i++) {
            if (!desktopButtons[i].contains(x, y) || desktopValues[i] == null || desktopValues[i].isEmpty()) continue;
            try {
                synchronized (s) {
                    if (!s.desktopActive || s.desktopOptions != cfg) return;
                    s.desktopRequest = new org.json.JSONObject().put("id", now)
                            .put("field", i < 5 ? "size" : "scale").put("value", desktopValues[i]);
                    s.flushStatus = true;
                }
                view.invalidate();
            } catch (org.json.JSONException ignored) {}
            return;
        }
    }

    private void exitSettings() {
        Runnable back = settingsBack;
        settingsBack = null;
        page = PAGE_HUD;
        view.invalidate();
        if (back != null) back.run();
    }

    private void tapSettings(float x, float y) {
        BridgeState s = BridgeService.STATE;
        android.content.Context ctx = view.getContext();
        switch (settings.tap(x, y, settingsPress)) {
            case BACK: exitSettings(); break;
            case THEME: setLight(!light); break;
            case BACKGROUND: openBgSettings(); break;
            case OPEN_DESKTOP:
                if (s.clientConnected && !s.desktopActive) {
                    close();
                    BridgeService.setDisplayMode(ctx,true,true);
                }
                break;
            case CLOSE_DESKTOP:
                if (s.desktopActive) {
                    BridgeService.closeDesktop(ctx);
                    close();
                }
                break;
            case DATE: BridgeService.setClockDate(ctx, !s.clockDate); break;
            case HOUR: BridgeService.setClockHour(ctx, !s.clockHour); break;
            case MINUTE: BridgeService.setClockMinute(ctx, !s.clockMinute); break;
            case SECOND: BridgeService.setClockSecond(ctx, !s.clockSecond); break;
            case AUTO_HIDE: setAutoHideMute(!s.autoHideMute); break;
            case METER:
                s.playMeter = !s.playMeter;
                DisplayPrefs.setPlayMeter(ctx, s.playMeter);
                break;
            case WIFI: BridgeService.setWifiPairing(ctx, !BridgeService.isWifiPairing()); break;
            case START: setBootStart(!s.bootStart); break;
            case HIDE: BridgeService.setUiHidden(ctx, !s.uiHidden); break;
            default: break;
        }
        view.invalidate();
    }

    private void drawBgSettings(Canvas canvas, int w, int h) {
        scrim.setColor(0xCC000000);
        canvas.drawRect(0, 0, w, h, scrim);
        float p = dp(10);
        settingsPanel.set(p, p, w - p, h - p);
        applyPanelColor();
        canvas.drawRoundRect(settingsPanel, dp(16), dp(16), panel);

        backRect.set(settingsPanel.left, settingsPanel.top, settingsPanel.left + dp(88),
                settingsPanel.top + dp(48));
        text.setColor(colText());
        text.setTextSize(dp(16));
        drawChevron(canvas, backRect.left + dp(22), backRect.centerY(), dp(9), colText(), true);
        canvas.drawText("返回", backRect.left + dp(34), backRect.top + dp(32), text);

        String title = "监视页背景";
        text.setTextSize(dp(18));
        float tw = text.measureText(title);
        canvas.drawText(title, settingsPanel.centerX() - tw / 2f, settingsPanel.top + dp(32), text);

        dim.setColor(colDim());
        dim.setTextSize(dp(13));
        canvas.drawText("背景库", settingsPanel.left + dp(18), settingsPanel.top + dp(72), dim);

        float gap = dp(8);
        float inner = settingsPanel.width() - dp(36);
        float slotW = (inner - gap * 3) / 4f;
        float slotH = dp(68);
        float slotTop = settingsPanel.top + dp(84);
        int selected = HudBackground.INSTANCE.selected();
        String[] labels = new String[] {"默认", "背景 1", "背景 2", "背景 3"};
        for (int i = 0; i < 4; i++) {
            float left = settingsPanel.left + dp(18) + (slotW + gap) * i;
            slotRects[i].set(left, slotTop, left + slotW, slotTop + slotH);
            boolean sel = i == 0 ? selected == HudBackground.NONE : selected == i - 1;
            drawBgSlot(canvas, slotRects[i], i, labels[i], sel);
        }

        dim.setTextSize(dp(12));
        canvas.drawText("点选使用。长按已存背景可删除。",
                settingsPanel.left + dp(18), slotTop + slotH + dp(22), dim);
        canvas.drawText("图片从电脑上位机上传，最多 3 张。",
                settingsPanel.left + dp(18), slotTop + slotH + dp(40), dim);

        dim.setTextSize(dp(13));
        float opTop = slotTop + slotH + dp(62);
        canvas.drawText("元素不透明度", settingsPanel.left + dp(18), opTop, dim);
        int alpha = HudBackground.INSTANCE.alpha();
        String pct = alpha + "%";
        text.setTextSize(dp(14));
        text.setColor(colText());
        float pw = text.measureText(pct);
        canvas.drawText(pct, settingsPanel.right - dp(18) - pw, opTop, text);

        float trackH = dp(8);
        float trackTop = opTop + dp(16);
        opacityTrack.set(settingsPanel.left + dp(18), trackTop,
                settingsPanel.right - dp(18), trackTop + trackH);
        card.setColor(light ? 0xFFD5DDE8 : 0xFF1E2A44);
        canvas.drawRoundRect(opacityTrack, dp(4), dp(4), card);
        float t = (alpha - HudBackground.MIN_ALPHA)
                / (float) (HudBackground.MAX_ALPHA - HudBackground.MIN_ALPHA);
        float fillRight = opacityTrack.left + opacityTrack.width() * Math.max(0f, Math.min(1f, t));
        tmpFill(canvas, opacityTrack.left, opacityTrack.top, fillRight, opacityTrack.bottom, 0xFF3DDC97);
        float knob = dp(16);
        float kx = fillRight;
        opacityKnob.set(kx - knob / 2f, opacityTrack.centerY() - knob / 2f,
                kx + knob / 2f, opacityTrack.centerY() + knob / 2f);
        card.setColor(0xFF3DDC97);
        canvas.drawRoundRect(opacityKnob, knob / 2f, knob / 2f, card);

        dim.setTextSize(dp(12));
        dim.setColor(colDim());
        canvas.drawText("卡片和按钮变透明，背景图保持清晰。",
                settingsPanel.left + dp(18), opacityTrack.bottom + dp(26), dim);
    }

    private void tmpFill(Canvas canvas, float l, float t, float r, float b, int color) {
        if (r <= l) {
            return;
        }
        int prev = card.getColor();
        card.setColor(color);
        canvas.drawRoundRect(l, t, r, b, dp(4), dp(4), card);
        card.setColor(prev);
    }

    private void drawBgSlot(Canvas canvas, RectF rect, int index, String label, boolean selected) {
        boolean filled = index > 0 && HudBackground.INSTANCE.used(index - 1);
        if (selected) {
            card.setColor(light ? 0xFFD7F6E7 : 0xFF1C3A32);
            stroke.setStrokeWidth(dp(2));
            stroke.setColor(0xFF3DDC97);
        } else {
            card.setColor(colCard());
            stroke.setStrokeWidth(dp(1));
            stroke.setColor(light ? 0xFFD3DCE8 : 0xFF2A3A58);
        }
        canvas.drawRoundRect(rect, dp(10), dp(10), card);
        RectF inner = new RectF(rect.left + dp(6), rect.top + dp(6),
                rect.right - dp(6), rect.bottom - dp(22));
        if (index == 0) {
            card.setColor(light ? 0xFFF3F5F8 : 0xFF0B1220);
            canvas.drawRoundRect(inner, dp(6), dp(6), card);
        } else if (filled) {
            canvas.save();
            canvas.clipRect(inner);
            HudBackground.INSTANCE.drawThumbnail(canvas, index - 1, inner);
            canvas.restore();
        } else {
            dash.setStrokeWidth(dp(1.2f));
            dash.setColor(light ? 0xFFB7C4D6 : 0xFF3A4C6A);
            canvas.drawRoundRect(inner, dp(6), dp(6), dash);
            dim.setColor(colDim());
            dim.setTextSize(dp(11));
            String empty = "空";
            float ew = dim.measureText(empty);
            canvas.drawText(empty, inner.centerX() - ew / 2f, inner.centerY() + dp(4), dim);
        }
        canvas.drawRoundRect(rect, dp(10), dp(10), stroke);
        text.setTextSize(dp(11));
        text.setColor(selected ? 0xFF3DDC97 : colText());
        float lw = text.measureText(label);
        canvas.drawText(label, rect.centerX() - lw / 2f, rect.bottom - dp(7), text);
        text.setColor(colText());
    }

    private void drawChevron(Canvas canvas, float x, float y, float size, int color, boolean left) {
        chevron.reset();
        if (left) {
            chevron.moveTo(x + size * 0.35f, y - size);
            chevron.lineTo(x - size * 0.55f, y);
            chevron.lineTo(x + size * 0.35f, y + size);
        } else {
            chevron.moveTo(x - size * 0.35f, y - size);
            chevron.lineTo(x + size * 0.55f, y);
            chevron.lineTo(x - size * 0.35f, y + size);
        }
        stroke.setStyle(Paint.Style.STROKE);
        stroke.setStrokeWidth(dp(2.2f));
        stroke.setColor(color);
        canvas.drawPath(chevron, stroke);
    }

    boolean onDown(float x, float y, int w, MotionEvent event) {
        downX = x;
        downY = y;
        downOffset = offset;
        dragging = false;
        animating = false;
        pageCapture = false;
        slidingOpacity = false;
        longFired = false;
        pressSlot = -1;
        view.removeCallbacks(longDelete);
        obtainVelocity().addMovement(event);
        drawerW = drawerWidth(w);
        settingsMoved = false;
        settingsPress = page == PAGE_SETTINGS ? settings.actionAt(x, y) : SettingsPane.Action.NONE;
        if (page == PAGE_BG && hitOpacity(x, y)) {
            pageCapture = true;
            slidingOpacity = true;
            setOpacityFromX(x);
            tracking = true;
            return true;
        }
        if (page == PAGE_BG) {
            int slot = slotAt(x, y);
            if (slot >= 0 && HudBackground.INSTANCE.used(slot)) {
                pressSlot = slot;
                view.postDelayed(longDelete, 450);
            }
        }
        boolean edge = x >= w - edgeWidth(w);
        tracking = blocksHud() || edge;
        return tracking;
    }

    boolean onMove(float x, float y, int w, MotionEvent event) {
        if (pageCapture && slidingOpacity) {
            setOpacityFromX(x);
            return true;
        }
        if (!tracking && !blocksHud()) {
            return false;
        }
        obtainVelocity().addMovement(event);
        float dx = downX - x;
        float adx = Math.abs(dx);
        float ady = Math.abs(y - downY);
        if (page == PAGE_SETTINGS && offset <= 1f) {
            if (Math.max(adx, ady) > touchSlop) settingsMoved = true;
            return true;
        }
        if (!dragging) {
            if (adx < touchSlop && ady < touchSlop) {
                return pageCapture;
            }
            if (pressSlot >= 0) {
                view.removeCallbacks(longDelete);
                pressSlot = -1;
            }
            if (page != PAGE_HUD) {
                if (adx < ady || adx < touchSlop) {
                    return true;
                }
            } else if (adx < touchSlop || adx < ady) {
                return false;
            }
            dragging = true;
        }
        offset = clamp(downOffset + dx, 0, drawerWidth(w));
        view.invalidate();
        return true;
    }

    boolean onUp(float x, float y, int w, MotionEvent event) {
        view.removeCallbacks(longDelete);
        if (pageCapture) {
            pageCapture = false;
            slidingOpacity = false;
            recycleVelocity();
            tracking = false;
            dragging = false;
            return true;
        }
        if (!tracking && !blocksHud()) {
            recycleVelocity();
            return false;
        }
        obtainVelocity().addMovement(event);
        obtainVelocity().computeCurrentVelocity(1000, maxFling);
        float vx = obtainVelocity().getXVelocity();
        recycleVelocity();
        boolean wasDrag = dragging;
        dragging = false;
        tracking = false;
        if (wasDrag) {
            pressSlot = -1;
            snap(w, vx);
            return true;
        }
        if (offset > 1f) {
            if (settingsRow.contains(x, y)) {
                openSettings(null);
                return true;
            }
            if (hudRow.contains(x, y)) {
                setMirror(false);
                return true;
            }
            if (desktopRow.contains(x, y)) {
                if (BridgeService.STATE.virtualDesktop) page = PAGE_DESKTOP;
                else BridgeService.setDisplayMode(view.getContext(), true, true);
                animateTo(0);
                view.invalidate();
                return true;
            }
            if (mirrorRow.contains(x, y)) {
                setMirror(true);
                return true;
            }
            if (!drawerRect.contains(x, y)) {
                animateTo(0);
            } else {
                animateTo(drawerWidth(w));
            }
            view.invalidate();
            return true;
        }
        if (page == PAGE_DESKTOP) {
            if (backRect.contains(x, y)) close();
            else if (tappedDesktop(desktopTouchRect, x, y)) {
                BridgeState s = BridgeService.STATE;
                s.desktopTouchEnabled = !s.desktopTouchEnabled;
                DisplayPrefs.setDesktopTouchEnabled(view.getContext(), s.desktopTouchEnabled);
                s.flushStatus = true;
                view.invalidate();
            } else if (tappedDesktop(closeDesktopRect, x, y)) {
                BridgeService.closeDesktop(view.getContext());
                close();
            } else tapDesktop(x, y);
            return true;
        }
        if (page == PAGE_SETTINGS) {
            if (!settingsMoved && Math.abs(x-downX) <= touchSlop && Math.abs(y-downY) <= touchSlop)
                tapSettings(x,y);
            return true;
        }
        if (page == PAGE_BG) {
            if (longFired) {
                longFired = false;
                return true;
            }
            if (backRect.contains(x, y)) {
                page = PAGE_SETTINGS;
                view.invalidate();
                return true;
            }
            if (slotRects[0].contains(x, y)) {
                BridgeService.setHudBgSlot(view.getContext(), HudBackground.NONE);
                view.invalidate();
                return true;
            }
            int slot = slotAt(x, y);
            if (slot >= 0 && HudBackground.INSTANCE.used(slot)) {
                BridgeService.setHudBgSlot(view.getContext(), slot);
                view.invalidate();
            }
            return true;
        }
        return false;
    }

    void onCancel() {
        view.removeCallbacks(longDelete);
        pageCapture = false;
        slidingOpacity = false;
        pressSlot = -1;
        tracking = false;
        dragging = false;
        recycleVelocity();
        if (offset > 1f && offset < drawerW) {
            animateTo(offset >= drawerW * 0.4f ? drawerW : 0);
        }
        view.invalidate();
    }

    private void openBgSettings() {
        page = PAGE_BG;
        view.invalidate();
    }

    private boolean hitOpacity(float x, float y) {
        float pad = dp(14);
        return x >= opacityTrack.left - pad && x <= opacityTrack.right + pad
                && y >= opacityTrack.top - pad && y <= opacityTrack.bottom + pad;
    }

    private void setOpacityFromX(float x) {
        float t = (x - opacityTrack.left) / Math.max(1f, opacityTrack.width());
        if (t < 0f) {
            t = 0f;
        } else if (t > 1f) {
            t = 1f;
        }
        int alpha = Math.round(HudBackground.MIN_ALPHA
                + t * (HudBackground.MAX_ALPHA - HudBackground.MIN_ALPHA));
        BridgeService.setHudBgAlpha(view.getContext(), alpha);
        view.invalidate();
    }

    private int slotAt(float x, float y) {
        for (int i = 1; i < slotRects.length; i++) {
            if (slotRects[i].contains(x, y)) {
                return i - 1;
            }
        }
        return -1;
    }

    void openSettings(Runnable back) {
        settingsBack = back;
        settings.home();
        page = PAGE_SETTINGS;
        animating = false;
        offset = target = 0;
        view.invalidate();
    }

    private void setMirror(boolean on) {
        page = PAGE_HUD;
        BridgeService.setDisplayMode(view.getContext(), on, false);
        animateTo(0);
        view.invalidate();
    }

    private void drawModeRow(Canvas canvas, RectF rect, String title, String hint, boolean selected) {
        if (selected) {
            card.setColor(light ? 0xFFD7F6E7 : 0xFF1C3A32);
            stroke.setStyle(Paint.Style.STROKE);
            stroke.setStrokeWidth(dp(2));
            stroke.setColor(0xFF3DDC97);
            canvas.drawRoundRect(rect, dp(12), dp(12), card);
            canvas.drawRoundRect(rect, dp(12), dp(12), stroke);
        } else {
            card.setColor(colCard());
            canvas.drawRoundRect(rect, dp(12), dp(12), card);
        }
        text.setTextSize(dp(16));
        text.setColor(selected ? 0xFF3DDC97 : colText());
        canvas.drawText(title, rect.left + dp(14), rect.top + dp(23), text);
        dim.setColor(selected ? 0xFF3DDC97 : colDim());
        dim.setTextSize(dp(11));
        canvas.drawText(hint, rect.left + dp(14), rect.top + dp(42), dim);
        text.setColor(colText());
    }

    private void setLight(boolean wantLight) {
        BridgeService.setLightTheme(view.getContext(), wantLight);
        view.invalidate();
    }

    private void setAutoHideMute(boolean on) {
        BridgeService.setAutoHideMute(view.getContext(), on);
        view.onMuteAutoHideChanged();
        view.invalidate();
    }

    private void setBootStart(boolean on) {
        BridgeService.setBootStart(view.getContext(), on);
        view.invalidate();
    }

    private void snap(int w, float vx) {
        float width = drawerWidth(w);
        if (vx < -minFling) {
            animateTo(width);
        } else if (vx > minFling) {
            animateTo(0);
        } else {
            animateTo(offset >= width * 0.4f ? width : 0);
        }
        view.invalidate();
    }

    private void animateTo(float value) {
        target = value;
        lastAnimMs = SystemClock.uptimeMillis();
        if (value > 1f) {
            lastOpenMs = lastAnimMs;
        }
        animating = Math.abs(offset - target) > 1f;
        if (!animating) {
            offset = target;
        }
        view.postInvalidateOnAnimation();
    }

    private float drawerWidth(int w) {
        return Math.min(dp(208), w * 0.4f);
    }

    private float edgeWidth(int w) {
        return Math.max(dp(28), w * 0.12f);
    }

    private VelocityTracker obtainVelocity() {
        if (velocity == null) {
            velocity = VelocityTracker.obtain();
        }
        return velocity;
    }

    private void recycleVelocity() {
        if (velocity != null) {
            velocity.recycle();
            velocity = null;
        }
    }

    private void applyPanelColor() {
        panel.setColor(light ? 0xFFF7F8FB : 0xFF141C2E);
    }

    private int colText() {
        return light ? 0xFF1A2438 : 0xFFE8EEF8;
    }

    private int colDim() {
        return light ? 0xFF5A6B84 : 0xFF8FA0BE;
    }

    private int colCard() {
        return light ? 0xFFE8EEF5 : 0xFF1A2438;
    }

    private static float clamp(float value, float min, float max) {
        if (value < min) {
            return min;
        }
        if (value > max) {
            return max;
        }
        return value;
    }

    private static String formatVersion(String apkVersion) {
        if (apkVersion == null || apkVersion.isEmpty()) {
            return "v?";
        }
        return apkVersion.startsWith("v") || apkVersion.startsWith("V") ? apkVersion : "v" + apkVersion;
    }

    private float dp(float v) {
        return view.dp(v);
    }
}
