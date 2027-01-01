package com.lx04.pcbridge;

import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;

/** Four pages fit the entire LX04 screen, with no nested scrolling. */
final class SettingsPane {
    enum Action { NONE, BACK, THEME, BACKGROUND, CLOSE_DESKTOP, OPEN_DESKTOP,
        DATE, HOUR, MINUTE, SECOND, AUTO_HIDE, METER, WIFI, START, HIDE }
    private static final String[] NAV = {"显示", "时钟", "音频", "连接"};
    private static final String[] TITLES = {"显示与外观", "顶部时钟", "音频控件", "连接与启动"};
    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pen = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint label = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF box = new RectF();
    private final RectF[] targets = new RectF[Action.values().length];
    private final Action[] actions = Action.values();
    private final Typeface medium = Typeface.create("sans-serif-medium", Typeface.NORMAL);
    private float unit = 1, ox, oy;
    private int tab, drawnTab = -1;
    private boolean light;
    private int ink, sub, green, surface, selected, base;
    SettingsPane() {
        for (int i = 0; i < targets.length; i++) targets[i] = new RectF();
        pen.setStyle(Paint.Style.STROKE);
        pen.setStrokeCap(Paint.Cap.ROUND);
        pen.setStrokeJoin(Paint.Join.ROUND);
    }

    void home() {
        tab = 0;
        drawnTab = -1;
    }

    Action actionAt(float x, float y) {
        if (tab != drawnTab) return Action.NONE;
        x = (x - ox) / unit;
        y = (y - oy) / unit;
        for (Action a : actions) if (targets[a.ordinal()].contains(x, y)) return a;
        return Action.NONE;
    }

    Action tap(float x, float y, Action pressed) {
        if (tab != drawnTab) return Action.NONE;
        Action released = actionAt(x, y);
        if (released != pressed) return Action.NONE;
        x = (x - ox) / unit;
        y = (y - oy) / unit;
        if (x > 8 && x < 209 && y >= 94 && y < 430) {
            tab = Math.min(3, (int) ((y - 94) / 84));
        }
        return released;
    }

    private void rect(Canvas c, float x, float y, float w, float h, float radius, int color) {
        fill.setColor(color);
        c.drawRoundRect(x, y, x + w, y + h, radius, radius, fill);
    }

    private void type(Canvas c, String value, float x, float mid, float size, int color, boolean strong) {
        label.setColor(color);
        label.setTextSize(size);
        label.setTypeface(strong ? medium : Typeface.DEFAULT);
        c.drawText(value, x, mid - (label.ascent() + label.descent()) * .5f, label);
    }

    private void icon(Canvas c, int i, float x, float y, int color) {
        pen.setColor(color);
        pen.setStrokeWidth(2.8f);
        if (i == 0) {
            c.drawRoundRect(x-15,y-12,x+15,y+8,4,4,pen);
            c.drawLine(x,y+8,x,y+14,pen);
            c.drawLine(x-7,y+14,x+7,y+14,pen);
        } else if (i == 1) {
            c.drawCircle(x,y,14,pen);
            c.drawLine(x,y,x,y-8,pen);
            c.drawLine(x,y,x+6,y+4,pen);
        } else if (i == 2) {
            c.drawRoundRect(x-6,y-15,x+6,y+4,6,6,pen);
            c.drawArc(x-12,y-14,x+12,y+10,0,180,false,pen);
            c.drawLine(x,y+10,x,y+15,pen);
        } else {
            for (int r=10;r<=26;r+=8)
                c.drawArc(x-r,y+11-r,x+r,y+11+r,226,88,false,pen);
            fill.setColor(color);
            c.drawCircle(x,y+11,2.8f,fill);
        }
    }

