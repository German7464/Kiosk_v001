package org.screenaxis.client.lab;

import org.json.JSONObject;

import java.util.concurrent.atomic.AtomicBoolean;

final class ScreenTransfer {
    private static final AtomicBoolean ACTIVE = new AtomicBoolean();
    final SiteConnection target;
    final SiteConnection source;
    private JSONObject reference;
    private String request;
    private boolean committed;

    ScreenTransfer(DeviceSettings settings, ServerCandidate destination, JSONObject current) throws Exception {
        if (!ACTIVE.compareAndSet(false, true)) throw new IllegalStateException();
        try {
            Data.require(settings.profile().getString("device_id").equals(current.getString("device_id")));
            source = new SiteConnection(settings.pendingServer(), current);
            target = SiteConnection.destination(destination, current);
        } catch (Exception error) {
            ACTIVE.set(false);
            throw error;
        }
    }

    void request(JSONObject ticket) throws Exception {
        request = ticket.getString("request_id");
        Data.require(request.matches("[a-f0-9]{32}"));
        JSONObject reply = source.invoke("request-switch", new JSONObject().put("destination_id", target.serverId)
            .put("name", target.name).put("verification", target.verification).put("request_id", request));
        String id = reply.getString("switch_id");
        Data.require(id.matches("[a-f0-9]{32}"));
        reference = new JSONObject().put("switch_id", id);
    }

    void check() throws Exception {
        JSONObject proof = source.invoke("confirm-switch", reference);
        Data.require(proof.getBoolean("approved") && target.serverId.equals(proof.getString("destination_id"))
            && target.verification.equals(proof.getString("verification"))
            && request.equals(proof.getString("request_id")));
    }

    void close() throws Exception {
        try {
            if (committed) return;
            try {
                if (reference != null) source.invoke("cancel-switch", reference);
            } finally {
                DeviceKey.retire(target.alternate);
            }
        } finally {
            ACTIVE.set(false);
        }
    }

    boolean commit(DeviceSettings settings, JSONObject next, KioskExit exit) throws Exception {
        Data.require(settings.profile().getString("server_id").equals(source.serverId));
        settings.approve(next, target, true);
        committed = true;
        try {
            exit.reset();
            return source.invoke("retire-switch", reference).getBoolean("retired");
        } catch (Exception error) {
            return false;
        } finally {
            try {
                DeviceKey.retire(source.alternate);
            } catch (Exception ignored) {}
        }
    }
}
