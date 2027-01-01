"""Run the real clock gesture logic on a local JVM without a speaker."""
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PKG = 'com.lx04.pcbridge'
SOURCE = ROOT / 'app/src/main/java' / PKG.replace('.', '/') / 'ClockPull.java'

CHECK = r'''
package com.lx04.pcbridge;

import static com.lx04.pcbridge.ClockPull.*;

public final class ClockPullCheck {
    private static final ClockPull pull = new ClockPull();

    private static void start(float x, float y, boolean open) {
        start(x, y, open, false);
    }

    private static void start(float x, float y, boolean open, boolean video) {
        start(x, y, open, video, false);
    }

    private static void start(float x, float y, boolean open, boolean video, boolean resumeExtended) {
        pull.begin(x, y, 800, 480, 1.5f, open, video, resumeExtended);
        assert pull.action() == NONE && !pull.commit() && pull.slideProgress() == 0f
                && pull.progress() == (open ? 1f : 0f)
                : "stale drag";
    }

    private static void swipe(float x, float y, float dx, float dy, boolean open) {
        start(x, y, open);
        assert pull.move(x + dx, y + dy) && pull.commit() : "missed swipe at " + x + "," + y;
        assert pull.action() == CLOCK;
        assert pull.progress() > 0f && pull.progress() < 1f : "short drag should track finger";
        assert pull.move(x, y) && !pull.commit() : "drag back should cancel";
        assert pull.progress() == (open ? 1f : 0f) : "drag back should reach origin";
    }

    private static void gesture(boolean open, boolean video, int dx, int dy, int expected) {
        start(400, 240, open, video);
        float rest = open ? 1f : 0f;
        boolean claimed = pull.move(400 + dx, 240 + dy);
        assert pull.action() == expected && claimed == (expected != NONE) : "wrong gesture " + expected;
        assert pull.commit() == claimed : "commit " + expected;
        assert (pull.progress() != rest) == (expected == CLOCK) : "unexpected depth";
        boolean slides = expected == STATUS || expected == MIRROR || expected == EXTEND_UP;
        float slide = slides ? Math.abs(dy) / 480f : 0f;
        assert pull.slideProgress() == slide : "unexpected page translation";
        pull.move(400, 240);
        assert !pull.commit() && pull.progress() == rest && pull.slideProgress() == 0f : "failed to cancel";
    }

    private static void directions() {
        for (boolean video : new boolean[]{false, true}) {
            for (int sign : new int[]{-1, 1}) {
                gesture(false, video, sign * 42, 32, video ? STATUS : CLOCK);
                gesture(false, video, sign * 42, -32, video ? NONE : MIRROR);
                gesture(true, video, sign * 42, 32, SETTINGS);
                gesture(true, video, sign * 42, -32, CLOCK);
                gesture(true, video, sign * 85, 9, NONE);
                gesture(false, video, sign * 85, 9, video ? (sign < 0 ? LEFT : RIGHT) : NONE);

                start(780, 240, false, video);
                assert !pull.move(700, 240 + sign * 30) && pull.action() == NONE : "menu priority";
                assert !pull.move(690, 240 + sign * 160) && !pull.commit() : "menu stolen";
            }
            start(780, 240, false, video);
            assert pull.move(780, 300) && pull.commit();
            assert pull.action() == (video ? STATUS : CLOCK);
            start(400, 30, false, video);
            assert pull.move(400, 8) == !video && pull.commit() == !video;
            assert pull.action() == (video ? NONE : MIRROR);
            start(400, 450, true, video);
            assert pull.move(400, 472) && pull.commit() && pull.action() == SETTINGS;
        }

        start(400, 240, false, true);
        assert pull.move(459, 240) && !pull.commit() && pull.progress() == 0f : "short horizontal";
        assert pull.move(461, 265) && pull.commit() && pull.action() == RIGHT;
        assert pull.move(464, 272) && !pull.commit() : "lost horizontal dominance";
        assert pull.move(300, 240) && !pull.commit() : "crossed starting point";
        start(400, 240, false, true);
        assert pull.move(464, 272) && pull.action() == STATUS && pull.commit() : "diagonal priority";
    }

    private static void pageDirections(boolean video, boolean resumeExtended) {
        int sign = video ? 1 : -1;
        int next = video ? STATUS : (resumeExtended ? EXTEND_UP : MIRROR);
        for (float y : new float[]{48f, 95f, 96f, 96.1f, 97f, 240f, 420f}) {
            for (int dx : new int[]{-42, 0, 42}) {
                int dy = dx == 0 ? 45 : 32;
                start(400, y, false, video, resumeExtended);
                if (video) {
                    assert !pull.move(400 + dx, y - dy) && pull.action() == NONE;
                    assert !pull.commit() && pull.progress() == 0f && pull.slideProgress() == 0f;
                    assert !pull.move(400, y + dy) && !pull.commit() : "rejected swipe revived";
                } else {
                    assert pull.move(400 + dx, y + dy) && pull.action() == CLOCK && pull.commit();
                    assert pull.progress() > 0f && pull.slideProgress() == 0f : "clock must not move pages";
                    assert pull.move(400, y) && !pull.commit() && pull.progress() == 0f;
                }
                start(400, y, false, video, resumeExtended);
                assert pull.move(400 + dx, y + sign * dy) && pull.commit();
                assert pull.action() == next : "wrong direction at " + y;
                assert pull.progress() == 0f : "unexpected clock";
                assert Math.abs(pull.slideProgress() - dy / 480f) < 1e-6f;
                assert pull.move(400, y) && !pull.commit() && pull.progress() == 0f : "cancel return";
                assert pull.slideProgress() == 0f;
            }
        }
        for (int dir : new int[]{-1, 1}) {
            start(400, 92, false, video, resumeExtended);
            assert pull.move(400 + dir * 75, 106) == video && pull.commit() == video;
            assert pull.action() == (video ? (dir < 0 ? LEFT : RIGHT) : NONE) : "top horizontal";
        }
        start(780, 72, false, video, resumeExtended);
        assert !pull.move(700, 95) && pull.action() == NONE : "top menu";
        start(400, 450, false, video, resumeExtended);
        assert pull.move(400, video ? 472 : 390) && pull.commit() && pull.action() == next;
        start(400, 45, true, video, resumeExtended);
        assert pull.move(400, 100) && pull.action() == SETTINGS && pull.slideProgress() == 0f;
        pull.begin(300, 120, 1000, 600, 1.5f, false, video, resumeExtended);
        assert pull.move(300, 165) && pull.action() == (video ? STATUS : CLOCK);
        pull.begin(300, 121, 1000, 600, 1.5f, false, video, resumeExtended);
        assert pull.move(300, 121 + sign * 45) && pull.action() == next : "scaled return";
        assert pull.slideProgress() == 45 / 600f;
    }

    private static void pageSlide() {
        for (int next : new int[]{MIRROR, EXTEND_UP, STATUS}) {
            int sign = next == STATUS ? 1 : -1;
            start(400, 240, false, next == STATUS, next == EXTEND_UP);
            assert pull.move(442, 240 + sign * 32) && pull.commit() : "short diagonal";
            assert pull.slideProgress() == 32 / 480f : "diagonal bonus changed translation";
            assert pull.move(400, 240 + sign * 32) && !pull.commit() : "vertical threshold";
            assert pull.slideProgress() == 32 / 480f : "horizontal movement shifted page";
            for (int d : new int[]{120, 240, 480, 540, 90, 4, 0, -60, 120}) {
                assert pull.move(400, 240 + sign * d);
                assert pull.action() == next : "changed page direction";
                assert pull.progress() == 0f : "page drag moved the clock";
                assert pull.slideProgress() == Math.min(480, Math.max(0, d)) / 480f
                        : "page did not track vertical movement at " + d;
                assert pull.commit() == (d >= 36) : "reverse or resume at " + d;
            }
        }
        pull.begin(300, 450, 1000, 600, 1.5f, false, false, false);
        assert pull.move(300, 300) && pull.slideProgress() == .25f : "actual height";
        pull.begin(0, 0, 0, 0, 1.5f, false, false, false);
        assert pull.slideProgress() == 0f : "unmeasured page";
    }

    public static void main(String[] args) {
        for (boolean open : new boolean[]{false, true}) {
            int sign = open ? -1 : 1;
            for (int x : new int[]{8, 400, 792}) {
                for (int y : new int[]{48, 240, 432}) {
                    swipe(x, y, 0, sign * 45, open);
                }
            }
            swipe(400, 96, 42, sign * 32, open);
            swipe(400, 96, -42, sign * 32, open);
            swipe(400, open ? 30 : 450, 0, sign * 22, open);

            start(400, 240, open);
            assert !pull.move(406, 240 + sign * 6) && !pull.commit() : "tap jitter";
            assert !pull.move(500, 240 + sign * 8) && !pull.commit() : "horizontal swipe";
            start(400, 240, open);
            assert pull.move(400, 240 - sign * 60) && pull.commit();
            assert pull.action() == (open ? SETTINGS : MIRROR);

            start(400, open ? 450 : 30, open);
            float last = pull.progress();
            for (int dy = 15; dy <= 420; dy += 15) {
                assert pull.move(400, (open ? 450 : 30) + sign * dy);
                float current = pull.progress();
                assert current >= 0 && current <= 1 && sign * (current - last) >= 0 : "depth";
                last = current;
            }
            assert last == (open ? 0f : 1f) && pull.commit() : "full drag";
        }

        start(780, 120, false);
        assert !pull.move(700, 150) && !pull.commit() : "right-edge menu";
        assert !pull.move(695, 290) && !pull.commit() : "do not steal the menu mid-swipe";
        swipe(780, 85, -8, 45, false);
        directions();
        pageDirections(false, false);
        pageDirections(true, false);
        pageDirections(true, true);
        pageDirections(false, true);
        pageSlide();
        System.out.println("PASS: clock anywhere, settings, resume source on up, video down, horizontal, undo, menu, depth, page slide");
    }
}
'''


def main():
    with tempfile.TemporaryDirectory(prefix='clock-pull-') as tmp:
        check = Path(tmp) / 'ClockPullCheck.java'
        check.write_text(CHECK, encoding='utf-8')
        subprocess.run([shutil.which('javac') or 'javac', '--release', '8',
                        '-encoding', 'UTF-8', '-d', tmp, str(SOURCE), str(check)], check=True)
        subprocess.run([shutil.which('java') or 'java', '-ea', '-cp', tmp,
                        PKG + '.ClockPullCheck'], check=True)


if __name__ == '__main__':
    main()
