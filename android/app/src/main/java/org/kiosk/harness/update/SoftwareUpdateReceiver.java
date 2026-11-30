package org.kiosk.harness.update;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

/** Explicit PackageInstaller callback. This component is not exported. */
public final class SoftwareUpdateReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        var pending = goAsync();
        new Thread(() -> {
            try {
                new SoftwareUpdateInstaller(context).receive(intent);
            } catch (Exception error) {
                Log.w("KioskSoftwareUpdate", "Installer callback journal unavailable");
            } finally {
                pending.finish();
            }
        }, "software-update-result").start();
    }
}
