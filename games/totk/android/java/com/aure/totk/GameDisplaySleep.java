package com.aure.totk;

import android.app.Activity;
import android.hardware.display.DisplayManager;
import android.hardware.display.DeviceProductInfo;
import android.os.Handler;
import android.os.Looper;
import android.view.Display;
import android.view.View;
import android.view.ViewTreeObserver;
import com.aure.totk.companion.DisplayClass;
import java.util.function.Consumer;

/** UI-thread, owner-display-only sleep signal; independent of focus and multi-resume. */
final class GameDisplaySleep implements DisplayManager.DisplayListener, View.OnAttachStateChangeListener, AutoCloseable {
    private static final long SETTLE_MS = 250;
    private final Activity owner;
    private final DisplayManager displays;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Consumer<Boolean> changed;
    private boolean closed, asleep, pending, queued;
    private int displayId = -1;
    private final View decor;
    private ViewTreeObserver windowTree;
    private final ViewTreeObserver.OnGlobalLayoutListener windowChanged = this::refresh;
    private final Runnable settle = this::settle;

    private void settle() {
        queued = false;
        if (closed) return;
        Display display = owner.getDisplay();
        if (identity(display) != displayId) { refresh(); return; }
        Boolean current = sample(display);
        if (current == null || current != pending) { refresh(); return; }
        if (asleep != current) { asleep = current; changed.accept(asleep); }
    }

    GameDisplaySleep(Activity owner, Consumer<Boolean> changed) {
        this.owner = owner;
        this.changed = changed;
        displays = owner.getSystemService(DisplayManager.class);
        decor = owner.getWindow().getDecorView();
        decor.addOnAttachStateChangeListener(this);
        observeWindow();
        if (displays != null) displays.registerDisplayListener(this, main);
        refresh();
    }
    private void forgetWindow() {
        if (windowTree != null && windowTree.isAlive()) windowTree.removeOnGlobalLayoutListener(windowChanged);
        windowTree = null;
    }
    private void observeWindow() {
        forgetWindow();
        windowTree = decor.getViewTreeObserver();
        windowTree.addOnGlobalLayoutListener(windowChanged);
    }
    @Override public void onViewAttachedToWindow(View view) {
        if (closed) return;
        observeWindow();
        refresh();
    }
    @Override public void onViewDetachedFromWindow(View view) { forgetWindow(); }

    private static int identity(Display display) {
        return display == null || !display.isValid() ? -1 : display.getDisplayId();
    }
    private static boolean builtIn(Display display, String mainPnp) {
        DeviceProductInfo info = display.getDeviceProductInfo();
        return DisplayClass.builtIn(info == null ? DisplayClass.NO_INFO : info.getConnectionToSinkType(),
                info == null ? null : info.getManufacturerPnpId(), mainPnp);
    }
    /** Android exposes awake presentation candidates, not whether they mirror our actual pixels.
     * Conservatively spare a built-in owner if an awake public external output might be showing it. */
    private boolean externalOutputActive(Display own) {
        if (displays == null) return false;
        Display primary = displays.getDisplay(Display.DEFAULT_DISPLAY);
        DeviceProductInfo info = primary == null ? null : primary.getDeviceProductInfo();
        String mainPnp = info == null ? null : info.getManufacturerPnpId();
        // Metadata-less default displays are presumed internal; explicit external product info wins.
        if ((own.getDisplayId() != Display.DEFAULT_DISPLAY || own.getDeviceProductInfo() != null)
                && !builtIn(own, mainPnp)) return false;
        for (Display output : displays.getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION)) {
            if (identity(output) < 0 || output.getDisplayId() == own.getDisplayId()
                    || (output.getDisplayId() == Display.DEFAULT_DISPLAY && output.getDeviceProductInfo() == null)
                    || (output.getFlags() & Display.FLAG_PRIVATE) != 0 || builtIn(output, mainPnp)) continue;
            int state = output.getState();
            if (state == Display.STATE_ON || state == Display.STATE_VR) return true;
        }
        return false;
    }
    private Boolean sample(Display display) {
        if (identity(display) < 0) return null;
        switch (display.getState()) {
            case Display.STATE_OFF:
            case Display.STATE_DOZE:
            case Display.STATE_DOZE_SUSPEND:
            case Display.STATE_ON_SUSPEND:
                return !externalOutputActive(display); // Avoid querying/allocating output lists for an awake owner.
            case Display.STATE_ON:
            case Display.STATE_VR:
                return false;
            default:
                return asleep && externalOutputActive(display) ? false : null; // UNKNOWN cannot veto an available external output.
        }
    }

    void refresh() {
        if (closed) return;
        Display display = owner.getDisplay();
        int nextId = identity(display);
        if (nextId != displayId) {
            main.removeCallbacks(settle);
            queued = false;
            displayId = nextId;
            // An absent/unknown new owner has no authority to retain the previous panel's pause.
            if (asleep && (nextId < 0 || display.getState() == Display.STATE_UNKNOWN)) {
                asleep = false;
                changed.accept(false);
            }
        }
        Boolean current = sample(display);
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
        decor.removeOnAttachStateChangeListener(this);
        forgetWindow();
        if (displays != null) displays.unregisterDisplayListener(this);
    }
}
