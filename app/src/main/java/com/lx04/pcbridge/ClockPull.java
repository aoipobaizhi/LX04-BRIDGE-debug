package com.lx04.pcbridge;

/** Gesture distances are in logical screen coordinates, including when inverted. */
final class ClockPull {
    static final int NONE = 0, CLOCK = 1, SETTINGS = 2, LEFT = 4, RIGHT = 5, STATUS = 6;
    static final int MIRROR = 7, EXTEND_UP = 8;
    private float startX, startY, slop, threshold, travel, distance, height;
    private float slideDistance;
    private boolean open, video, menuEdge, rejected;
    private int action, downAction, upAction;

    void begin(float x, float y, int width, int height, float density, boolean open,
            boolean video, boolean resumeExtended) {
        startX = x;
        startY = y;
        this.height = height;
        this.open = open;
        this.video = video && !open;
        // Lock both directions to the page at finger-down.
        upAction = open ? CLOCK : video ? NONE : resumeExtended ? EXTEND_UP : MIRROR;
        downAction = open ? SETTINGS : video ? STATUS : CLOCK;
        menuEdge = !open && x >= width - Math.max(28 * density, width * .12f);
        slop = 8 * density;
        distance = slideDistance = 0;
        action = NONE;
        rejected = false;
    }

    int action() {
        return action;
    }

    void beginPair(float x, float y, int width, int height, float density) {
        begin(x, y, width, height, density, false, true, true);
        // Only a single finger can pull the right-edge drawer.
        menuEdge = false;
    }

    boolean move(float x, float y) {
        if (rejected) return false;
        float dx = x - startX;
        float dy = y - startY;
        float across = Math.abs(dx);
        float vertical = Math.abs(dy);
        if (action == NONE) {
            if (Math.max(across, vertical) < slop) return false;
            // Keep leftward pulls from the right edge available to the menu.
            if (menuEdge && dx < 0 && across >= vertical) {
                rejected = true;
                return false;
            }
            if (across > 2f * vertical) {
                if (across < slop * 1.6f) return false;
                if (!video) {
                    rejected = true;
                    return false;
                }
                action = dx < 0 ? LEFT : RIGHT;
                threshold = 5f * slop;
            } else {
                if (vertical < slop) return false;
                action = dy < 0 ? upAction : downAction;
                if (action == NONE) {
                    rejected = true;
                    return false;
                }
                float room = dy > 0 ? height - startY : startY;
                threshold = Math.max(1.5f * slop, Math.min(3f * slop, room * .5f));
                travel = Math.max(threshold, height * .70f);
            }
        }
        // Keep the initial direction until release. Reversing to the origin cancels it.
        if (action == LEFT || action == RIGHT) {
            float along = action == LEFT ? -dx : dx;
            distance = along > 2f * vertical ? along : 0f;
        } else {
            float along = action == upAction ? -dy : dy;
            // The diagonal allowance helps commit a short swipe but must not move the pages.
            if (action != CLOCK && action != SETTINGS) slideDistance = Math.max(0f, along);
            distance = Math.max(0f, along + .35f * Math.min(across, along));
        }
        return true;
    }

    boolean commit() {
        return action != NONE && distance >= threshold;
    }

    float slideProgress() {
        return height > 0f ? Math.min(1f, slideDistance / height) : 0f;
    }

    float progress() {
        if (action != CLOCK) return open ? 1f : 0f;
        float t = Math.min(1f, distance / travel);
        return open ? 1f - t : t;
    }
}
