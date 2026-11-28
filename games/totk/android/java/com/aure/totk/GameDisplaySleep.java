package com.aure.totk;

import android.app.Activity;
import android.hardware.display.DisplayManager;
import android.os.Handler;
import android.os.Looper;
import android.view.Display;
import java.util.function.Consumer;

/** UI-thread, owner-display-only sleep signal; independent of focus and multi-resume. */
final class GameDisplaySleep implements DisplayManager.DisplayListener, AutoCloseable {
    private static final long SETTLE_MS = 250;
    private final Activity owner;
    private final DisplayManager displays;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Consumer<Boolean> changed;
    private boolean closed, asleep, pending, queued;
    private final Runnable settle = this::settle;

    private void settle() {
        queued = false;
        if (closed) return;
        Boolean current = sample();
        if (current == null || current != pending) { refresh(); return; }
        if (asleep != current) { asleep = current; changed.accept(asleep); }
    }

    GameDisplaySleep(Activity owner, Consumer<Boolean> changed) {
        this.owner = owner;
        this.changed = changed;
        displays = owner.getSystemService(DisplayManager.class);
        if (displays != null) displays.registerDisplayListener(this, main);
        refresh();
    }

    private Boolean sample() {
        Display display = owner.getDisplay();
        if (display == null || !display.isValid()) return null;
        switch (display.getState()) {
            case Display.STATE_OFF:
            case Display.STATE_DOZE:
            case Display.STATE_DOZE_SUSPEND:
            case Display.STATE_ON_SUSPEND:
                return true; // AOD / suspended panels are not interactive gameplay.
            case Display.STATE_ON:
            case Display.STATE_VR:
                return false;
            default:
                return null; // UNKNOWN is not evidence of sleep (e.g. a mode switch).
        }
    }

    void refresh() {
        if (closed) return;
        Boolean current = sample();
        if (current == null || current == asleep) {
            main.removeCallbacks(settle);
            queued = false;
        } else if (!queued || pending != current) {
            main.removeCallbacks(settle);
            pending = current;
            queued = true;
            main.postDelayed(settle, SETTLE_MS);
        }
    }

    @Override public void onDisplayAdded(int id) { refresh(); }
    @Override public void onDisplayRemoved(int id) { refresh(); }
    @Override public void onDisplayChanged(int id) { refresh(); }
    @Override public void close() {
        if (closed) return;
        closed = true;
        main.removeCallbacks(settle);
        if (displays != null) displays.unregisterDisplayListener(this);
    }
}
