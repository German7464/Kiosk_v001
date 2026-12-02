package org.kiosk.harness;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.*;
import android.util.Log;
import android.view.*;
import android.widget.*;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.json.JSONObject;
import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.core.MvpLanguage;
import org.kiosk.harness.delivery.DeliveryClient;
import org.kiosk.harness.delivery.DeliveryDiagnostics;
import org.kiosk.harness.delivery.JoinOnboarding;
import org.kiosk.harness.pairing.QrCodeView;
import org.kiosk.harness.update.SoftwareUpdateClient;
import org.kiosk.harness.storage.*;
import org.kiosk.harness.binding.CapturedCandidate;

/** Separate explicit, closed-fixture private-publication experiment; not a delivery client. */
public final class StoredHarnessActivity extends Activity {
    private static final int PICK_PUBLISHER_ROOT = 8417;
    private static final int PICK_BOOTSTRAP = 8418;
    private String pickedBootstrapOrigin;
    private final AtomicInteger joinGeneration=new AtomicInteger();
    private final Handler ui=new Handler(Looper.getMainLooper());
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final AtomicInteger assetReads=new AtomicInteger();
    private final AtomicInteger packageAssetReads=new AtomicInteger();
    private final String session=UUID.randomUUID().toString();
    private volatile long token;
    private volatile boolean closed;
    private volatile boolean closing;
    volatile boolean busy;
    volatile String state="loading",visible=null;
    volatile String selectedMode="tv",visibleMode=null;
    FixturePublicationStore store;
    PreparedWebView active,candidate;
    private PreparedWebView frozenFeed;
    private String feedState = "null";
    private boolean displayOnly, paused, awaitingFeedBoundary;
    private LinearLayout root;
    private FrameLayout frame;private TextView status,message;private Button installA,installB,kiosk,tv;
    private List<FixturePublicationStore.Selection> choices=List.of();
    private int choiceIndex;
    private boolean hadReady;
    private Runnable watchdog;
    private FixturePublicationStore.Checkpoint faults=FixturePublicationStore.NONE;
    private PreparedWebView.Factory factory=PreparedWebView.PLATFORM;
    private boolean created;
    private java.nio.file.Path configuredRoot;
    private PreparedAdmission.VerifierProvider admissionVerifiers=PreparedAdmission.UNAVAILABLE;
    private org.kiosk.harness.delivery.DeliveryClient delivery;
    private TextView deliveryStatus;
    private org.kiosk.harness.pairing.PairingDialog pairing;
    private final Runnable pairingTick=new Runnable(){public void run(){updatePairing();if(pairing!=null)ui.postDelayed(this,5000);}};
    private org.kiosk.harness.discovery.DiscoveryDialog discovery;
    private final ExecutorService network=Executors.newSingleThreadExecutor();
    private Runnable deliveryRetry;
    private SoftwareUpdateClient software;
    private final ExecutorService softwareWorker=Executors.newSingleThreadExecutor();
    private final Runnable softwarePoll=this::checkSoftware;
    private boolean softwareBusy;
    private String softwareMessage="";
    private final org.kiosk.harness.delivery.DeliverySchedule deliverySchedule=new org.kiosk.harness.delivery.DeliverySchedule();

    void configure(FixturePublicationStore.Checkpoint faults,PreparedWebView.Factory factory){
        if(created)throw new IllegalStateException("activity_already_created");this.faults=faults;this.factory=factory;
    }
    void configureRoot(java.nio.file.Path root){if(created)throw new IllegalStateException("activity_already_created");configuredRoot=root;}
    void configureAdmission(PreparedAdmission.VerifierProvider verifiers){if(created)throw new IllegalStateException("activity_already_created");admissionVerifiers=verifiers;}
    private boolean mvpProfile(){return MvpLanguage.enabled(this);}

    @Override protected void attachBaseContext(android.content.Context base) {
        super.attachBaseContext(MvpLanguage.localized(base));
    }

