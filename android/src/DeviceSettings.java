package org.screenaxis.client.lab;

import android.content.Context;
import android.content.SharedPreferences;

final class DeviceSettings {
    private static final String[] MODES = {"kiosk", "tv", "management"};
    private final SharedPreferences store;

    DeviceSettings(Context context) {
        store = context.getSharedPreferences("device_setup", Context.MODE_PRIVATE);
    }

    ServerCandidate pendingServer() {
        return ServerCandidate.parse(store.getString("candidate", ""), Integer.toString(port()));
    }

    int port() {
        return store.getInt("port", ServerCandidate.DEFAULT_PORT);
    }

    int mode() {
        String mode = store.getString("mode", MODES[0]);
        for (int i = 0; i < MODES.length; i++) {
            if (MODES[i].equals(mode)) return i;
        }
        return 0;
    }

    int volume() {
        return store.getInt("volume", 50);
    }

    boolean save(ServerCandidate candidate, int mode, int volume) {
        return store.edit().putString("candidate", candidate.host).putInt("port", candidate.port)
            .putString("mode", MODES[mode]).putInt("volume", volume).commit();
    }
}
