package com.lx04.pcbridge;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Rect;
import android.util.Base64;

import org.json.JSONArray;
import org.json.JSONObject;

/** One in-memory cursor strip. The image and timing come from the connected PC. */
final class CursorSprite {
    private final Bitmap strip;
    private final int[] ends;
    private final int height;
    private final Rect source = new Rect();
    private final Rect dest;

    private CursorSprite(Bitmap bmp, int[] ends, int hx, int hy) {
        strip = bmp;
        this.ends = ends;
        height = strip.getHeight() / ends.length;
        dest = new Rect(-hx, -hy, strip.getWidth() - hx, height - hy);
    }

    static CursorSprite decode(JSONObject art) {
        if (art == null) return null;
        JSONArray timings = art.optJSONArray("ms");
        String png = art.optString("png", "");
        if (timings == null || timings.length() == 0 || timings.length() > 32 ||
                png.length() > 88000 || png.isEmpty()) return null;
        int[] ends = new int[timings.length()];
        int duration = 0;
        for (int i = 0; i < ends.length; i++) {
            duration += Math.max(16, Math.min(3000, timings.optInt(i, 100)));
            ends[i] = duration;
        }
        try {
            byte[] image = Base64.decode(png, Base64.DEFAULT);
            BitmapFactory.Options opt = new BitmapFactory.Options();
            opt.inJustDecodeBounds = true;
            opt.inScaled = false;
            BitmapFactory.decodeByteArray(image, 0, image.length, opt);
            int w = opt.outWidth, h = opt.outHeight;
            if (w <= 0 || w > 128 || h <= 0 || h > 128 * ends.length ||
                    h % ends.length != 0 || w * h > 65536 || !"image/png".equals(opt.outMimeType)) {
                return null;
            }
            opt.inJustDecodeBounds = false;
            opt.inPreferredConfig = Bitmap.Config.ARGB_8888;
            Bitmap bmp = BitmapFactory.decodeByteArray(image, 0, image.length, opt);
            if (bmp == null) return null;
            return new CursorSprite(bmp, ends,
                    Math.min(w - 1, Math.max(0, art.optInt("x"))),
                    Math.min(h / ends.length - 1, Math.max(0, art.optInt("y"))));
        } catch (RuntimeException ignored) {
            return null;
        }
    }

    int frames() { return ends.length; }

    int draw(Canvas c, long elapsed) {
        long t = Math.max(0, elapsed) % ends[ends.length - 1];
        int i = 0;
        while (t >= ends[i]) i++;
        source.set(0, i * height, strip.getWidth(), (i + 1) * height);
        c.drawBitmap(strip, source, dest, null);
        return (int)(ends[i] - t);
    }
}
