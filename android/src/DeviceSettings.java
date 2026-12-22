package org.screenaxis.client.lab;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONObject;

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

    boolean paired() {
        return store.contains("approved");
    }

    JSONObject profile() throws Exception {
        return new JSONObject(store.getString("approved", ""));
    }

    void approve(JSONObject profile, SiteConnection connection) throws Exception {
        Data.require(profile.getString("server_id").equals(connection.serverId)
            && profile.getString("device_id").matches("[a-f0-9]{32}")
            && profile.getString("mode").matches("tv|kiosk") && profile.getString("language").matches("ru|en|de")
            && profile.getInt("volume") >= 0 && profile.getInt("volume") <= 100);
        profile.put("ca", connection.authority).put("verification", connection.verification);
        Data.require(store.edit().putString("approved", profile.toString())
            .putString("candidate", connection.endpoint.host).putInt("port", connection.endpoint.port)
            .putString("mode", profile.getString("mode")).putInt("volume", profile.getInt("volume")).commit());
    }

    void revoke() {
        store.edit().remove("approved").putBoolean("revoked", true).commit();
    }

    boolean revoked() {
        return store.getBoolean("revoked", false);
    }

    boolean canManage() {
        return paired() && !revoked() && store.contains("manager");
    }

    void setManager(String identity) {
        Data.require(store.edit().putString("manager", identity).commit());
    }

    boolean sameManager(String identity) {
        return canManage() && identity.equals(store.getString("manager", null));
    }

    boolean save(ServerCandidate candidate, int mode, int volume) {
        return store.edit().putString("candidate", candidate.host).putInt("port", candidate.port)
            .putString("mode", MODES[mode]).putInt("volume", volume).commit();
    }
}