    void draw(Canvas c, int w, int h, boolean isLight) {
        if (w <= 0 || h <= 0) return;
        light = isLight;
        ink = light ? 0xff182a41 : 0xfff0f5ff;
        sub = light ? 0xff52647e : 0xffb4c4dd;
        green = light ? 0xff00795e : 0xff70e7ba;
        surface = light ? 0xffffffff : 0xff223149;
        selected = light ? 0xffd0f1e7 : 0xff193f40;
        base = light ? 0xffedf2f8 : 0xff0e1728;
        c.drawColor(base);
        unit = Math.min(w / 800f, h / 480f);
        ox = (w - 800f * unit) / 2;
        oy = (h - 480f * unit) / 2;
        c.save();
        c.translate(ox,oy);
        c.scale(unit,unit);
        for (RectF target : targets) target.setEmpty();
        drawnTab = tab;
        rect(c,0,0,218,480,0,light ? 0xfff9fbff : 0xff142035);
        targets[Action.BACK.ordinal()].set(0,0,218,87);
        pen.setColor(ink);
        pen.setStrokeWidth(3.8f);
        c.drawLine(49,35,38,46,pen);
        c.drawLine(38,46,49,57,pen);
        type(c,"设置",74,46,32,ink,true);
        for (int i=0;i<NAV.length;i++) {
            float y = 136 + i*84;
            int tint = i==tab ? green : sub;
            if (i==tab) rect(c,14,y-36,190,72,20,selected);
            icon(c,i,53,y,tint);
            type(c,NAV[i],91,y,25,tint,true);
        }
        BridgeState s = BridgeService.STATE;
        type(c,TITLES[tab],248,47,30,ink,true);
        String status = s.clientConnected ? "电脑已连接" : "电脑未连接";
        fill.setColor(s.clientConnected ? green : sub);
        c.drawCircle(655,48,5,fill);
        type(c,status,671,47,19,sub,false);
        if (tab==0) {
            row(c,94,Action.THEME,"浅色模式","同步切换电脑端预览",light);
            row(c,218,Action.BACKGROUND,"监视页背景","背景图片与透明度",false);
            desktop(c,s);
        } else if (tab==1) {
            type(c,"选择监视页右上角显示的内容",249,109,21,sub,false);
            tile(c,246,150,"日期",Action.DATE,s.clockDate);
            tile(c,518,150,"小时",Action.HOUR,s.clockHour);
            tile(c,246,274,"分钟",Action.MINUTE,s.clockMinute);
            tile(c,518,274,"秒钟",Action.SECOND,s.clockSecond);
            type(c,"下拉时钟和待机时钟始终显示完整时间",249,427,19,sub,false);
        } else if (tab==2) {
            row(c,94,Action.AUTO_HIDE,"自动隐藏静音按钮","空闲时隐藏，轻点监视页唤出",s.autoHideMute);
            row(c,218,Action.METER,"扬声器电平条","显示电脑传来的声音强度",s.playMeter);
            int mask = s.audioControls & 3;
            String title = !s.clientConnected ? "等待电脑连接" : mask==0 ? "音频通路已关闭"
                    : mask==1 ? "仅麦克风开启" : mask==2 ? "仅扬声器开启" : "麦克风和扬声器已开启";
            type(c,title,256,378,23,green,true);
            type(c,"在电脑端选择通路，滑动时不会唤出按钮",256,419,19,sub,false);
        } else {
            String ip = BridgeService.wifiIp();
            boolean pairing = BridgeService.isWifiPairing();
            String hint = pairing ? (ip.isEmpty() ? "请先连接无线网络" : ip+"  ·  配对码 "+BridgeService.wifiPairCode())
                    : s.wifiPaired ? (ip.isEmpty() ? "已配对" : "已配对  ·  "+ip) : "开启后在电脑端输入配对码";
            row(c,94,Action.WIFI,"Wi-Fi 配对",hint,pairing);
            row(c,218,Action.START,"开机自启","音箱启动时自动打开 LX04",s.bootStart);
            row(c,342,Action.HIDE,"后台运行","返回小爱桌面，保留电脑连接",s.uiHidden);
        }
        c.restore();
    }

    private void toggle(Canvas c, float right, float y, boolean on) {
        box.set(right-68,y-21,right,y+21);
        HudSwitch.draw(c,box,on,light,1.4f,fill,label);
    }

    private void row(Canvas c,int y,Action a,String title,String hint,boolean checked) {
        targets[a.ordinal()].set(246,y,774,y+108);
        rect(c,246,y,528,108,21,surface);
        type(c,title,270,y+35,25,ink,true);
        type(c,hint,270,y+76,19,sub,false);
        if (a==Action.BACKGROUND) {
            pen.setColor(sub);
            pen.setStrokeWidth(3.2f);
            c.drawLine(727,y+44,737,y+54,pen);
            c.drawLine(737,y+54,727,y+64,pen);
        } else toggle(c,746,y+54,checked);
    }

    private void tile(Canvas c,int x,int y,String title,Action a,boolean checked) {
        targets[a.ordinal()].set(x,y,x+256,y+108);
        rect(c,x,y,256,108,21,surface);
        type(c,title,x+24,y+54,25,ink,true);
        toggle(c,x+230,y+54,checked);
    }

    private void desktop(Canvas c,BridgeState s) {
        boolean active = s.desktopActive;
        rect(c,246,342,528,108,21,surface);
        type(c,"Windows 扩展屏",270,377,25,ink,true);
        type(c,!s.clientConnected ? "连接电脑后可用" : active ?
                (s.virtualDesktop ? "正在显示扩展桌面" : "已保留，切换时可继续用") : "镜像页左右滑动即可进入",270,418,19,sub,false);
        if (!s.clientConnected) return;
        int bg = active ? (light ? 0xffffe4e7 : 0xff502e40) : selected;
        int fg = active ? (light ? 0xffa3203b : 0xffffb2c1) : green;
        targets[(active?Action.CLOSE_DESKTOP:Action.OPEN_DESKTOP).ordinal()].set(580,353,762,439);
        rect(c,592,365,158,62,18,bg);
        type(c,active ? "关闭扩展屏" : "打开扩展屏",616,396,22,fg,true);
    }
}
