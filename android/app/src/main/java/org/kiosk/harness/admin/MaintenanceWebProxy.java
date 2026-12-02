package org.kiosk.harness.admin;

import android.os.Handler;
import androidx.webkit.ProxyConfig;
import androidx.webkit.ProxyController;
import androidx.webkit.WebViewFeature;
import java.io.IOException;
import java.net.InetSocketAddress;
import org.kiosk.harness.delivery.MaintenanceLanRoute;

/** Main-thread owner of the process-wide override in the dedicated Maintenance process. */
final class MaintenanceWebProxy {
    private static Object owner;
    private static boolean overrideRequested;
    private static long change;
    private final Handler ui;

    MaintenanceWebProxy(Handler ui) { this.ui = ui; }

    boolean claim() {
        if (owner != null) return false;
        owner = this;
        return true;
    }

    boolean supported() {
        if (owner != this) return false;
        try {
            return WebViewFeature.isFeatureSupported(WebViewFeature.PROXY_OVERRIDE);
        } catch (RuntimeException | LinkageError unavailable) {
            return false;
        }
    }

    void apply(MaintenanceLanRoute route, String maintenance, String content, Runnable ready)
            throws IOException {
        if (owner != this) throw new IOException("maintenance_proxy_owner");
        long request = ++change;
        if (route == null) {
            if (!overrideRequested) ready.run();
            else clear(ready);
            return;
        }
        if (!supported()) throw new IOException("maintenance_proxy_unsupported");
        var local = (InetSocketAddress) route.proxy(maintenance).address();
        var config = new ProxyConfig.Builder()
                .addProxyRule("http://127.0.0.1:" + local.getPort(), ProxyConfig.MATCH_HTTPS);
        // Preserve the existing direct route for allowed static Content preview resources.
        if (!maintenance.equals(content)) config.addBypassRule(content);
        overrideRequested = true;
        ProxyController.getInstance().setProxyOverride(config.build(), action -> ui.post(action), () -> {
            if (change == request && owner == this) ready.run();
        });
    }

    private void clear(Runnable ready) {
        long request = change;
        ProxyController.getInstance().clearProxyOverride(action -> ui.post(action), () -> {
            if (change != request) return;
            overrideRequested = false;
            ready.run();
        });
    }

    void release() {
        if (owner != this) return;
        cancel();
        owner = null;
    }

    void cancel() {
        if (owner != this) return;
        ++change;
        if (overrideRequested) {
            try {
                clear(() -> { });
            } catch (RuntimeException unavailable) {
                // Keep overrideRequested so the next owner attempts cleanup before loading.
            }
        }
    }
}
