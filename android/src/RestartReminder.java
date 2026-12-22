package org.screenaxis.client.lab;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;

public final class RestartReminder extends BroadcastReceiver {
    private static final String CHANNEL = "manual_start";
    private static final int ID = 11;

    private static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences("restart", Context.MODE_PRIVATE);
    }

    static boolean supported(Context context) {
        return !context.getPackageManager().hasSystemFeature(PackageManager.FEATURE_LEANBACK);
    }

    static boolean enabled(Context context) {
        return preferences(context).getBoolean("remind", false);
    }

    static boolean allowed(Context context) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        NotificationChannel channel = manager.getNotificationChannel(CHANNEL);
        return manager.areNotificationsEnabled() && (channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE);
    }

    static void setEnabled(Context context, boolean enabled) {
        if (enabled) {
            NotificationChannel channel = new NotificationChannel(CHANNEL, context.getString(R.string.remind), NotificationManager.IMPORTANCE_LOW);
            context.getSystemService(NotificationManager.class).createNotificationChannel(channel);
        } else {
            dismiss(context);
        }
        preferences(context).edit().putBoolean("remind", enabled).apply();
    }

    static void dismiss(Context context) {
        context.getSystemService(NotificationManager.class).cancel(ID);
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction()) || !supported(context) || !enabled(context) || !allowed(context)) return;
        Intent launch = Intent.makeMainActivity(new ComponentName(context, SetupActivity.class));
        PendingIntent open = PendingIntent.getActivity(context, ID, launch, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification notification = new Notification.Builder(context, CHANNEL)
            .setContentTitle(context.getString(R.string.app_name))
            .setContentText(context.getString(R.string.notification))
            .setSmallIcon(R.drawable.notification_icon)
            .setContentIntent(open)
            .setAutoCancel(true)
            .build();
        context.getSystemService(NotificationManager.class).notify(ID, notification);
    }
}
