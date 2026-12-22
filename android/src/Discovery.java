package org.screenaxis.client.lab;

import android.app.Activity;
import android.app.AlertDialog;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import android.os.Handler;
import android.os.Looper;
import android.widget.ArrayAdapter;

import java.net.Inet4Address;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.function.Consumer;

final class Discovery implements NsdManager.DiscoveryListener {
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final NsdManager manager;
    private final ArrayDeque<NsdServiceInfo> queue = new ArrayDeque<>();
    private final ArrayList<ServerCandidate> entries = new ArrayList<>();
    private final ArrayAdapter<String> rows;
    private final AlertDialog dialog;
    private boolean closed;
    private boolean searching;
    private boolean resolving;
    private int count;

    Discovery(Activity owner, Consumer<ServerCandidate> select, Runnable retry) {
        manager = owner.getSystemService(NsdManager.class);
        rows = new ArrayAdapter<>(owner, android.R.layout.simple_list_item_1);
        dialog = new AlertDialog.Builder(owner)
            .setTitle(R.string.searching)
            .setAdapter(rows, (view, index) -> select.accept(entries.get(index)))
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.retry, null)
            .setOnDismissListener(view -> close()).create();
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
            close();
            retry.run();
        });
    }

    void start() {
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);
        try {
            manager.discoverServices("_screenaxis._tcp", NsdManager.PROTOCOL_DNS_SD, this);
            searching = true;
            ui.postDelayed(this::stop, 7000);
        } catch (RuntimeException error) {
            stop();
        }
    }

    private void stop() {
        if (searching) {
            searching = false;
            try {
                manager.stopServiceDiscovery(this);
            } catch (IllegalArgumentException ignored) {}
        }
        queue.clear();
        ui.removeCallbacksAndMessages(null);
        if (!closed) {
            dialog.setTitle(entries.isEmpty() ? R.string.no_servers : R.string.choose);
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
        }
    }

    void close() {
        closed = true;
        stop();
        dialog.dismiss();
    }

    public void onStartDiscoveryFailed(String kind, int code) { ui.post(this::stop); }
    public void onStopDiscoveryFailed(String kind, int code) {}
    public void onDiscoveryStarted(String kind) {}
    public void onDiscoveryStopped(String kind) {}
    public void onServiceLost(NsdServiceInfo info) {}

    public void onServiceFound(NsdServiceInfo info) {
        ui.post(() -> {
            if (!searching || count >= 32) return;
            count++;
            queue.add(info);
            next();
        });
    }

    private void next() {
        if (resolving || !searching || queue.isEmpty()) return;
        resolving = true;
        try {
            manager.resolveService(queue.remove(), new NsdManager.ResolveListener() {
                public void onResolveFailed(NsdServiceInfo info, int code) { ui.post(() -> accept(null)); }
                public void onServiceResolved(NsdServiceInfo info) { ui.post(() -> accept(info)); }
            });
        } catch (RuntimeException failure) {
            stop();
        }
    }

    private void accept(NsdServiceInfo info) {
        resolving = false;
        if (!searching) return;
        if (info != null && info.getHost() instanceof Inet4Address) {
            ServerCandidate address = ServerCandidate.parse(info.getHost().getHostAddress(), Integer.toString(info.getPort()));
            if (address != null && entries.stream().noneMatch(entry -> address.host.equals(entry.host) && address.port == entry.port)) {
                byte[] label = info.getAttributes().get("name");
                String name = label == null ? info.getServiceName() : new String(label, StandardCharsets.UTF_8);
                name = name.replaceAll("\\p{C}", "").trim();
                entries.add(address);
                rows.add(name.substring(0, Math.min(64, name.length())) + "\n" + address.host + ":" + address.port);
                dialog.setTitle(R.string.choose);
            }
        }
        next();
    }
}
