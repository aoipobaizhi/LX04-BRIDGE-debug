package com.lx04.pcbridge;

import android.content.res.Resources;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Rect;

/** Share one screen-sized decode between standby and the pull-down clock. */
final class ClockWallpaper {
    private static Bitmap image;
    private static final Paint paint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private static final Rect source = new Rect(), destination = new Rect();

    static void prepare(Resources resources) {
        if (image != null) return;
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inScaled = false;
        options.inSampleSize = 2;
        image = BitmapFactory.decodeResource(resources, R.drawable.clock_alpenglow, options);
    }

    static void draw(Canvas canvas, int w, int h) {
        // Fully cover the video and HUD even if the bitmap is unavailable.
        canvas.drawColor(0xff0c234e);
        if (image == null || w <= 0 || h <= 0) return;
        int iw = image.getWidth(), ih = image.getHeight();
        float ratio = Math.min((float) iw / w, (float) ih / h);
        int dx = Math.max(0, (iw - Math.round(w * ratio)) / 2);
        int dy = Math.max(0, (ih - Math.round(h * ratio)) / 2);
        source.set(dx, dy, iw - dx, ih - dy);
        destination.set(0, 0, w, h);
        canvas.drawBitmap(image, source, destination, paint);
    }
}
