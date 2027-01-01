"""Exercise the actual StandbyClock on a local JVM. Android and intents are fakes."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PKG = 'com.lx04.pcbridge'
SOURCE = ROOT / 'app/src/main/java' / PKG.replace('.', '/') / 'StandbyClock.java'


STUBS = {
    'android.os.SystemClock': '''
public class SystemClock {
    public static long now = 10_000;
    public static long elapsedRealtime() { return now; }
    public static long uptimeMillis() { return now; }
}''',
    'android.os.Looper': '''
public class Looper {
    public static Looper getMainLooper(){ return new Looper(); }
}''',
    'android.os.Handler': '''
import java.util.*;
public class Handler {
    public static final Map<Runnable,Long> queue = new LinkedHashMap<>();
    public Handler(Looper looper) {}
    public Handler() {}
    public boolean postDelayed(Runnable r, long delay){
        queue.put(r, SystemClock.now + delay);
        return true;
    }
    public void removeCallbacks(Runnable r) { queue.remove(r); }
    public static void flush(Collection<Runnable> pending) {
        for (Runnable r : new ArrayList<>(pending)) {
            Long due = queue.get(r);
            if (due != null && due <= SystemClock.now) {
                queue.remove(r);
                r.run();
            }
        }
    }
}''',
    'android.net.Uri': '''
public class Uri {
    public final String base;
    public String key, value;
    private Uri(String s){ base = s; }
    public static Uri parse(String s){ return new Uri(s); }
    public Uri buildUpon() {return this;}
    public Uri appendQueryParameter(String k,String v){ key=k; value=v; return this; }
    public Uri build(){return this;}
}''',
    'android.content.Intent': '''
import android.net.Uri;
public class Intent {
    public static final String ACTION_VIEW = "android.intent.action.VIEW";
    public static final int FLAG_ACTIVITY_NEW_TASK = 0x10000000;
    public String action, pkg;
    public Uri uri;
    public Intent(String action, Uri uri){this.action=action; this.uri=uri;}
    public Intent setPackage(String name){pkg=name; return this;}
    public Intent addFlags(int flags){return this;}
}''',
    'android.content.Context': '''
public class Context {
    public static final String ACTIVITY_SERVICE="activity";
    public Object getSystemService(String key){return new android.app.ActivityManager();}
    public Context getApplicationContext(){return this;}
    public void startActivity(Intent i){throw new AssertionError("unexpected context");}
}''',
    'android.app.ActivityManager': '''
public class ActivityManager {
    public static int moved;
    public static class RecentTaskInfo {public int id=7;}
    public static class AppTask {
        public RecentTaskInfo getTaskInfo(){return new RecentTaskInfo();}
        public void moveToFront(){moved++;}
    }
    public java.util.List<AppTask> getAppTasks(){
        return java.util.Collections.singletonList(new AppTask());
    }
}''',
    'android.widget.Toast': '''
public class Toast {
    public static final int LENGTH_LONG=1, LENGTH_SHORT=0;
    public static int shown, duration;
    public static Toast makeText(android.content.Context c, String s, int n){
        duration=n;
        return new Toast();
    }
    public void show(){shown++;}
}''',
    'android.graphics.RectF': '''
public class RectF {
    public float left, top, right, bottom;
    public void set(float l,float t,float r,float b){ left=l; top=t; right=r; bottom=b; }
    public void setEmpty(){set(0,0,0,0);}
    public boolean contains(float x,float y){return left<=x && x<right && top<=y && y<bottom;}
}''',
    'android.graphics.Shader': 'public class Shader {public enum TileMode {CLAMP}}',
    'android.graphics.LinearGradient': '''
public class LinearGradient extends Shader {
    public LinearGradient(float a,float b,float c,float d,int[] colors,float[] p,TileMode t){}
}''',
    'android.graphics.Typeface': '''
public class Typeface {
    public static final int NORMAL = 0;
    public static final Typeface DEFAULT = new Typeface();
    public static Typeface create(String s, int weight){return DEFAULT;}
}''',
    'android.graphics.Paint': '''
public class Paint {
    public static final int ANTI_ALIAS_FLAG=1;
    public enum Align {LEFT,CENTER}
    public enum Style {STROKE,FILL}
    public enum Cap {ROUND}
    public Paint(int flags){}
    public void setShader(Shader s){}
    public void setColor(int n){}
    public void setTextAlign(Align a){}
    public void setTypeface(Typeface t){}
    public void setTextSize(float size){}
    public void setLetterSpacing(float size){}
    public float measureText(String s){return s.length()*24f;}
    public void setStyle(Style s){}
    public void setStrokeWidth(float width){}
    public void setStrokeCap(Cap c){}
    public float ascent(){return -12;}
    public float descent(){return 4;}
}''',
    'android.graphics.Canvas': '''
public class Canvas {
    public String button;
    public int backgrounds, seconds, labels, controls, depth;
    public float offset, dateY, digitsY, secondsY;
    public void save(){depth++;}
    public void restore(){depth--; offset=0;}
    public void translate(float x,float y){offset+=y;}
    public void scale(float x,float y){}
    public void drawPaint(Paint p){backgrounds++;}
    public void drawCircle(float x,float y,float radius,Paint p){
        if(radius<=4){seconds++; secondsY=y+offset;}
    }
    public void drawText(String s,float x,float y,Paint p){
        labels++;
        if(labels==1){digitsY=y+offset;assert s.matches("[0-9]{2}:[0-9]{2}");}
        if(labels==2){dateY=y+offset;assert s.contains("月") && s.contains("星期");}
        if(labels==3){secondsY=y+offset;assert s.matches("[0-9]{2}");}
        if(y>=379 && y<=451) button=s;
    }
    public void drawRoundRect(float l,float t,float r,float b,float x,float y,Paint p){controls++;}
    public void drawArc(float l,float t,float r,float b,float angle,float sweep,boolean useCenter,Paint p){
        if (t>379) controls++;
        else {seconds++;assert sweep>=0 && sweep<360;}
    }
    public void drawLine(float x,float y,float u,float v,Paint p){controls++;}
}''',
    PKG + '.ClockCheck': '''
import android.app.ActivityManager;
import android.os.Handler;
import android.os.SystemClock;
import android.graphics.Canvas;
import android.content.Context;
import android.content.Intent;
import android.widget.Toast;
import java.util.ArrayList;

class ClockWallpaper {
    static void draw(Canvas c, int w, int h){assert w==800 && h==480; c.backgrounds++;}
}
class BridgeState {
    boolean clientConnected, wifiPairing, uiHidden, lightTheme;
    String wifiPairCode="", wifiIp="";
}
class BridgeService {
    static final BridgeState STATE = new BridgeState();
    static void showUi(Context c) {ActivityManager.moved++;}
}
class MainActivity extends Context {
    static int refreshes;
    static void refreshHud(){refreshes++;}
    boolean reject;
    int attempts, sent;
    public int getTaskId(){return 7;}
    public boolean isFinishing(){return false;}
    public boolean isDestroyed(){return false;}
    public boolean hasWindowFocus(){return false;}
    public void startActivity(Intent i){
        assert Intent.ACTION_VIEW.equals(i.action);
        assert "com.xiaomi.micolauncher".equals(i.pkg);
        assert "mico://homepage/nlp_request".equals(i.uri.base);
        assert "query".equals(i.uri.key) && "打开我的电脑".equals(i.uri.value);
        attempts++;
        if(reject) throw new IllegalStateException("mock launcher unavailable");
        sent++;
    }
}
public class ClockCheck {
    static final MainActivity app = new MainActivity();
    static final BridgeState state = BridgeService.STATE;
    static StandbyClock clock = new StandbyClock();
    static String draw(){
        Canvas canvas = new Canvas();
        clock.draw(canvas,800,480,state);
        return canvas.button;
    }
    static void tap(){
        draw();
        clock.down(400,415);
        clock.up(app,400,415);
    }
    static void face(){
        Canvas canvas = new Canvas();
        clock.drawFace(canvas,800,480,state);
        assert canvas.backgrounds==1 && canvas.depth==0;
        assert canvas.labels==3 && canvas.controls==0 && canvas.button==null;
        assert canvas.dateY==221 && canvas.digitsY==168;
        assert canvas.seconds==1 && canvas.secondsY>193 && canvas.secondsY<229;
    }
    public static void main(String[] args){
        assert "启动电脑".equals(draw());
        clock.down(400,415);
        face();
        draw();
        clock.up(app,400,415);
        face();
        clock.down(400,415);
        clock.up(app,400,415);
        assert app.attempts==0 : "hidden power button accepted a tap or an earlier press";
        state.wifiPairing=true;
        state.wifiPairCode="123456";
        state.lightTheme=true;
        face();
        assert draw().contains("123456") : "offline pairing code disappeared";
        state.wifiPairing=state.lightTheme=false;
        state.clientConnected=true;
        face();
        tap();
        state.clientConnected=false;
        state.wifiPairing=true;
        tap();
        state.wifiPairing=false;
        state.uiHidden=true;
        tap();
        state.uiHidden=false;
        draw();
        clock.down(400,415);
        state.clientConnected=true;
        clock.up(app,400,415);
        state.clientConnected=false;
        clock.down(400,415);
        clock.move(540,415);
        clock.up(app,400,415);
        clock.down(400,415);
        clock.cancel();
        clock.up(app,400,415);
        clock.down(400,320);
        clock.up(app,400,320);
        assert app.attempts==0 : "hidden, connected, pairing, cancelled or missed tap";

        app.reject=true;
        tap();
        assert app.attempts==1 && app.sent==0 : "invalid taps started a cooldown";
        assert Toast.shown==1 && Toast.duration==Toast.LENGTH_SHORT;
        assert "启动电脑".equals(draw()) && Handler.queue.isEmpty();
        app.reject=false;
        tap();
        assert app.attempts==2 && app.sent==1 : "failure blocked immediate retry";
        face();
        assert "已请求 · 2 秒".equals(draw());
        ArrayList<Runnable> first = new ArrayList<>(Handler.queue.keySet());
        assert first.size()==2 && Handler.queue.get(first.get(0))==SystemClock.now+2000;
        assert Handler.queue.get(first.get(1))==SystemClock.now+4000;
        SystemClock.now+=100;
        tap();
        clock = new StandbyClock();
        SystemClock.now+=1899;
        tap();
        assert "已请求 · 1 秒".equals(draw());
        assert app.attempts==2 && app.sent==1 : "rapid taps sent multiple requests";
        SystemClock.now++;
        face();
        assert "重试开机".equals(draw());
        tap();
        assert app.attempts==3 && app.sent==2 : "manual retry blocked at 2 seconds";

        // A stalled UI thread can deliver the first callback late, after the second tap.
        SystemClock.now+=2000;
        Handler.flush(first);
        assert ActivityManager.moved==0 && MainActivity.refreshes==0 : "stale callback fired";
        Handler.flush(Handler.queue.keySet());
        assert ActivityManager.moved==1 && MainActivity.refreshes==1 : "missing HUD refresh";
        assert app.attempts==3 && app.sent==2 : "callback auto-retried a power command";
        assert "重试开机".equals(draw());
        SystemClock.now+=1999;
        Handler.flush(Handler.queue.keySet());
        assert MainActivity.refreshes==1 : "label expired before 3999 ms";
        assert "重试开机".equals(draw());
        // Changing the label must not consume an in-progress tap.
        clock.down(400,415);
        SystemClock.now++;
        Handler.flush(Handler.queue.keySet());
        assert MainActivity.refreshes==2 && ActivityManager.moved==1 : "label refresh at 4000 ms";
        assert "启动电脑".equals(draw());
        assert Handler.queue.isEmpty() && app.sent==2;
        clock.up(app,400,415);
        assert app.sent==3 : "text transition blocked a manual tap";
        state.clientConnected=true;
        clock.connected();
        state.clientConnected=false;
        assert "启动电脑".equals(draw()) : "old label persisted after a connection";
        SystemClock.now+=4000;
        Handler.flush(Handler.queue.keySet());
        assert MainActivity.refreshes==2 && ActivityManager.moved==1 : "connected callback fired";
        for (int i=0; i<3; i++){
            tap();
            assert app.sent==4+i;
            state.uiHidden=i==0;
            state.wifiPairing=i==1;
            state.clientConnected=i==2;
            SystemClock.now+=4000;
            Handler.flush(Handler.queue.keySet());
            assert MainActivity.refreshes==2 && ActivityManager.moved==1 : "blocked state stole focus";
            state.uiHidden=state.wifiPairing=state.clientConnected=false;
        }
        System.out.println("PASS: face-only layout and input, command, guards, short Toast, 1999/2000 ms, stale callbacks, "
            + "HUD refresh, 3999/4000 ms retry label, reconnect reset, manual retry only");
    }
}''',
}


def tool(name):

    return shutil.which(name) or name


def main():
    with tempfile.TemporaryDirectory(prefix='standby-clock-') as tmp:
        sources = [SOURCE]
        for key, body in STUBS.items():
            package, cls = key.rsplit('.', 1)
            path = Path(tmp) / (cls + '.java')
            path.write_text('package ' + package + ';\n' + body, encoding='utf-8')
            sources.append(path)
        subprocess.run([tool('javac'), '--release', '8', '-encoding', 'UTF-8', '-d', tmp,
                        *map(str, sources)], check=True)
        subprocess.run([tool('java'), '-ea', '-cp', tmp, PKG + '.ClockCheck'], check=True)


if __name__ == '__main__':
    main()
