package com.lx04.pcbridge;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.drawable.ColorDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;

public class MainActivity extends Activity {
    private static volatile MainActivity foreground;
    private StatusHudView hud;
    private ClockDrawer drawer;
    private boolean appliedUpsideDown;
    private int appliedSysRotation = Integer.MIN_VALUE;
    private boolean appliedLightTheme;
    private boolean allowLeave;
    /** 只弹一次录音授权：拒绝后不再循环请求。 */
    private boolean permissionAsked;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            // 串行处理后台线程的刷新请求，避免恢复前台后同时跑多个定时器。
            handler.removeCallbacks(this);
            if (foreground != MainActivity.this) return;
            long delay = 250;
            if (hud != null) {
                boolean want = BridgeService.STATE.upsideDown;
                if (want != appliedUpsideDown) {
                    applyDisplayRotation(want);
                }
                int rot = BridgeService.STATE.sysRotation;
                if (rot != appliedSysRotation) {
                    applySysRotation(rot);
                }
                boolean light = BridgeService.STATE.lightTheme;
                if (light != appliedLightTheme) {
                    applyChromeColors(light);
                }
                boolean covered = drawer.tick(BridgeService.STATE.clientConnected, want);
                if (!BridgeService.STATE.clientConnected || covered) {
                    // 断开时总是显示时钟。对齐下一整秒，不受已保存的镜像模式影响。
                    delay = 1000L - System.currentTimeMillis() % 1000L;
                } else if (BridgeService.STATE.avcPlaying && !BridgeService.STATE.toastOverlay) {
                    // Only poll for settings changes, disconnects and stalled playback.
                    delay = 200;
                } else if (BridgeService.STATE.screenMirror || BridgeService.STATE.toastOverlay) {
                    delay = 16;
                } else if (BridgeService.STATE.recording) {
                    delay = 50;
                } else if (BridgeService.STATE.hasPcStats()) {
                    delay = 120;
                }
                if (!covered && hud.isShown()) {
                    hud.invalidate();
                }
            }
            handler.postDelayed(this, delay);
        }
    };

    static void refreshHud() {
        MainActivity activity = foreground;
        if (activity == null) {
            return;
        }
        // The tick coalesces concurrent requests on the main thread.
        activity.handler.post(activity.tick);
    }

    static void revealScreen(android.content.Context context) {
        MainActivity activity = foreground;
        if (activity == null) {
            BridgeService.showUi(context);
            return;
        }
        activity.handler.post(() -> {
            if (activity != foreground || activity.hud == null) return;
            activity.drawer.reset();
            activity.hud.closePanels();
            activity.handler.post(activity.tick);
        });
    }

    static void applySysRotation() {
        MainActivity activity = foreground;
        if (activity == null) {
            return;
        }
        activity.handler.post(() -> activity.applySysRotation(BridgeService.STATE.sysRotation));
    }

    static void hideUi() {
        MainActivity activity = foreground;
        if (activity == null) {
            return;
        }
        activity.handler.post(activity::leaveToBackground);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                | WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED);
        BridgeService.STATE.apkVersion = AppVersion.read(this);
        ClockWallpaper.prepare(getResources());
        hud = new StatusHudView(this);
        hud.setListener(new StatusHudView.Listener() {
            @Override
            public void onMicMuteTap() {
                BridgeService.toggleMicMute();
            }

            @Override
            public void onSpkMuteTap() {
                BridgeService.toggleSpkMute();
            }

            @Override
            public void onResetStyleTap() {
                BridgeService.resetHudStyle(MainActivity.this);
            }

            @Override
            public void onHudStyleChanged() {
                BridgeService.persistHudStyle(MainActivity.this);
            }

            @Override
            public void onPointer(float x, float y, String act) {
                BridgeService.sendPointer(x, y, act);
            }

            @Override
            public void onToastAction(String id, String label) {
                BridgeService.sendToastAction(id, label);
            }

            @Override
            public void onToastDismiss() {
                BridgeService.sendToastDismiss();
            }
        });
        android.widget.FrameLayout layers = new android.widget.FrameLayout(this);
        android.view.SurfaceView video = new android.view.SurfaceView(this);
        video.getHolder().addCallback(AvcVideo.INSTANCE);
        layers.addView(video, -1, -1);
        layers.addView(hud, -1, -1);
        drawer = new ClockDrawer(this, new ScreenSlide(this, layers, video, hud), hud);
        setContentView(drawer);
        BridgeService.STATE.upsideDown = DisplayPrefs.isUpsideDown(this);
        BridgeService.STATE.lightTheme = DisplayPrefs.isLightTheme(this);
        BridgeService.STATE.sysRotation = DisplayPrefs.sysRotation(this);
        if (BridgeService.STATE.uiHidden || DisplayPrefs.isUiHidden(this)) {
            BridgeService.STATE.uiHidden = false;
            DisplayPrefs.setUiHidden(this, false);
            BridgeService.STATE.flushStatus = true;
        }
        // Reopening the Activity must not replace a live extended view with the saved mode.
        synchronized (BridgeService.STATE) {
            if (!BridgeService.STATE.desktopActive) {
                BridgeService.STATE.screenMirror = DisplayPrefs.isScreenMirror(this);
            }
        }
        BridgeService.STATE.autoHideMute = DisplayPrefs.isAutoHideMute(this);
        BridgeService.STATE.playMeter = DisplayPrefs.playMeter(this);
        BridgeService.STATE.bootStart = DisplayPrefs.isBootStart(this);
        BridgeService.loadClockPrefs(this);
        DisplayPrefs.loadHudStyle(this, BridgeService.STATE.hudStyle);
        HudBackground.INSTANCE.init(this);
        applyDisplayRotation(BridgeService.STATE.upsideDown);
        applySysRotation(BridgeService.STATE.sysRotation);
        applyChromeColors(BridgeService.STATE.lightTheme);
        hideSystemUi();
        ensurePermissionAndStart();
    }

    @Override
    protected void onResume() {
        super.onResume();
        foreground = this;
        hideSystemUi();
        handler.post(tick);
    }

    @Override
    protected void onPause() {
        handler.removeCallbacks(tick);
        if (drawer != null) drawer.reset();
        if (foreground == this) {
            foreground = null;
        }
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            hideSystemUi();
        }
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        hideSystemUi();
        if (hud != null) {
            hud.requestLayout();
            hud.invalidate();
        }
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event.getKeyCode() == KeyEvent.KEYCODE_BACK) {
            if (event.getAction() == KeyEvent.ACTION_UP && event.getRepeatCount() == 0
                    && !event.isCanceled()) {
                consumeSystemExit();
            }
            return true;
        }
        return super.dispatchKeyEvent(event);
    }

    @Override
    public void onBackPressed() {
        consumeSystemExit();
    }

    @Override
    public boolean moveTaskToBack(boolean nonRoot) {
        if (allowLeave) {
            return super.moveTaskToBack(nonRoot);
        }
        consumeSystemExit();
        return true;
    }

    @Override
    public void finish() {
        if (allowLeave) {
            super.finish();
            return;
        }
        consumeSystemExit();
    }

    private void leaveToBackground() {
        allowLeave = true;
        finish();
    }

    private void consumeSystemExit() {
        if (drawer != null && drawer.closeIfShown()) return;
        if (hud != null) {
            hud.handleBack();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        if (requestCode != 11) {
            return;
        }
        // 不能再无条件 ensurePermissionAndStart()：用户点"拒绝"（或"不再询问"时
        // 系统立刻回调 denied）会形成"回调→再请求"的死循环，授权页反复抢屏。
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            BridgeService.STATE.permissionDenied = false;
        } else {
            BridgeService.STATE.permissionDenied = true;
            BridgeService.STATE.headline = "未授权麦克风";
            BridgeService.STATE.detail = "电脑声音仍可播放；要麦克风请到系统设置里授权";
        }
        BridgeService.STATE.flushStatus = true;
        startBridgeService();
    }

    private void ensurePermissionAndStart() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            BridgeService.STATE.permissionDenied = true;
            BridgeService.STATE.headline = "需要麦克风权限";
            BridgeService.STATE.detail = "请授权录音；拒绝也不影响电脑声音播放";
            if (!permissionAsked) {
                permissionAsked = true;
                requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 11);
            }
            // 无论授权与否都启动服务：播放与 HUD 不依赖录音权限。
            startBridgeService();
            return;
        }
        BridgeService.STATE.permissionDenied = false;
        startBridgeService();
    }

    private void startBridgeService() {
        try {
            startForegroundService(new Intent(this, BridgeService.class));
        } catch (Exception ignored) {
        }
    }

    private void applyDisplayRotation(boolean upsideDown) {
        appliedUpsideDown = upsideDown;
        hud.post(() -> {
            hud.setPivotX(hud.getWidth() / 2f);
            hud.setPivotY(hud.getHeight() / 2f);
            hud.setRotation(upsideDown ? 180f : 0f);
            AvcVideo.INSTANCE.updateRotation();
        });
    }

    private static final int[] SYS_ORIENTATIONS = {
            ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE,
            ActivityInfo.SCREEN_ORIENTATION_PORTRAIT,
            ActivityInfo.SCREEN_ORIENTATION_REVERSE_LANDSCAPE,
            ActivityInfo.SCREEN_ORIENTATION_REVERSE_PORTRAIT
    };

    private void applySysRotation(int rotation) {
        rotation = DisplayPrefs.clampRotation(rotation);
        appliedSysRotation = rotation;
        setRequestedOrientation(SYS_ORIENTATIONS[rotation]);
    }

    private void applyChromeColors(boolean lightTheme) {
        appliedLightTheme = lightTheme;
        int color = StatusHudView.windowColor(lightTheme);
        getWindow().setBackgroundDrawable(new ColorDrawable(color));
        getWindow().setStatusBarColor(color);
        getWindow().setNavigationBarColor(color);
    }

    private void hideSystemUi() {
        View decor = getWindow().getDecorView();
        decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
    }
}