    private void chooseLanguage() {
        String current = MvpLanguage.read(this);
        new android.app.AlertDialog.Builder(this).setTitle(R.string.mvp_choose_language)
            .setSingleChoiceItems(new String[]{"Русский", "English"}, "en".equals(current) ? 1 : 0,
                (dialog, selected) -> {
                    dialog.dismiss();
                    String language = selected == 1 ? "en" : "ru";
                    if (current.equals(language)) return;
                    try {
                        MvpLanguage.save(this, language);
                        recreate();
                    } catch (IOException unavailable) {
                        new android.app.AlertDialog.Builder(this)
                            .setMessage(R.string.mvp_language_save_failed)
                            .setPositiveButton(android.R.string.ok, null).show();
                    }
                })
            .setNegativeButton(R.string.mvp_cancel, null).show();
    }
    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);created=true;
        if(admissionVerifiers==PreparedAdmission.UNAVAILABLE)try{
            delivery=new org.kiosk.harness.delivery.DeliveryClient(this);
            delivery.setProgressListener(this::nativeStatus);
            admissionVerifiers=()->delivery.confirmed()?delivery:null;
        }catch(Exception refused){Log.w("StoredHarness","delivery_state_unavailable");}
        root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);
        status=new TextView(this);root.addView(status);
        if (mvpProfile()) {
            Button language = new Button(this);
            language.setText(R.string.mvp_choose_language);
            language.setAllCaps(false);
            language.setOnClickListener(v -> chooseLanguage());
            root.addView(language);
        }
        if(delivery!=null){
            deliveryStatus=new TextView(this);root.addView(deliveryStatus);
            LinearLayout nativeControls=new LinearLayout(this);Button connect=new Button(this),sync=new Button(this),reenroll=new Button(this);
            connect.setText(getString(R.string.mvp_connect));sync.setText(getString(R.string.mvp_sync));reenroll.setText(getString(R.string.mvp_reenroll));nativeControls.addView(connect);nativeControls.addView(sync);nativeControls.addView(reenroll);root.addView(nativeControls);
            LinearLayout nativeMore=new LinearLayout(this);root.addView(nativeMore);
            connect.setOnClickListener(v->connectServer());sync.setOnClickListener(v->syncServer());
            Button renew=new Button(this);renew.setText(getString(R.string.mvp_renew_bootstrap));nativeMore.addView(renew);
            renew.setOnClickListener(v->renewBootstrap());
            if(!delivery.confirmed()){
                Button bootstrap=new Button(this);bootstrap.setText(getString(R.string.mvp_import_bootstrap));nativeMore.addView(bootstrap);
                bootstrap.setOnClickListener(v->chooseBootstrap(null));
            }
            Button showPairing=new Button(this);showPairing.setText(getString(R.string.mvp_show_pairing));nativeMore.addView(showPairing);
            showPairing.setOnClickListener(v->showPairing());
            Button publisherRoot=new Button(this);publisherRoot.setText(getString(R.string.mvp_publisher_root));nativeMore.addView(publisherRoot);
            publisherRoot.setOnClickListener(v->choosePublisherRoot());
            LinearLayout adminRow=new LinearLayout(this);root.addView(adminRow);
            try {
                if(!mvpProfile()) software=SoftwareUpdateClient.load(this,delivery);
                if(software!=null){
                    Button softwareButton=new Button(this);
                    softwareButton.setText("Software updates");adminRow.addView(softwareButton);
                    softwareButton.setOnClickListener(v->showSoftware());
                }
            }catch(Exception refused){Log.w("StoredHarness","software_configuration_refused");}
            Button administration=new Button(this);administration.setText(getString(R.string.mvp_administration));adminRow.addView(administration);
            administration.setOnClickListener(v->startActivity(new android.content.Intent(this,org.kiosk.harness.admin.AdminActivity.class)));
            Button resync=new Button(this);resync.setText(getString(R.string.mvp_resync));root.addView(resync);
            resync.setOnClickListener(v->{if(!busy)network.execute(()->{try{delivery.fullResync();nativeStatus(getString(R.string.mvp_capture_discarded));ui.post(()->scheduleDelivery(0));}catch(Exception unavailable){nativeStatus(getString(R.string.mvp_capture_busy));}});});
            Button confirmTime=new Button(this);confirmTime.setText(getString(R.string.mvp_confirm_time));root.addView(confirmTime);
            confirmTime.setOnClickListener(v->new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_confirm_time_title))
                .setMessage(getString(R.string.mvp_confirm_time_help))
                .setNegativeButton(getString(R.string.mvp_cancel),null).setPositiveButton(getString(R.string.mvp_confirm),(d,w)->network.execute(()->{try{delivery.confirmClock();nativeStatus(getString(R.string.mvp_confirm_time_ok));ui.post(()->scheduleDelivery(0));}catch(Exception e){nativeStatus(getString(R.string.mvp_confirm_time_error));}})).show());
            reenroll.setOnClickListener(v->{if(delivery.confirmed())new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_explicit_reenrollment))
                .setMessage(getString(R.string.mvp_reenroll_help))
                .setNegativeButton(getString(R.string.mvp_cancel),null).setPositiveButton(getString(R.string.mvp_confirm),(d,w)->network.execute(()->{try{delivery.reenroll();delivery.authorize();nativeStatus(getString(R.string.mvp_waiting_approval_code, delivery.humanCode()));ui.post(()->{showPairing();scheduleDelivery(0);});}catch(Exception e){nativeStatus(getString(R.string.mvp_reenroll_refused));}})).show();});
            if (mvpProfile()) arrangeMvpActions(nativeControls, nativeMore, adminRow,
                reenroll, administration, resync, confirmTime);
        }
        LinearLayout controls=new LinearLayout(this);installA=new Button(this);installB=new Button(this);
        installA.setText("Install / resume A");installB.setText("Install / resume B");controls.addView(installA);controls.addView(installB);
        if(!mvpProfile()) root.addView(controls);
        LinearLayout modes=new LinearLayout(this);kiosk=new Button(this);tv=new Button(this);kiosk.setText("Kiosk mode");tv.setText("TV mode");modes.addView(kiosk);modes.addView(tv);
        if(!mvpProfile()) root.addView(modes);
        frame=new FrameLayout(this);message=new TextView(this);message.setGravity(Gravity.CENTER);frame.addView(message,new FrameLayout.LayoutParams(-1,-1));root.addView(frame,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(root);
        try{store=new FixturePublicationStore(configuredRoot==null?getFilesDir().getCanonicalFile().toPath().resolve("fixture-publications"):configuredRoot,faults,admissionVerifiers);}
        catch(IOException unavailable){state="failed";message.setText(getString(R.string.mvp_offline_storage_unavailable));controls(false);update();return;}
        root.setOnApplyWindowInsetsListener((v,insets)->{var b=insets.getInsets(WindowInsets.Type.systemBars());v.setPadding(b.left,b.top,b.right,b.bottom);return insets;});
        installA.setOnClickListener(v->install("A"));installB.setOnClickListener(v->install("B"));
        kiosk.setOnClickListener(v->{
            DeliveryDiagnostics.record(this, DeliveryDiagnostics.Event.MODE_SELECTED, DeliveryDiagnostics.Reason.KIOSK);
            chooseMode("kiosk");
        });
        tv.setOnClickListener(v->{
            DeliveryDiagnostics.record(this, DeliveryDiagnostics.Event.MODE_SELECTED, DeliveryDiagnostics.Reason.TV);
            chooseMode("tv");
        });
        startup();
        if(delivery!=null){deliveryRetry=this::syncServer;scheduleDelivery(0);}
        scheduleSoftware(0);
    }

    private void arrangeMvpActions(LinearLayout controls, LinearLayout more, LinearLayout admin,
            Button reenroll, Button administration, Button resync, Button confirmTime) {
        int position = root.indexOfChild(controls);
        root.removeView(controls);
        root.removeView(more);
        root.removeView(admin);
        root.removeView(resync);
        root.removeView(confirmTime);
        controls.removeView(reenroll);
        admin.removeView(administration);
        controls.setOrientation(LinearLayout.VERTICAL);
        more.setOrientation(LinearLayout.VERTICAL);
        controls.addView(administration);
        more.addView(reenroll);
        more.addView(resync);
        more.addView(confirmTime);
        Button advanced = new Button(this);
        advanced.setText(R.string.mvp_advanced_show);
        advanced.setOnClickListener(v -> {
            boolean show = more.getVisibility() != View.VISIBLE;
            more.setVisibility(show ? View.VISIBLE : View.GONE);
            advanced.setText(show ? R.string.mvp_advanced_hide : R.string.mvp_advanced_show);
        });
        controls.addView(advanced);
        controls.addView(more);
        more.setVisibility(View.GONE);
        for (LinearLayout group : new LinearLayout[]{controls, more}) {
            for (int i = 0; i < group.getChildCount(); i++) {
                if (group.getChildAt(i) instanceof Button) {
                    Button button = (Button) group.getChildAt(i);
                    button.setAllCaps(false);
                    button.setLayoutParams(new LinearLayout.LayoutParams(-1, -2));
                }
            }
        }
        android.widget.ScrollView scroll = new android.widget.ScrollView(this) {
            @Override protected void onMeasure(int width, int height) {
                int limit = getResources().getDisplayMetrics().heightPixels * 55 / 100;
                int available = MeasureSpec.getSize(height);
                if (MeasureSpec.getMode(height) != MeasureSpec.UNSPECIFIED) limit = Math.min(limit, available);
                super.onMeasure(width, MeasureSpec.makeMeasureSpec(limit, MeasureSpec.AT_MOST));
            }
        };
        scroll.addView(controls);
        root.addView(scroll, position, new LinearLayout.LayoutParams(-1, -2));
    }

    private String retainedSoftwareMarker(){
        return active!=null && hadReady && "ready".equals(state) && visible!=null
                && visibleMode!=null ? visible+":"+visibleMode : null;
    }

    private void scheduleSoftware(long delay){
        if(software!=null && !closed && !closing){
            ui.removeCallbacks(softwarePoll);
            ui.postDelayed(softwarePoll,delay);
        }
    }

    private void checkSoftware(){
        if(software==null || closed || closing)return;
        if(softwareBusy){scheduleSoftware(1000);return;}
        softwareBusy=true;
        String marker=retainedSoftwareMarker();
        softwareWorker.execute(()->{
            String failure="";
            try{software.check(marker);}
            catch(Exception unavailable){failure="Software update unavailable. The display is unchanged.";}
            String result=failure;
            ui.post(()->{if(!closed&&!closing){softwareBusy=false;softwareMessage=result;scheduleSoftware(15000);}});
        });
    }

    private void showSoftware(){
        if(software==null || closed || closing)return;
        var view=software.view();
        var dialog=new android.app.AlertDialog.Builder(this).setTitle("Software update")
                .setMessage(softwareMessage.isEmpty()?view.text():softwareMessage)
                .setNegativeButton("Close",null);
        if(!softwareBusy && view.action()==SoftwareUpdateClient.Action.INSTALL && softwareMessage.isEmpty()){
            dialog.setMessage("Install verified version "+view.version()+"? Android will ask for system approval.");
            if(software.installationSourceAllowed()){
                dialog.setPositiveButton("Install",(d,w)->requestSoftware(view.version(),false));
            }else{
                dialog.setPositiveButton("Open Android settings",(d,w)->software.showInstallationSourceSettings(this));
            }
        }else if(!softwareBusy && view.action()==SoftwareUpdateClient.Action.CONSENT){
            dialog.setPositiveButton("Continue in Android",(d,w)->requestSoftware("",true));
            dialog.setNeutralButton("Cancel update",(d,w)->ui.postDelayed(()->{
                try{software.cancelSystemReview(this);scheduleSoftware(0);}
                catch(Exception refused){nativeStatus("Software cancellation unavailable.");}
            },250));
        }else{
            dialog.setPositiveButton(getString(R.string.mvp_check),(d,w)->scheduleSoftware(0));
        }
        dialog.show();
    }

    private void requestSoftware(String version,boolean platformReview){
        if(softwareBusy || closed || closing)return;
        String marker=retainedSoftwareMarker();
        softwareBusy=true;
        softwareWorker.execute(()->{
            try{
                var approval=platformReview?software.approveSystemReview():software.authorize(version,marker);
                ui.postDelayed(()->{
                    if(closed||closing)return;
                    try{
                        if(!platformReview && !Objects.equals(marker,retainedSoftwareMarker()))
                            throw new IOException("retained_display_changed");
                        software.launch(this,approval);
                        softwareMessage="";
                        nativeStatus(platformReview?"Confirm the update in Android.":"Use Software updates to open Android confirmation.");
                    }catch(Exception refused){
                        softwareMessage="Software update action refused. The display is unchanged.";
                        nativeStatus(softwareMessage);
                    }finally{softwareBusy=false;scheduleSoftware(500);}
                },250);
            }catch(Exception refused){
                ui.post(()->{if(!closed&&!closing){
                    softwareBusy=false;softwareMessage="Software update action refused. The display is unchanged.";
                    nativeStatus(softwareMessage);scheduleSoftware(500);
                }});
            }
        });
    }
    private void choosePublisherRoot(){
        if(delivery==null||!delivery.confirmed()){nativeStatus(getString(R.string.mvp_publisher_needs_site));return;}
        Intent pick=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/json");
        startActivityForResult(pick,PICK_PUBLISHER_ROOT);
    }
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==PICK_BOOTSTRAP){
            String expected=pickedBootstrapOrigin;
            pickedBootstrapOrigin=null;
            if(result==RESULT_OK&&data!=null&&data.getData()!=null&&delivery!=null&&!delivery.confirmed()){
                Uri document=data.getData();
                network.execute(()->readBootstrap(document,expected));
            }
            return;
        }
        if(request!=PICK_PUBLISHER_ROOT||result!=RESULT_OK||data==null||data.getData()==null)return;
        try(InputStream in=getContentResolver().openInputStream(data.getData())){
            if(in==null)throw new IOException("publisher_public_missing");
            JSONObject value=new JSONObject(new String(LocalView.readBounded(in,65536),StandardCharsets.UTF_8));
            String spki=value.getString("root_spki"),fingerprint=value.getString("root_sha256");
            android.widget.EditText typed=new android.widget.EditText(this);typed.setSingleLine(true);
            typed.setHint("64 hex publisher root SHA-256");
            new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_publisher_set_root))
                .setMessage(getString(R.string.mvp_publisher_confirm_root))
                .setView(typed).setNegativeButton(getString(R.string.mvp_cancel),null)
                .setPositiveButton(getString(R.string.mvp_confirm),(d,w)->network.execute(()->{
                    try{
                        String supplied=typed.getText().toString().replace(":","").replace(" ","").trim().toLowerCase(Locale.ROOT);
                        delivery.confirmPublisherRoot(spki,supplied);
                        nativeStatus(getString(R.string.mvp_publisher_root_ok));
                    }catch(Exception e){nativeStatus(getString(R.string.mvp_publisher_root_refused, e.getMessage()));}
                })).show();
        }catch(Exception e){nativeStatus(getString(R.string.mvp_publisher_file_refused));}
    }
    private void nativeStatus(String text){ui.post(()->{if(!closed&&deliveryStatus!=null)deliveryStatus.setText(text);});}
    private void connectServer(){
        if(delivery.joinPending()){
            new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_continue_connecting))
                .setMessage(getString(R.string.mvp_connect_pending_help))
                .setNegativeButton(getString(R.string.mvp_cancel),null)
                .setPositiveButton(getString(R.string.mvp_check), (d,w)->scheduleDelivery(0))
                .setNeutralButton(getString(R.string.mvp_start_fresh),(d,w)->network.execute(()->{
                    try{
                        String completed=delivery.discardExpiredJoin();
                        ui.post(()->{if(!closed&&!closing){if(completed.isEmpty())connectServer();else joined(completed);}});
                    }catch(Exception e){nativeStatus(getString(R.string.mvp_pending_unavailable));}
                })).show();
            return;
        }
        if(discovery!=null)discovery.close();
        discovery=new org.kiosk.harness.discovery.DiscoveryDialog(this,this::confirmServer);
        discovery.show(delivery.trustedOrigin());
    }
    private void chooseBootstrap(String expectedOrigin){
        if(delivery==null||delivery.confirmed())return;
        Intent pick=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
            .setType("application/json");
        try{
            pickedBootstrapOrigin=expectedOrigin;
            startActivityForResult(pick,PICK_BOOTSTRAP);
        }catch(android.content.ActivityNotFoundException unavailable){
            pickedBootstrapOrigin=null;
            nativeStatus(getString(R.string.mvp_no_document_picker));
        }
    }

    private void readBootstrap(Uri document,String expectedOrigin){
        if(!"content".equals(document.getScheme())){
            nativeStatus(getString(R.string.mvp_pick_bootstrap));
            return;
        }
        try(InputStream input=getContentResolver().openInputStream(document)){
            if(input==null)throw new IOException("bootstrap_missing");
            byte[] bytes=LocalView.readBounded(input,16384);
            ui.post(()->inspectBootstrap(bytes,expectedOrigin));
        }catch(Exception unavailable){
            nativeStatus(getString(R.string.mvp_bad_bootstrap_file));
        }
    }

    private void confirmServer(String origin){
        if(delivery.confirmed()&&!delivery.trustedOrigin().equals(origin)){nativeStatus(getString(R.string.mvp_origin_mismatch));return;}
        if(delivery.confirmed()){network.execute(()->{try{if(!delivery.enrolled()){delivery.authorize();nativeStatus(getString(R.string.mvp_waiting_approval_code, delivery.humanCode()));ui.post(()->{showPairing();scheduleDelivery(0);});}else nativeStatus(getString(R.string.mvp_already_enrolled));}catch(Exception e){nativeStatus(getString(R.string.mvp_enrollment_unavailable));}});return;}
        showJoinWizard(origin);
    }

    private void showJoinWizard(String origin){
        showJoinWizard(origin, "");
    }

    private void showJoinWizard(String origin,String notice){
        if(closed||closing||delivery.confirmed())return;
        new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_connect_device))
            .setMessage(origin+"\n"+notice+getString(R.string.mvp_join_help))
            .setPositiveButton(getString(R.string.mvp_show_qr_code),(d,w)->startJoin(origin))
            .setNeutralButton(getString(R.string.mvp_public_bootstrap),(d,w)->useLegacyBootstrap(origin))
            .setNegativeButton(getString(R.string.mvp_cancel),null).show();
    }

    private void startJoin(String origin){
        if(closed||closing||delivery.confirmed())return;
        int attempt=joinGeneration.incrementAndGet();
        float density=getResources().getDisplayMetrics().density;
        int pad=Math.round(16*density), qrSize=Math.round(190*density);
        LinearLayout content=new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(pad,pad,pad,pad);
        TextView instructions=new TextView(this);
        instructions.setText(getString(R.string.mvp_preparing_join));
        instructions.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        content.addView(instructions);
        FrameLayout qrHost=new FrameLayout(this);
        qrHost.setVisibility(View.GONE);
        var qrLayout=new LinearLayout.LayoutParams(qrSize,qrSize);
        qrLayout.gravity=Gravity.CENTER_HORIZONTAL;
        content.addView(qrHost,qrLayout);
        TextView digits=new TextView(this);
        digits.setTextSize(25);
        digits.setTypeface(android.graphics.Typeface.MONOSPACE);
        digits.setGravity(Gravity.CENTER_HORIZONTAL);
        digits.setSaveEnabled(false);
        content.addView(digits);
        ScrollView scroll=new ScrollView(this);
        scroll.addView(content);
        var progress=new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_connect_device))
            .setView(scroll)
            .setNegativeButton(getString(R.string.mvp_cancel),(d,w)->joinGeneration.incrementAndGet()).create();
        progress.setOnCancelListener(d->joinGeneration.incrementAndGet());
        progress.setOnDismissListener(d->{
            ui.removeCallbacksAndMessages(progress);
            digits.setText("");
            qrHost.removeAllViews();
        });
        progress.show();
        String label=Build.MODEL.replaceAll("[^A-Za-z0-9 ._-]","_").trim();
        if(label.length()>48)label=label.substring(0,48).trim();
        String deviceLabel=label.isEmpty()?"Android display":label;
        network.execute(()->{
            try{
                var profile=JoinOnboarding.connect(origin,deviceLabel,
                    ()->closed||closing||joinGeneration.get()!=attempt,pending->ui.post(()->{
                        long remaining=pending.expires*1000L-System.currentTimeMillis();
                        if(closed||closing||joinGeneration.get()!=attempt||!progress.isShowing()||remaining<=0)return;
                        instructions.setText(getString(R.string.mvp_scan_or_enter_join));
                        digits.setText(pending.displayCode);
                        try{
                            QrCodeView qr=new QrCodeView(this,pending.qr);
                            qr.setContentDescription(getString(R.string.mvp_join_qr_accessible));
                            qrHost.addView(qr,new FrameLayout.LayoutParams(-1,-1));
                            qrHost.setVisibility(View.VISIBLE);
                        }catch(RuntimeException unavailable){
                            instructions.setText(getString(R.string.mvp_enter_join));
                        }
                        ui.postDelayed(()->{
                            digits.setText("");
                            qrHost.removeAllViews();
                            qrHost.setVisibility(View.GONE);
                            instructions.setText(getString(R.string.mvp_join_expired));
                        },progress,remaining);
                    }));
                ui.post(()->{
                    if(!closed&&!closing&&joinGeneration.get()==attempt){
                        progress.dismiss();
                        chooseJoinAction(profile);
                    }
                });
            }catch(Exception refusal){
                ui.post(()->{
                    if(!closed&&!closing&&joinGeneration.get()==attempt){
                        progress.dismiss();
                        String reason=JoinOnboarding.SLOTS_FULL.equals(refusal.getMessage())
                            ? getString(R.string.mvp_join_slots_full)
                            : getString(R.string.mvp_join_refused);
                        showJoinWizard(origin,reason+"\n\n");
                    }
                });
            }
        });
    }

    private void chooseJoinAction(JoinOnboarding.Profile profile){
        List<String> actions=new ArrayList<>(),labels=new ArrayList<>();
        if(profile.allows("login")){actions.add("login");labels.add(getString(R.string.mvp_join_signin_as, profile.account));}
        if(profile.allows("kiosk")){actions.add("kiosk");labels.add(getString(R.string.mvp_join_kiosk));}
        if(profile.allows("tv")){actions.add("tv");labels.add(getString(R.string.mvp_join_tv));}
        new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_verified_group, profile.group))
            .setItems(labels.toArray(new String[0]),(d,index)->network.execute(()->{
                try{
                    String action=delivery.registerJoin(profile,actions.get(index));
                    ui.post(()->joined(action));
                }catch(Exception unavailable){
                    nativeStatus(getString(R.string.mvp_join_approval_unavailable));
                    if(delivery.joinPending())ui.post(()->scheduleDelivery(10000));
                }
            })).setNegativeButton(getString(R.string.mvp_cancel),null).show();
    }

    private void joined(String action){
        if(closed||closing)return;
        if("login".equals(action)){
            startActivity(new Intent(this,org.kiosk.harness.admin.AdminActivity.Maintenance.class));
        }else{
            chooseMode(action);
        }
        nativeStatus(getString(R.string.mvp_joined));
        scheduleDelivery(0);
    }

    private void useLegacyBootstrap(String origin){
        try {
            byte[] bytes=org.kiosk.harness.core.LocalView.readBounded(getAssets().open(getString(R.string.delivery_bootstrap_asset)),16384);
            inspectBootstrap(bytes,origin);
        }catch(IOException unavailable){
            chooseBootstrap(origin);
        }
    }

    private void inspectBootstrap(byte[] bytes,String expectedOrigin){
        if(closed||closing||delivery.confirmed())return;
        try {
            var b=org.kiosk.harness.delivery.DeliveryProtocol.bootstrap(bytes,System.currentTimeMillis()/1000);
            if(expectedOrigin!=null&&!b.origin().equals(expectedOrigin)){nativeStatus(getString(R.string.mvp_bootstrap_mismatch));return;}
            String caFp=b.caFingerprint(),inputDigest=org.kiosk.harness.delivery.DeliveryProtocol.bootstrapDigest(bytes);
            new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_confirm_bootstrap))
                .setMessage("Server: "+b.origin()+"\nGroup: "+b.group()+"\nServer ID: "+b.server()
                    +"\nGroup key SHA256:\n"+b.keyId()+"\nTLS root CA SHA256:\n"+caFp
                    +"\nBootstrap file SHA256:\n"+inputDigest
                    +"\n\nCompare the bootstrap file SHA256 (or at least both fingerprints) with the value supplied through a separate trusted channel. A value shown only on this screen authenticates nothing."
                    +"\n\nThis pilot trust is a one-time local enrollment, not a general trust-installation mechanism.")
                .setNegativeButton(getString(R.string.mvp_cancel),null).setPositiveButton(getString(R.string.mvp_confirm),(dialog,which)->network.execute(()->{try{delivery.confirm(bytes);delivery.authorize();nativeStatus(getString(R.string.mvp_waiting_approval_code, delivery.humanCode()));ui.post(()->{showPairing();scheduleDelivery(0);});}catch(Exception e){nativeStatus(getString(R.string.mvp_bootstrap_refused));}})).show();
        }catch(Exception e){nativeStatus(getString(R.string.mvp_bootstrap_unavailable));}
    }
    /** Manual same-anchor renewal of locally delivered public configuration; never a trust or time shortcut. */
    private void renewBootstrap(){
        if(delivery==null||closed||closing)return;
        network.execute(()->{
            try{
                byte[] bytes=org.kiosk.harness.core.LocalView.readBounded(getAssets().open("delivery-bootstrap-renewal.json"),16384);
                var facts=delivery.inspectRenewal(bytes);
                ui.post(()->{
                    if(closed||closing)return;
                    String message="Unsigned public configuration, not new signed authority.\n\n"
                        +"Bootstrap ID: "+facts.bootstrapId()+"\nOrigin: "+facts.origin()+"\nGroup: "+facts.group()
                        +"\nServer ID: "+facts.server()+"\nGroup key SHA256:\n"+facts.keyId()
                        +"\nRenewal input SHA256:\n"+org.kiosk.harness.delivery.DeliveryProtocol.bootstrapDigest(bytes)
                        +"\n\nIssued: "+java.time.Instant.ofEpochSecond(facts.issued())+"\nExpires: "+java.time.Instant.ofEpochSecond(facts.expires())
                        +"\nDevice time: "+java.time.Instant.ofEpochSecond(facts.deviceTime())
                        +(facts.unchanged()?"\n\nThis exact input is already accepted; confirming makes no change.":"")
                        +"\n\nConfirm the device date and time against an independent trusted clock before renewing. This does not confirm uncertain-boot time; use Confirm device time separately before network use.";
                    new android.app.AlertDialog.Builder(this).setTitle(getString(R.string.mvp_renew_title))
                        .setMessage(message).setNegativeButton(getString(R.string.mvp_cancel),null)
                        .setPositiveButton(getString(R.string.mvp_renew),(dialog,which)->network.execute(()->{
                            try{var saved=delivery.renew(bytes,true);
                                nativeStatus(saved.unchanged()?getString(R.string.mvp_renew_no_change):getString(R.string.mvp_renew_ok));
                                ui.post(()->scheduleDelivery(0));
                            }catch(Exception refused){nativeStatus(getString(R.string.mvp_renew_refused));}
                        })).show();
                });
            }catch(Exception refused){nativeStatus(getString(R.string.mvp_renew_unavailable));}
        });
    }
    private String pollEnrollment()throws Exception {
        String result=delivery.poll();
        if("approved".equals(result)){
            nativeStatus(getString(R.string.mvp_approved_sync));
            ui.post(()->{updatePairing();scheduleDelivery(0);});
        }else if("pending".equals(result)){
            nativeStatus(getString(R.string.mvp_waiting_approval_code, delivery.humanCode()));
            ui.post(this::showPairing);
        }else{
            nativeStatus("denied".equals(result)?getString(R.string.mvp_pairing_denied):getString(R.string.mvp_pairing_expired));
            ui.post(this::updatePairing);
        }
        return result;
    }
    /** Displays the exact locally generated QR/manual code for the current pending request. */
    private void showPairing(){
        if(delivery==null||closed||closing)return;
        if(pairing!=null&&!pairing.closed()){updatePairing();return;}
        closePairing();
        String payload;long expires;
        try{payload=delivery.pairingPayload();expires=delivery.pendingExpiresAt();}catch(Exception unavailable){return;}
        if(payload.isEmpty())return;
        pairing=new org.kiosk.harness.pairing.PairingDialog(this,new org.kiosk.harness.pairing.PairingDialog.Actions(){
            @Override public void cancelRequest(){
                network.execute(()->{
                    try{delivery.cancelPending();}
                    catch(Exception refused){nativeStatus(getString(R.string.mvp_pairing_cancel_refused));}
                    ui.post(()->{updatePairing();if(!closed&&!closing&&!delivery.enrolled())scheduleDelivery(60000);});
                });
            }
            @Override public void refresh(){scheduleDelivery(0);}
        });
        pairing.show();
        updatePairing();
        ui.removeCallbacks(pairingTick);ui.postDelayed(pairingTick,5000);
    }
    private void updatePairing(){
        if(pairing==null)return;
        if(closed||closing||delivery==null||pairing.closed()){closePairing();return;}
        try{
            if(delivery.enrolled()){pairing.setStatus(getString(R.string.mvp_approved_credential_saved));closePairing();return;}
            String payload=delivery.pairingPayload();
            if(payload.isEmpty()){
                String reason=delivery.pairingState();
                if("denied".equals(reason))nativeStatus(getString(R.string.mvp_pairing_denied));
                else if("expired".equals(reason))nativeStatus(getString(R.string.mvp_pairing_code_expired));
                else if("cancelled".equals(reason))nativeStatus(getString(R.string.mvp_pairing_cancelled));
                else nativeStatus(getString(R.string.mvp_pairing_absent));
                closePairing();return;
            }
            if(!pairing.update(payload,delivery.pendingExpiresAt(),System.currentTimeMillis()/1000)){
                nativeStatus(getString(R.string.mvp_pairing_code_expired));
                closePairing();return;
            }
            pairing.setStatus(getString(R.string.mvp_pairing_pending));
        }catch(Exception unavailable){closePairing();}
    }
    private void closePairing(){ui.removeCallbacks(pairingTick);if(pairing!=null){pairing.close();pairing=null;}}
    private void scheduleDelivery(long delay){if(!closed&&!closing&&deliveryRetry!=null){ui.removeCallbacks(deliveryRetry);ui.postDelayed(deliveryRetry,delay);}}
    private void finishDelivery(boolean success){scheduleDelivery(Math.max(deliverySchedule.finish(success),delivery==null?0:delivery.transferRetryMillis()));}
    private void syncServer(){
        if(delivery==null||closed||closing)return;
        if(busy){scheduleDelivery(1000);return;}if(!deliverySchedule.begin())return;
        String locallyComplete=active!=null?visible:null;
        network.execute(()->{try{
            if(!delivery.confirmed()){ui.post(()->finishDelivery(true));return;}
            if(delivery.joinPending()){
                String action=delivery.resumeJoin();
                ui.post(()->{finishDelivery(true);joined(action);});
                return;
            }
            if(!delivery.enrolled()){
                // The same persisted enrollment request recovers an authorize response lost before saving its code.
                // A denied, expired or cancelled request waits for the explicit Re-enroll action instead of repeating.
                if(delivery.humanCode().isEmpty()&&!delivery.pairingBlocked())delivery.authorize();
                if(delivery.humanCode().isEmpty()){ui.post(()->{updatePairing();deliverySchedule.finish(false);scheduleDelivery(delivery.pairingBlocked()?60000:10000);});return;}
                String result=pollEnrollment();
                if(!delivery.enrolled()){boolean waiting="pending".equals(result);
                    ui.post(()->{deliverySchedule.finish(waiting);scheduleDelivery(waiting?10000:60000);});return;}
            }
            try{delivery.flush();}catch(Exception pending){nativeStatus(getString(R.string.mvp_ready_deferred));}
            var page=delivery.downloadPage(locallyComplete);
            if(page!=null){
                if(page.admission()==null){
                    String mode=delivery.assignedMode(locallyComplete,visibleMode==null?"tv":visibleMode);
                    ui.post(()->{if(!mode.equals(visibleMode))chooseMode(mode);
                        else if(hadReady&&active!=null)network.execute(()->{try{delivery.queueReady(locallyComplete,mode,session);delivery.flush();}catch(Exception pending){nativeStatus(getString(R.string.mvp_ready_receipt_retained));}});
                        finishDelivery(true);});
                    nativeStatus(getString(R.string.mvp_release_current));return;
                }
                final var pageResult=page;
                ui.post(()->{if(closed||closing||!installPage(pageResult)){finishDelivery(false);}});
                nativeStatus(getString(R.string.mvp_release_checking));return;
            }
            var downloaded=delivery.download(locallyComplete);
            if(downloaded==null){String mode=delivery.assignedMode(locallyComplete,visibleMode==null?"tv":visibleMode);
                ui.post(()->{if(!mode.equals(visibleMode))chooseMode(mode);
                    else if(hadReady&&active!=null)network.execute(()->{try{delivery.queueReady(locallyComplete,mode,session);delivery.flush();}catch(Exception pending){nativeStatus(getString(R.string.mvp_ready_receipt_retained));}});
                    finishDelivery(true);});nativeStatus(getString(R.string.mvp_content_current));return;}
            ui.post(()->{if(closed||closing||!installPrepared(downloaded.capture(),downloaded.request())){try{downloaded.capture().close();}catch(Exception ignored){}finishDelivery(false);}});
            nativeStatus(getString(R.string.mvp_candidate_checking));
        }catch(Exception e){
            DeliveryDiagnostics.record(this, DeliveryDiagnostics.Event.SYNC_FAILED,
                    e instanceof java.net.SocketException || e instanceof java.net.SocketTimeoutException
                            ? DeliveryDiagnostics.Reason.NETWORK : null);
            String reason=String.valueOf(e.getMessage());
            Log.w("StoredHarness","sync:"+reason);
            String recovery=delivery.credentialRecovery();
            if("authority_expired".equals(recovery)||"authority_expired".equals(reason)||"authority_window_refused".equals(reason))
                nativeStatus(getString(R.string.mvp_authority_expired));
            else if("credential_revoked".equals(recovery)||"invalid_credential".equals(reason))
                nativeStatus(getString(R.string.mvp_access_revoked));
            else if("credential_expired".equals(recovery)||"credential_expired".equals(reason))
                nativeStatus(getString(R.string.mvp_access_expired));
            else if(Set.of("unsupported_display_profile","display_assignment_refused").contains(reason))nativeStatus(getString(R.string.mvp_profile_refused));
            else if("display_profile_conflict".equals(reason))nativeStatus(getString(R.string.mvp_profile_conflict));
            else nativeStatus(getString(R.string.mvp_update_pending));
            ui.post(()->finishDelivery(false));}});
    }
    private long begin(){
        busy=true;long current=++token;state="loading";controls(false);
        message.setText(getString(R.string.mvp_verify_offline));if(active==null)message.setVisibility(View.VISIBLE);
        arm(current);update();return current;
    }
    private void arm(long current){
        if(watchdog!=null)ui.removeCallbacks(watchdog);
        watchdog=()->{if(alive(current)){++token;failed("startup_timeout",true);}};
        ui.postDelayed(watchdog,HarnessActivity.STARTUP_MS);
    }
    private boolean alive(long current){return !closed&&!closing&&token==current;}
    private void startup(){
        long current=begin();
        worker.execute(()->{
            try {
                long deadline=SystemClock.elapsedRealtime()+HarnessActivity.STARTUP_MS;
                while(alive(current)){
                    try{
                        var initial=store.startup();
                        if(delivery!=null&&!initial.choices().isEmpty()){
                            String configured=delivery.startupMode(initial.choices().get(0).id(),initial.mode());
                            if(!configured.equals(initial.mode()))store.selectMode(configured,FixturePublicationStore.NONE);
                        }
                        var startup=store.startup();String mode=startup.mode();List<FixturePublicationStore.Selection> saved=startup.choices();
                        ui.post(()->{
                            if(!alive(current))return;selectedMode=mode;choices=saved;choiceIndex=0;
                            if(saved.isEmpty())failed("no_saved_publication",false);else prepare(saved.get(choiceIndex++),current);
                        });return;
                    }catch(IOException busy){
                        if(!"store_busy".equals(busy.getMessage())||SystemClock.elapsedRealtime()>=deadline)throw busy;
                        // Activity recreation can overlap the previous worker closing its lease.
                        // Bounded by the existing startup watchdog; never restarts a renderer/process.
                        Thread.sleep(25);
                    }
                }
            }catch(Exception e){postFailure(current,"saved_publication_refused");}
        });
    }
    /** Only native fixed buttons/tests invoke this; no Intent/path/URI selection or fault extras. */
    void install(String key){
        if(busy||closed||closing)return;
        var fixture=PublicationFixtures.key(key);long current=begin();choices=List.of();
        worker.execute(()->{
            try {
                String mode=store.selectedMode();
                var result=store.install(key,new FixtureAssetSource(getAssets(),fixture,false,packageAssetReads),new FixtureAssetSource(getAssets(),fixture,true,assetReads),new FixtureAssetSource(getAssets(),fixture,"kiosk",assetReads),mode,point->{if(!alive(current))throw new IOException("cancelled");});
                ui.post(()->{if(alive(current)){selectedMode=mode;prepare(result,current);}});
            }catch(Exception e){postFailure(current,"candidate_storage_refused");}
        });
    }
    void chooseMode(String mode){
        PublicationFixtures.mode(mode);if(busy||closed||closing)return;
        long current=begin();choices=List.of();
        worker.execute(()->{
            try{
                if(delivery!=null&&visible!=null&&!delivery.modeAllowed(visible,mode))throw new IOException("assigned_mode_required");
                var selection=store.selectMode(mode,point->{if(!alive(current))throw new IOException("cancelled");});
                ui.post(()->{if(alive(current)){selectedMode=mode;if(selection==null)failed("no_saved_publication",false);else prepare(selection,current);}});
            }catch(Exception e){postFailure(current,"mode_preparation_refused");}
        });
    }
    /** Native development caller only. true transfers capture ownership; false leaves it with caller. */
    boolean installDevelopment(CapturedCandidate capture,DevelopmentPlaybackAuthority.Permit permit,CapturedCandidate.Budget budget){
        if(busy||closed||closing)return false;
        long current=begin();choices=List.of();
        try{worker.execute(new DevelopmentJob(capture,permit,budget,current));return true;}
        catch(RejectedExecutionException rejected){failed("development_worker_unavailable",false);return false;}
    }
    private final class DevelopmentJob implements Runnable {
        final CapturedCandidate capture;final DevelopmentPlaybackAuthority.Permit permit;final CapturedCandidate.Budget budget;final long current;
        final java.util.concurrent.atomic.AtomicBoolean claimed=new java.util.concurrent.atomic.AtomicBoolean();
        DevelopmentJob(CapturedCandidate c,DevelopmentPlaybackAuthority.Permit p,CapturedCandidate.Budget b,long token){capture=c;permit=p;budget=b;current=token;}
        void abandon(){if(claimed.compareAndSet(false,true))try{capture.close();}catch(Exception e){Log.w("StoredHarness","capture_cleanup_failed");}}
        public void run(){
            if(!claimed.compareAndSet(false,true))return;
            try(capture){
                var result=store.installDevelopment(capture,permit,budget,point->{if(!alive(current))throw new IOException("cancelled");});
                ui.post(()->{if(alive(current)){selectedMode=store.modeOrInvalid();prepare(result,current);}});
            }catch(Exception failure){postFailure(current,"development_candidate_refused");}
        }
    }
    /** Native typed caller only; no path/Intent/page importer or authority parameter. */
    boolean installPrepared(CapturedCandidate capture,PreparedAdmission.Request request){
        if(busy||closed||closing)return false;long current=begin();choices=List.of();
        try{worker.execute(new PreparedJob(capture,request,current));return true;}
        catch(RejectedExecutionException rejected){failed("admission_worker_unavailable",false);return false;}
    }
    private final class PreparedJob implements Runnable {
        final CapturedCandidate capture;final PreparedAdmission.Request request;final long current;
        final java.util.concurrent.atomic.AtomicBoolean claimed=new java.util.concurrent.atomic.AtomicBoolean();
        PreparedJob(CapturedCandidate c,PreparedAdmission.Request r,long token){capture=c;request=r;current=token;}
        void abandon(){if(claimed.compareAndSet(false,true))try{capture.close();}catch(Exception e){Log.w("StoredHarness","capture_cleanup_failed");}}
        public void run(){
            if(!claimed.compareAndSet(false,true))return;
            boolean admitted=false;
            try(capture){var result=store.installPrepared(capture,request,point->{if(!alive(current))throw new IOException("cancelled");});
                admitted=true;
                if(delivery!=null){String mode=delivery.assignedMode(result.id(),result.view().mode);if(!mode.equals(result.view().mode))result=store.selectMode(mode,point->{if(!alive(current))throw new IOException("cancelled");});}
                final var preparedResult=result;
                if(delivery!=null)delivery.admissionResult(request,true);
                ui.post(()->{if(alive(current)){selectedMode=store.modeOrInvalid();prepare(preparedResult,current);}});
            }catch(Exception failure){if(delivery!=null)delivery.admissionFailure(request,failure);postFailure(current,"local_admission_refused");}
            finally{boolean success=admitted;if(delivery!=null)ui.post(()->finishDelivery(success));}
        }
    }
    boolean installPage(DeliveryClient.PageDownload page){
        if(busy||closed||closing)return false;
        long current=begin();
        choices=List.of();
        if(active!=null&&active.isFeed()){
            // The operator owns the old screen until its form or manual player
            // yields. Do not start the store's activation transaction yet.
            if(watchdog!=null)ui.removeCallbacks(watchdog);
            awaitingFeedBoundary=true;
            awaitFeedBoundary(page,current);
            return true;
        }
        return startPageJob(page,current);
    }

    private void awaitFeedBoundary(DeliveryClient.PageDownload page,long current){
        if(!alive(current))return;
        PreparedWebView prior=active;
        if(paused){
            ui.postDelayed(()->awaitFeedBoundary(page,current),500);
        }else if(prior!=null&&prior.isFeed()){
            prior.requestHandoff(snapshot->{
                if(!alive(current)||active!=prior){
                    prior.cancelHandoff();
                    return;
                }
                if(snapshot==null){
                    ui.postDelayed(()->awaitFeedBoundary(page,current),500);
                    return;
                }
                frozenFeed=prior;
                feedState=snapshot;
                awaitingFeedBoundary=false;
                arm(current);
                if(!startPageJob(page,current))finishDelivery(false);
            });
        }else{
            awaitingFeedBoundary=false;
            arm(current);
            if(!startPageJob(page,current))finishDelivery(false);
        }
    }

    private boolean startPageJob(DeliveryClient.PageDownload page,long current){
        try{worker.execute(new PageJob(page,current));return true;}
        catch(RejectedExecutionException rejected){failed("admission_worker_unavailable",false);return false;}
    }
    private final class PageJob implements Runnable {
        final DeliveryClient.PageDownload page;final long current;
        PageJob(DeliveryClient.PageDownload page,long token){this.page=page;current=token;}
        public void run(){
            boolean admitted=false;
            try{
                var result=store.installPageRelease(page.admission(),page.files(),getAssets(),
                    point->{if(!alive(current))throw new IOException("cancelled");});
                admitted=true;
                if(delivery!=null){String mode=delivery.assignedMode(result.id(),result.view().mode);
                    if(!mode.equals(result.view().mode))result=store.selectMode(mode,point->{if(!alive(current))throw new IOException("cancelled");});}
                final var prepared=result;
                ui.post(()->{if(alive(current)){selectedMode=store.modeOrInvalid();prepare(prepared,current);}});
            }catch(Exception failure){postFailure(current,"page_admission_refused");}
            finally{boolean success=admitted;ui.post(()->finishDelivery(success));}
        }
    }
    private void shutdownWorker(){if(delivery!=null)delivery.closeProgress();if(discovery!=null)discovery.close();network.shutdownNow();softwareWorker.shutdownNow();if(deliveryRetry!=null)ui.removeCallbacks(deliveryRetry);for(Runnable pending:worker.shutdownNow()){
        if(pending instanceof DevelopmentJob)((DevelopmentJob)pending).abandon();
        if(pending instanceof PreparedJob)((PreparedJob)pending).abandon();
    }}
    private void postFailure(long current,String code){
        String actual=store.modeOrInvalid();ui.post(()->{if(alive(current)){selectedMode=actual;failed(code,false);}});
    }
    private void prepare(FixturePublicationStore.Selection selection,long current){
        if(!alive(current))return;
        PreparedWebView[] owned=new PreparedWebView[1];
        try {
            owned[0]=new PreparedWebView(this,selection.view(),current,new PreparedWebView.Completion(){
                @Override public void ready(){
                    if(!alive(current)||candidate!=owned[0])return;
                    PreparedWebView old=active;active=candidate;candidate=null;visible=selection.id();visibleMode=selection.view().mode;hadReady=true;
                    if(old!=null)old.dispose();
                    frozenFeed=null;
                    feedState="null";
                    setDisplayOnly(active.isFeed()&&"tv".equals(visibleMode));
                    state="ready_receipt_pending";message.setVisibility(View.GONE);
                    if(watchdog!=null)ui.removeCallbacks(watchdog);
                    update();
                    worker.execute(()->{
                        boolean saved=false;
                        if(delivery!=null&&delivery.confirmed())try{delivery.queueReady(selection.id(),selection.view().mode,session);network.execute(()->{try{delivery.flush();nativeStatus(getString(R.string.mvp_ready_delivered));}catch(Exception pending){nativeStatus(getString(R.string.mvp_ready_queued));}});}catch(Exception queueFailure){nativeStatus(getString(R.string.mvp_ready_queue_unavailable));}
                        try{if(alive(current)){store.saveReady(selection.id(),selection.view().mode,point->{if(!alive(current))throw new IOException("cancelled");});saved=true;}}catch(Exception e){Log.w("StoredHarness","receipt_pending");}
                        boolean confirmed=saved;
                        ui.post(()->{if(alive(current)){state=confirmed?"ready":"ready_receipt_pending";done();}});
                    });
                }
                @Override public void failed(){
                    if(closed||closing)return;
                    if(active==owned[0]){
                        // Shared renderer/GPU cannot promise the old screen. No pointer rollback/restart.
                        active=null;visible=null;visibleMode=null;++token;StoredHarnessActivity.this.failed("active_renderer_failed",false);
                    }else if(candidate==owned[0]){candidate=null;StoredHarnessActivity.this.failed("candidate_renderer_failed",true);}
                }
            },factory);
            candidate=owned[0];frame.addView(candidate.browser,0,new FrameLayout.LayoutParams(-1,-1));
            if(paused)candidate.pause();
            candidate.start(feedState);
        }catch(Exception e){if(owned[0]!=null)owned[0].dispose();candidate=null;failed("engine_unavailable",true);}
    }
    private void failed(String code,boolean allowConfirmed){
        if(closed||closing)return;
        if(awaitingFeedBoundary){
            awaitingFeedBoundary=false;
            finishDelivery(false);
        }
        if(candidate!=null){candidate.dispose();candidate=null;}
        if(frozenFeed!=null){frozenFeed.cancelHandoff();frozenFeed=null;}
        feedState="null";
        if(allowConfirmed&&active==null&&!hadReady&&choiceIndex<choices.size()){
            long next=++token;arm(next);prepare(choices.get(choiceIndex++),next);return;
        }
        if(watchdog!=null)ui.removeCallbacks(watchdog);
        state=active==null?"failed":"ready_previous_retained";
        if(active==null){setDisplayOnly(false);visible=null;visibleMode=null;message.setText(mvpProfile()
            ? getString(R.string.mvp_no_saved_release)
            : "No usable saved offline publication. Use a fixed fixture button or close and explicitly relaunch.");message.setVisibility(View.VISIBLE);}
        Log.w("StoredHarness",code);done();
    }
    private void controls(boolean enabled){installA.setEnabled(enabled);installB.setEnabled(enabled);kiosk.setEnabled(enabled);tv.setEnabled(enabled);}
    private void done(){busy=false;controls(true);update();snapshot();if("ready".equals(state))scheduleSoftware(0);}
    private void update() {
        if (mvpProfile()) {
            status.setText(R.string.mvp_feed_title);
            return;
        }
        status.setText("DEVELOPMENT playback; admission unverified\nstate="+state+" selected="+selectedMode
            +"\nvisible="+(visible==null?"none":visible)+" mode="+visibleMode);
    }
    private void snapshot(){
        String actualVisible=visible,actualState=state,actualMode=visibleMode;
        worker.execute(()->{
            try{
                JSONObject record=new JSONObject().put("schema",1).put("session",session).put("pid",android.os.Process.myPid())
                    .put("state",actualState).put("pointer",store.pointer()).put("visible",actualVisible==null?JSONObject.NULL:actualVisible)
                    .put("selected_mode",store.modeOrInvalid()).put("visible_mode",actualMode==null?JSONObject.NULL:actualMode)
                    .put("receipt",store.receipt(store.modeOrInvalid())).put("receipt_tv",store.receipt("tv")).put("receipt_kiosk",store.receipt("kiosk"))
                    .put("private_reads",store.privateReads.get()).put("asset_reads",assetReads.get()+packageAssetReads.get()).put("package_asset_reads",packageAssetReads.get()).put("source","private_storage")
                    .put("development_authorized",store.developmentAuthorized(store.pointer())).put("admission_gates_unchecked",5)
                    .put("admission_record_issuer",store.admissionIssuer(store.pointer()))
                    .put("transfer",delivery==null?JSONObject.NULL:new JSONObject(delivery.transferSummary()))
                    .put("elapsed_realtime_ms",SystemClock.elapsedRealtime());
                store.diagnostic(record.toString());Log.i("StoredHarness",record.toString());
            }catch(Exception e){Log.w("StoredHarness","diagnostic_write_failed");}
        });
    }
    private void setDisplayOnly(boolean value){
        displayOnly=value;
        for(int i=0;i<root.getChildCount();i++){
            View child=root.getChildAt(i);
            if(child!=frame)child.setVisibility(value?View.GONE:View.VISIBLE);
        }
        if(value)getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }
    @Override public void onBackPressed(){
        if(active==null||!active.isFeed()){
            super.onBackPressed();
            return;
        }
        active.handleBack(handled->{
            if(handled||closing||closed)return;
            if(displayOnly){setDisplayOnly(false);return;}
            super.onBackPressed();
        });
    }
    @Override protected void onPause(){paused=true;if(active!=null)active.pause();if(candidate!=null)candidate.pause();super.onPause();}
    @Override protected void onStop(){if(discovery!=null)discovery.close();super.onStop();}
    @Override protected void onResume(){super.onResume();paused=false;if(active!=null)active.resume();if(candidate!=null)candidate.resume();scheduleSoftware(0);}
    @Override public void finish(){
        closing=true;++token;closePairing();ui.removeCallbacksAndMessages(null);shutdownWorker();
        if(candidate!=null){candidate.dispose();candidate=null;}
        super.finish();
    }
    @Override protected void onDestroy(){
        closed=true;++token;closePairing();ui.removeCallbacksAndMessages(null);shutdownWorker();
        if(candidate!=null)candidate.dispose();if(active!=null)active.dispose();candidate=null;active=null;visible=null;visibleMode=null;
        super.onDestroy();
    }
}
