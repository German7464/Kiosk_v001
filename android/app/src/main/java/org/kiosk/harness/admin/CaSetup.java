package org.kiosk.harness.admin;

import org.kiosk.harness.R;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.provider.Settings;
import android.widget.EditText;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;

/** Supported Android 11+ Settings flow, with no install privilege or TLS bypass. */
final class CaSetup {
    static final int SAVE_CA = 7314;
    private final Activity activity;
    private byte[] pending;

    CaSetup(Activity activity) { this.activity=activity; }

    /** This root was authenticated by the completed PAKE. Android's trust decision remains explicit. */
    void beginVerified(String publicPem,String origin) {
        try {
            X509Certificate cert=(X509Certificate)CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(publicPem.getBytes(StandardCharsets.US_ASCII)));
            if(cert.getBasicConstraints()<0)throw new IllegalArgumentException();
            cert.checkValidity();
            byte[] der=cert.getEncoded();
            String fingerprint=org.kiosk.harness.core.LocalView.digest(der);
            new AlertDialog.Builder(activity).setTitle(activity.getString(R.string.mvp_trust_verified_site))
                .setMessage(activity.getString(R.string.mvp_ca_verified_help, origin, fingerprint))
                .setNegativeButton(activity.getString(R.string.mvp_cancel),null)
                .setPositiveButton(activity.getString(R.string.mvp_save_public_certificate),(d,w)->{
                    try{
                        pending=der;
                        Intent save=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                            .setType("application/x-x509-ca-cert").putExtra(Intent.EXTRA_TITLE,"Kiosk-installation-ca.crt");
                        activity.startActivityForResult(save,SAVE_CA);
                    }catch(Exception unavailable){
                        pending=null;error(activity.getString(R.string.mvp_no_certificate_picker));
                    }
                }).show();
        } catch(Exception failure) { error(activity.getString(R.string.mvp_verified_certificate_unavailable)); }
    }

    void begin(String publicPem, String origin) {
        try {
            if(publicPem.length()>16384)throw new IllegalArgumentException();
            X509Certificate cert=(X509Certificate)CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(publicPem.getBytes(StandardCharsets.US_ASCII)));
            if(cert.getBasicConstraints()<0)throw new IllegalArgumentException();
            cert.checkValidity();
            byte[] der=cert.getEncoded();
            StringBuilder hex=new StringBuilder();
            for(byte b:MessageDigest.getInstance("SHA-256").digest(der))hex.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
            String fingerprint=hex.toString();
            EditText expected=new EditText(activity);
            expected.setSingleLine(true);
            expected.setHint(activity.getString(R.string.mvp_fingerprint_hint));
            new AlertDialog.Builder(activity).setTitle(activity.getString(R.string.mvp_authenticate_ca))
                .setMessage(activity.getString(R.string.mvp_ca_independent_help, origin, fingerprint))
                .setView(expected).setNegativeButton(activity.getString(R.string.mvp_cancel),null)
                .setPositiveButton(activity.getString(R.string.mvp_install_with_android),(d,w)->{
                    String value=expected.getText().toString().replace(":","").replace(" ","").trim().toLowerCase(java.util.Locale.ROOT);
                    if(!value.equals(fingerprint)){error(activity.getString(R.string.mvp_fingerprint_mismatch));return;}
                    try {
                        Intent install=android.security.KeyChain.createInstallIntent();
                        install.putExtra(android.security.KeyChain.EXTRA_CERTIFICATE,der);
                        install.putExtra(android.security.KeyChain.EXTRA_NAME,"Kiosk campaign CA");
                        activity.startActivity(install);
                    } catch(Exception failure) {
                        error(activity.getString(R.string.mvp_certificate_installer_unavailable));
                    }
                }).show();
        } catch(Exception failure) { error(activity.getString(R.string.mvp_confirmed_certificate_unavailable)); }
    }

    boolean result(int request, int result, Intent data) {
        if(request!=SAVE_CA)return false;
        byte[] certificate=pending;pending=null;
        if(result!=Activity.RESULT_OK||data==null||data.getData()==null||certificate==null)return true;
        try(java.io.OutputStream out=activity.getContentResolver().openOutputStream(data.getData(),"wt")){
            if(out==null)throw new java.io.IOException();
            out.write(certificate);out.flush();
        }catch(Exception failure){error(activity.getString(R.string.mvp_certificate_save_failed));return true;}
        new AlertDialog.Builder(activity).setTitle(activity.getString(R.string.mvp_install_through_settings))
            .setMessage(R.string.mvp_ca_settings_help)
            .setNegativeButton(activity.getString(R.string.mvp_later),null).setPositiveButton(activity.getString(R.string.mvp_open_settings),(d,w)->
                activity.startActivity(new Intent(Settings.ACTION_SECURITY_SETTINGS))).show();
        return true;
    }

    private void error(String text){new AlertDialog.Builder(activity).setMessage(text).setPositiveButton("OK",null).show();}
}
