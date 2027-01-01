package com.lx04.pcbridge;

/** One contact goes to Windows. A second contact claims the rest of the gesture locally. */
final class TouchGesture {
    interface Sender {
        boolean send(String action, float x, float y);
    }

    private static final int IDLE = 0, PENDING = 1, CONTACT = 2, PAIR = 3;
    static final int KEEPALIVE_MS = 200;
    private final Sender sender;
    private int phase, width, height;
    private float startX, startY, x, y, slop;
    private boolean edge;

    TouchGesture(Sender sender) {
        this.sender = sender;
    }

    boolean active() { return phase != IDLE; }
    boolean paired() { return phase == PAIR; }
    boolean edge() { return edge; }

    int begin(float x, float y, int w, int h, float density) {
        cancel();
        width = w;
        height = h;
        startX = this.x = x;
        startY = this.y = y;
        slop = 8f * density;
        edge = x >= w - Math.max(28f * density, w * .12f);
        phase = PENDING;
        // Give the other finger time to land, or an edge swipe time to reveal the menu.
        return edge ? 210 : 90;
    }

    private boolean send(String action, float x, float y) {
        return sender.send(action, Math.max(0f, Math.min(1f, x / width)),
                Math.max(0f, Math.min(1f, y / height)));
    }

    private boolean press() {
        if (!send("down", startX, startY)) {
            phase = IDLE;
            return false;
        }
        phase = CONTACT;
        if (x != startX || y != startY) move(x, y);
        return phase == CONTACT;
    }

    boolean pulse() {
        if (phase == PENDING) return press();
        if (phase == CONTACT && !send("move", x, y)) cancel();
        return phase == CONTACT;
    }

    // Return true to hand the original down and this move to the right-edge drawer.
    boolean move(float x, float y) {
        this.x = x;
        this.y = y;
        if (phase == PENDING && edge && startX - x >= slop && startX - x >= Math.abs(y - startY)) {
            phase = IDLE;
            return true;
        }
        if (phase == CONTACT && !send("move", x, y)) cancel();
        return false;
    }

    void pair() {
        cancel();
        phase = PAIR;
    }

    void finish() {
        // A short tap can finish before the guard timer fires. Preserve both boundaries.
        if (phase == PENDING) press();
        if (phase == CONTACT && !send("up", x, y)) cancel();
        phase = IDLE;
    }

    void cancel() {
        if (phase == CONTACT) send("cancel", x, y);
        phase = IDLE;
    }
}
