"""Run the real single-contact and two-finger gesture logic on a local JVM."""
from pathlib import Path
import shutil
import subprocess
import tempfile


PKG = "com.lx04.pcbridge"
SRC = Path(__file__).resolve().parents[1] / "app/src/main/java" / PKG.replace(".", "/")
CHECK = r"""
package com.lx04.pcbridge;

public final class TouchGestureCheck {
    private static String sent = "", reject = "";
    private static float lastX, lastY;
    private static TouchGesture gesture = new TouchGesture((act, x, y) -> {
        assert x >= 0 && x <= 1 && y >= 0 && y <= 1;
        lastX = x;
        lastY = y;
        sent += " " + act;
        return !act.equals(reject);
    });

    private static int press(float x, float y) {
        sent = "";
        return gesture.begin(x, y, 800, 480, 1.5f);
    }

    private static void check(String expected) {
        assert sent.trim().equals(expected) : sent;
        assert !gesture.active() && !gesture.pulse();
    }

    private static void pair(int x, int y, int dx, int dy, int expected) {
        press(x,y);
        gesture.pair();
        assert gesture.paired() && !gesture.pulse();
        ClockPull pull = new ClockPull();
        pull.beginPair(x,y,800,480,1.5f);
        boolean handled = pull.move(x+dx,y+dy);
        assert handled == (expected != ClockPull.NONE) && pull.commit() == handled;
        assert pull.action() == expected;
        if (expected == ClockPull.STATUS) {
            assert pull.slideProgress() == dy/480f;
            assert pull.move(x,y) && !pull.commit();
        }
        gesture.finish();
        check("");
    }

    public static void main(String[] args) {
        int guard = press(400,240);
        gesture.finish();
        check("down up");
        assert lastX == .5f && lastY == .5f;
        assert guard > 0 && guard < 150;

        press(120,190);
        gesture.move(400,240);
        assert sent.isEmpty() && gesture.pulse();
        assert gesture.pulse() && TouchGesture.KEEPALIVE_MS == 200;
        gesture.move(100,120);
        gesture.finish();
        check("down move move move up");
        assert lastX == .125f && lastY == .25f;

        press(100,120);
        gesture.move(-20,900);
        gesture.finish();
        check("down move up");
        assert lastX == 0 && lastY == 1;

        assert press(773,230) > guard && gesture.edge();
        assert !gesture.move(769,230);
        assert gesture.move(704,237);
        gesture.finish();
        check("");
        press(799,0);
        gesture.finish();
        check("down up");
        press(790,110);
        assert gesture.pulse();
        assert !gesture.move(440,110);
        gesture.finish();
        check("down move up");

        press(200,100);
        gesture.cancel();
        check("");
        press(200,100);
        assert gesture.pulse();
        gesture.pair();
        assert !gesture.pulse();
        gesture.finish();
        check("down cancel");
        press(200,100);
        assert gesture.pulse();
        gesture.cancel();
        gesture.cancel();
        check("down cancel");

        reject = "down";
        press(200,100);
        assert !gesture.pulse();
        gesture.finish();
        check("down");
        reject = "move";
        press(200,100);
        assert gesture.pulse() && !gesture.pulse();
        gesture.finish();
        check("down move cancel");
        reject = "";

        pair(400,200,-100,25,ClockPull.LEFT);
        pair(770,200,-100,10,ClockPull.LEFT);
        pair(400,200,100,12,ClockPull.RIGHT);
        pair(400,200,14,100,ClockPull.STATUS);
        pair(400,200,0,-100,ClockPull.NONE);
        pair(400,200,2,4,ClockPull.NONE);
        System.out.println("PASS: touch tap, drag, hold, cancel, transport loss, right edge, pair navigation");
    }
}
"""


def main():
    with tempfile.TemporaryDirectory(prefix="lx04-touch-") as tmp:
        test = Path(tmp) / "TouchGestureCheck.java"
        test.write_text(CHECK, encoding="utf-8")
        subprocess.run([shutil.which("javac") or "javac", "--release", "8", "-encoding", "UTF-8",
                        "-d", tmp, str(SRC / "TouchGesture.java"), str(SRC / "ClockPull.java"),
                        str(test)], check=True)
        subprocess.run([shutil.which("java") or "java", "-ea", "-cp", tmp,
                        PKG + ".TouchGestureCheck"], check=True)


if __name__ == "__main__":
    main()
