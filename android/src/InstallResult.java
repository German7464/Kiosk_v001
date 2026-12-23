package org.screenaxis.client.lab;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.os.Build;

import java.io.FileInputStream;
import java.io.OutputStream;
import java.lang.ref.WeakReference;

public final class InstallResult extends BroadcastReceiver {
    private static WeakReference<SetupActivity> visible = new WeakReference<>(null);

    static void attach(SetupActivity owner) {
        visible = new WeakReference<>(owner);
    }

    static void detach(SetupActivity owner) {
        if (visible.get() == owner) visible.clear();
    }

    static void submit(Context context, AndroidRelease release) throws Exception {
        PackageManager manager = context.getPackageManager();
        Data.require(manager.canRequestPackageInstalls());
        PackageInstaller installer = manager.getPackageInstaller();
        PackageInstaller.SessionParams options = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        options.setAppPackageName(context.getPackageName());
        options.setSize(release.size);
        if (Build.VERSION.SDK_INT >= 31) {
            options.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_REQUIRED);
        }
        int id = installer.createSession(options);
        try (PackageInstaller.Session session = installer.openSession(id)) {
            try (FileInputStream input = new FileInputStream(release.apk);
                    OutputStream output = session.openWrite("base.apk", 0, release.size)) {
                byte[] buffer = new byte[65536];
                for (int count; (count = input.read(buffer)) != -1;) {
                    if (Thread.currentThread().isInterrupted()) throw new InterruptedException();
                    output.write(buffer, 0, count);
                }
                session.fsync(output);
            }
            Intent target = new Intent(context, InstallResult.class).setAction(context.getPackageName() + ".INSTALL_RESULT");
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
            PendingIntent reply = PendingIntent.getBroadcast(context, id, target, flags);
            Data.require(context.getSharedPreferences("software", Context.MODE_PRIVATE).edit().putInt("session", id).commit());
            session.commit(reply.getIntentSender());
        } catch (Exception error) {
            installer.abandonSession(id);
            throw error;
        }
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        SharedPreferences store = context.getSharedPreferences("software", Context.MODE_PRIVATE);
        int session = intent.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1);
        if (session < 0 || session != store.getInt("session", -1)
                || !(context.getPackageName() + ".INSTALL_RESULT").equals(intent.getAction())) return;
        int code = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        SetupActivity owner = visible.get();
        if (code == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent confirm = intent.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirm != null && owner != null && !owner.isFinishing()
                    && context.getPackageManager().resolveActivity(confirm, PackageManager.MATCH_SYSTEM_ONLY) != null) {
                try {
                    owner.startActivity(confirm);
                    return;
                } catch (RuntimeException ignored) {}
            }
            try {
                context.getPackageManager().getPackageInstaller().abandonSession(session);
            } catch (RuntimeException ignored) {}
        }
        SharedPreferences.Editor change = store.edit().remove("session");
        if (code != PackageInstaller.STATUS_SUCCESS && code != PackageInstaller.STATUS_FAILURE_ABORTED
                && code != PackageInstaller.STATUS_PENDING_USER_ACTION) {
            String reason = code == PackageInstaller.STATUS_FAILURE_STORAGE ? "low_space"
                : code == PackageInstaller.STATUS_FAILURE_BLOCKED ? "permission_denied" : "install_failed";
            change.putString("state", "error").putString("error", reason).putString("reason", reason);
        }
        change.apply();
        if (owner != null && code != PackageInstaller.STATUS_SUCCESS) owner.installResult(code == PackageInstaller.STATUS_FAILURE_ABORTED);
    }
}
