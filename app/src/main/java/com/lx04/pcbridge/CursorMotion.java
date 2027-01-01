package com.lx04.pcbridge;

/** Re-sample Windows positions at display time. Never extrapolate past a real point. */
final class CursorMotion {
    private static final int COUNT = 16;
    private static final long BUFFER_MS = 15;
    private final long[] stamps = new long[COUNT];
    private final int[] xs = new int[COUNT], ys = new int[COUNT];
    private int first, size;
    private long offset, lastTime, lastArrival;
    private float drawnX, drawnY;

    void clear() {
        size = first = 0;
        lastTime = 0;
    }

    boolean accept(long sample, int x, int y, long now, boolean still) {
        int last = (first + size - 1) & (COUNT - 1);
        if (size > 0 && sample > 0) {
            if (sample < stamps[last]) return false;
            if (sample == stamps[last]) {
                return still;
            }
        }
        if (size == 0 || sample <= 0 || sample - stamps[last] > 150 || now - lastArrival > 180) {
            clear();
            offset = now - sample;
            drawnX = x;
            drawnY = y;
        } else {
            // Sender and receiver have different monotonic clocks. A queued
            // packet may arrive later, but it must never rewind the timeline.
            offset = Math.min(offset, now - sample);
        }
        if (size == COUNT) {
            first = (first + 1) & (COUNT - 1);
            size--;
        }
        int slot = (first + size++) & (COUNT - 1);
        stamps[slot] = sample;
        xs[slot] = x;
        ys[slot] = y;
        lastArrival = now;
        return true;
    }

    void sampleAt(long now) {
        if (size == 0) return;
        long t = Math.max(lastTime, now - offset - BUFFER_MS);
        lastTime = t;
        while (size > 1 && stamps[(first + 1) & (COUNT - 1)] <= t) {
            first = (first + 1) & (COUNT - 1);
            size--;
        }
        float x = xs[first], y = ys[first];
        if (size > 1) {
            int next = (first + 1) & (COUNT - 1);
            float ratio = Math.max(0f, Math.min(1f, (t - stamps[first]) /
                    (float)(stamps[next] - stamps[first])));
            x += (xs[next] - x) * ratio;
            y += (ys[next] - y) * ratio;
        }
        drawnX = x;
        drawnY = y;
    }

    int x() { return Math.round(drawnX); }
    int y() { return Math.round(drawnY); }
    boolean hasPendingSample() { return size > 1; }
}
