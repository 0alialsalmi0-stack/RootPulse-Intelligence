package com.rootpulse.intelligence;

import android.app.Activity;
import android.app.AlertDialog;
import android.database.sqlite.SQLiteDatabase;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import com.rootpulse.integration.AccessTokenProvider;
import com.rootpulse.integration.EvidenceSnapshotPresentation;
import com.rootpulse.integration.FarmEvidencePresentation;
import com.rootpulse.integration.ParcelIntelligencePresentation;
import com.rootpulse.integration.GatewayRemoteIdMap;
import com.rootpulse.integration.GatewaySyncOutbox;
import com.rootpulse.integration.GatewaySyncRunner;
import com.rootpulse.integration.RootPulseGatewayClient;
import com.rootpulse.integration.RootPulseGatewayException;
import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;
import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.local.PlotRepository;
import com.rootpulse.intelligence.data.remote.PilotAuthClient;
import com.rootpulse.intelligence.data.remote.PilotSessionStore;
import com.rootpulse.intelligence.data.remote.StandaloneSyncScheduler;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;

import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Private, owner-only connection screen for testing RootPulse before Genoua.
 * The user token exists only in process memory and expires after 30 minutes.
 */
public final class PilotConnectionActivity extends Activity {
    public static final String EXTRA_FARM_ID =
            "com.rootpulse.intelligence.EXTRA_ASSESSMENT_FARM_ID";
    private static final String FARM_TIMEZONE = "Asia/Aden";

    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private FarmRepository farmRepository;
    private PlotRepository plotRepository;

    private EditText baseUrlInput;
    private EditText usernameInput;
    private EditText passwordInput;
    private Spinner farmSpinner;
    private Spinner plotSpinner;
    private TextView statusView;
    private TextView resultView;
    private Button loginButton;
    private Button evaluateButton;
    private Button historyButton;
    private Button intelligenceButton;
    private Button detailsButton;
    private Button retryReadinessButton;
    private Button logoutButton;
    private LinearLayout loginPanel;
    private LinearLayout sessionPanel;
    private TextView sessionSummary;
    private String requestedFarmId;
    private String lastTechnicalDetails = "";

    private final List<FarmProfile> farms = new ArrayList<>();
    private final List<PlotProfile> plots = new ArrayList<>();
    private volatile String accessToken;
    private volatile long tokenExpiresAtMillis;
    private volatile String sessionBaseUrl;
    private volatile String sessionSubject;
    private volatile boolean farmerDatabaseReady;

    private final AccessTokenProvider tokenProvider = () -> {
        String token = accessToken;
        if (token == null || token.trim().isEmpty()
                || System.currentTimeMillis() >= tokenExpiresAtMillis) {
            throw new RootPulseGatewayException(
                    401, "انتهت جلسة التجربة. سجل الدخول مجدداً.");
        }
        return token;
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(0xFF205B42);
        getWindow().setNavigationBarColor(0xFF16402F);
        farmRepository = new FarmRepository(this);
        plotRepository = new PlotRepository(this);
        requestedFarmId = getIntent().getStringExtra(EXTRA_FARM_ID);
        setContentView(createContent());
        loadFarms();
        restoreSavedSession();
    }

    private View createContent() {
        ScrollView scroll = new ScrollView(this);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(18), dp(20), dp(18), dp(28));
        page.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        scroll.addView(page);

        page.addView(text("حالة المزرعة والأدلة الزراعية", 22, true));
        page.addView(text(
                "اختر مزرعتك وقطعتها لفحص الأدلة الزراعية المتاحة. لا يعرض التطبيق كمية ري أو مدة تشغيل ما لم تجتز الأدلة بوابات الاعتماد.",
                14, false));

        String configuredBaseUrl = BuildConfig.ROOTPULSE_API_BASE_URL.trim();
        if (configuredBaseUrl.isEmpty()) {
            configuredBaseUrl = "https://rootpulse-intelligence.fastapicloud.dev";
        }
        try {
            configuredBaseUrl = new PilotSessionStore(getApplicationContext())
                    .loadBaseUrl(configuredBaseUrl);
        } catch (IOException invalidSavedOrigin) {
            // Keep the validated build default if a previous local preference is malformed.
        }
        statusView = text("جارٍ التحقق من جلسة الحساب وقاعدة البيانات...", 13, false);
        statusView.setPadding(0, dp(8), 0, dp(10));
        page.addView(statusView);

        loginPanel = new LinearLayout(this);
        loginPanel.setOrientation(LinearLayout.VERTICAL);
        loginPanel.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        loginPanel.addView(text("إعداد الاتصال بالحساب (أول مرة فقط)", 16, true));

        loginPanel.addView(text("عنوان خادم RootPulse", 14, true));
        baseUrlInput = new EditText(this);
        baseUrlInput.setSingleLine(true);
        baseUrlInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        baseUrlInput.setHint("https://rootpulse-intelligence.fastapicloud.dev");
        baseUrlInput.setText(configuredBaseUrl);
        loginPanel.addView(baseUrlInput);

        loginPanel.addView(text("اسم المستخدم", 14, true));
        usernameInput = new EditText(this);
        usernameInput.setSingleLine(true);
        usernameInput.setHint("اسم مستخدم حساب التجربة");
        loginPanel.addView(usernameInput);

        loginPanel.addView(text("كلمة مرور حساب التجربة", 14, true));
        passwordInput = new EditText(this);
        passwordInput.setSingleLine(true);
        passwordInput.setInputType(
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        passwordInput.setHint("أدخل كلمة المرور التي أُعدت للخادم");
        loginPanel.addView(passwordInput);

        loginButton = new Button(this);
        loginButton.setText("تسجيل الدخول والتحقق من قاعدة المزارع");
        loginButton.setOnClickListener(v -> login());
        loginPanel.addView(loginButton);
        page.addView(loginPanel);

        sessionPanel = new LinearLayout(this);
        sessionPanel.setOrientation(LinearLayout.VERTICAL);
        sessionPanel.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        sessionPanel.setVisibility(View.GONE);
        sessionSummary = text("", 14, true);
        sessionPanel.addView(sessionSummary);
        retryReadinessButton = new Button(this);
        retryReadinessButton.setText("إعادة فحص قاعدة بيانات المزارع");
        retryReadinessButton.setOnClickListener(v -> {
            retryReadinessButton.setEnabled(false);
            statusView.setText("جارٍ إعادة فحص قاعدة بيانات المزارع...");
            restoreSavedSession();
        });
        retryReadinessButton.setVisibility(View.GONE);
        sessionPanel.addView(retryReadinessButton);
        logoutButton = new Button(this);
        logoutButton.setText("تسجيل الخروج من هذا الجهاز");
        logoutButton.setOnClickListener(v -> logout());
        sessionPanel.addView(logoutButton);
        page.addView(sessionPanel);

        page.addView(text("المزرعة", 16, true));
        farmSpinner = new Spinner(this);
        page.addView(farmSpinner);

        page.addView(text("القطعة الزراعية", 16, true));
        plotSpinner = new Spinner(this);
        page.addView(plotSpinner);

        evaluateButton = new Button(this);
        evaluateButton.setText("جمع الأدلة للقطعة");
        evaluateButton.setEnabled(false);
        evaluateButton.setOnClickListener(v -> evaluateSelectedPlot());
        page.addView(evaluateButton);

        historyButton = new Button(this);
        historyButton.setText("عرض سجل الأدلة المحفوظة");
        historyButton.setEnabled(false);
        historyButton.setOnClickListener(v -> loadSavedPlotEvidenceHistory());
        page.addView(historyButton);

        intelligenceButton = new Button(this);
        intelligenceButton.setText("عرض حالة القطعة والمؤشرات الزمنية");
        intelligenceButton.setEnabled(false);
        intelligenceButton.setOnClickListener(v -> loadParcelIntelligence());
        page.addView(intelligenceButton);

        resultView = text(
                "ستظهر هنا حالة جمع الأدلة ومصادرها. جمع الأدلة لا يصدر توصية أو أمراً بالري.",
                14, false);
        resultView.setPadding(0, dp(16), 0, 0);
        page.addView(resultView);

        detailsButton = new Button(this);
        detailsButton.setText("تفاصيل مصادر البيانات (اختياري)");
        detailsButton.setEnabled(false);
        detailsButton.setOnClickListener(v -> {
            if (!lastTechnicalDetails.isEmpty()) {
                new AlertDialog.Builder(this)
                        .setTitle("تفاصيل الفحص الفني")
                        .setMessage(lastTechnicalDetails)
                        .setPositiveButton("إغلاق", null)
                        .show();
            }
        });
        page.addView(detailsButton);

        Button close = new Button(this);
        close.setText("العودة إلى المزارع");
        close.setOnClickListener(v -> finish());
        page.addView(close);
        return scroll;
    }

    private void login() {
        String baseUrl = baseUrlInput.getText().toString().trim();
        String username = usernameInput.getText().toString().trim();
        String password = passwordInput.getText().toString();
        if (baseUrl.isEmpty()) {
            statusView.setText("عنوان HTTPS للخادم غير مضبوط في إعدادات البناء.");
            return;
        }
        if (username.isEmpty() || password.length() < 12) {
            statusView.setText("أدخل اسم المستخدم وكلمة المرور التي لا تقل عن 12 حرفاً.");
            return;
        }

        final String selectedBaseUrl;
        try {
            selectedBaseUrl = PilotAuthClient.normalizeBaseUrl(baseUrl);
            new PilotSessionStore(getApplicationContext()).saveBaseUrl(selectedBaseUrl);
        } catch (IOException invalidOrigin) {
            statusView.setText("عنوان خادم RootPulse غير صالح: " + safeMessage(invalidOrigin));
            return;
        }

        setBusy(true, "جارٍ تسجيل الدخول...");
        executor.execute(() -> {
            try {
                PilotAuthClient.Session session =
                        PilotAuthClient.login(selectedBaseUrl, username, password);
                sessionBaseUrl = selectedBaseUrl;
                accessToken = session.getAccessToken();
                tokenExpiresAtMillis = session.getExpiresAtEpochMillis();
                sessionSubject = session.getSubject();
                new PilotSessionStore(getApplicationContext()).save(sessionBaseUrl, session);

                try {
                    PilotAuthClient.checkFarmerDatabaseReadiness(sessionBaseUrl);
                } catch (IOException notReady) {
                    farmerDatabaseReady = false;
                    runOnUiThread(() -> {
                        passwordInput.setText("");
                        showReadinessBlocked(safeMessage(notReady));
                        setBusy(false, null);
                    });
                    return;
                }
                farmerDatabaseReady = true;

                RootPulseGatewayClient client =
                        new RootPulseGatewayClient(sessionBaseUrl, tokenProvider);
                RootPulseGatewayClient.GatewayResponse catalog = client.getDataSources();
                if (catalog.getStatusCode() < 200 || catalog.getStatusCode() >= 300) {
                    throw new IOException("فشل فحص فهرس البيانات (HTTP "
                            + catalog.getStatusCode() + ").");
                }
                new PilotSessionStore(getApplicationContext()).save(sessionBaseUrl, session);
                com.rootpulse.intelligence.data.local.StandaloneSyncOutbox.enqueueExistingRecords(
                        getApplicationContext(), session.getSubject());
                StandaloneSyncScheduler.ensurePeriodic(getApplicationContext());
                StandaloneSyncScheduler.syncNow(getApplicationContext());
                runOnUiThread(() -> {
                    passwordInput.setText("");
                    showAuthenticatedSession("تم التحقق من قاعدة المزارع ومصادر البيانات. "
                            + "ستُستعاد هذه الجلسة تلقائياً حتى انتهاء صلاحيتها.");
                    evaluateButton.setEnabled(true);
                    historyButton.setEnabled(true);
                    intelligenceButton.setEnabled(true);
                    setBusy(false, null);
                });
            } catch (Exception exception) {
                farmerDatabaseReady = false;
                accessToken = null;
                tokenExpiresAtMillis = 0L;
                sessionBaseUrl = null;
                sessionSubject = null;
                new PilotSessionStore(getApplicationContext()).clear();
                runOnUiThread(() -> {
                    passwordInput.setText("");
                    showLoginPanel();
                    statusView.setText("تعذر إكمال التحقق: " + safeMessage(exception));
                    evaluateButton.setEnabled(false);
                    historyButton.setEnabled(false);
                    intelligenceButton.setEnabled(false);
                    setBusy(false, null);
                });
            }
        });
    }

    private void restoreSavedSession() {
        final String fallbackBaseUrl = baseUrlInput.getText().toString().trim();
        executor.execute(() -> {
            try {
                PilotSessionStore sessionStore =
                        new PilotSessionStore(getApplicationContext());
                boolean hadSavedSession = sessionStore.hasStoredSession();
                PilotSessionStore.Session saved = sessionStore.load();
                if (saved == null) {
                    String rememberedBaseUrl = sessionStore.loadBaseUrl(fallbackBaseUrl);
                    runOnUiThread(() -> {
                        if (isFinishing() || isDestroyed()) return;
                        baseUrlInput.setText(rememberedBaseUrl);
                        showLoginPanel();
                        statusView.setText(hadSavedSession
                                ? "انتهت صلاحية جلسة التجربة أو لم تعد صالحة (مدة الجلسة 30 دقيقة). عنوان الخادم محفوظ. أدخل اسم المستخدم وكلمة المرور وسجّل الدخول مجدداً."
                                : "لا توجد جلسة دخول سارية. أدخل اسم المستخدم وكلمة المرور للاتصال بالخادم المحفوظ.");
                    });
                    return;
                }

                sessionStore.saveBaseUrl(saved.getBaseUrl());
                sessionBaseUrl = PilotAuthClient.normalizeBaseUrl(saved.getBaseUrl());
                accessToken = saved.getAccessToken();
                tokenExpiresAtMillis = saved.getExpiresAtEpochMillis();
                sessionSubject = saved.getSubject();

                RootPulseGatewayClient client =
                        new RootPulseGatewayClient(sessionBaseUrl, tokenProvider);
                RootPulseGatewayClient.GatewayResponse catalog = client.getDataSources();
                if (catalog.getStatusCode() < 200 || catalog.getStatusCode() >= 300) {
                    throw new IOException("تعذر التحقق من جلسة الخادم (HTTP "
                            + catalog.getStatusCode() + ").");
                }
                try {
                    PilotAuthClient.checkFarmerDatabaseReadiness(sessionBaseUrl);
                } catch (IOException notReady) {
                    farmerDatabaseReady = false;
                    runOnUiThread(() -> {
                        if (isFinishing() || isDestroyed()) return;
                        baseUrlInput.setText(sessionBaseUrl);
                        showReadinessBlocked(safeMessage(notReady));
                    });
                    return;
                }
                farmerDatabaseReady = true;

                com.rootpulse.intelligence.data.local.StandaloneSyncOutbox.enqueueExistingRecords(
                        getApplicationContext(), saved.getSubject());
                StandaloneSyncScheduler.ensurePeriodic(getApplicationContext());
                StandaloneSyncScheduler.syncNow(getApplicationContext());
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    baseUrlInput.setText(sessionBaseUrl);
                    showAuthenticatedSession("تم استعادة جلسة حسابك المحفوظة والتحقق من قاعدة المزارع.");
                    evaluateButton.setEnabled(true);
                    historyButton.setEnabled(true);
                    intelligenceButton.setEnabled(true);
                });
            } catch (Exception exception) {
                farmerDatabaseReady = false;
                accessToken = null;
                tokenExpiresAtMillis = 0L;
                sessionBaseUrl = null;
                sessionSubject = null;
                new PilotSessionStore(getApplicationContext()).clear();
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    showLoginPanel();
                    statusView.setText("تعذر استعادة الجلسة أو جاهزية قاعدة المزارع: "
                            + safeMessage(exception));
                    evaluateButton.setEnabled(false);
                    historyButton.setEnabled(false);
                    intelligenceButton.setEnabled(false);
                });
            }
        });
    }
    private void showAuthenticatedSession(String message) {
        if (loginPanel != null) loginPanel.setVisibility(View.GONE);
        if (sessionPanel != null) sessionPanel.setVisibility(View.VISIBLE);
        if (sessionSummary != null) {
            long remainingMinutes = Math.max(0L,
                    (tokenExpiresAtMillis - System.currentTimeMillis() + 59999L) / 60000L);
            sessionSummary.setText("الحساب: " + (sessionSubject == null
                    ? "جلسة التجربة" : sessionSubject)
                    + " — الجلسة محفوظة بأمان على هذا الجهاز، والوقت المتبقي نحو "
                    + remainingMinutes + " دقيقة.");
        }
        if (retryReadinessButton != null) {
            retryReadinessButton.setVisibility(View.GONE);
            retryReadinessButton.setEnabled(true);
        }
        if (statusView != null) statusView.setText(message);
    }

    private void showReadinessBlocked(String message) {
        farmerDatabaseReady = false;
        showAuthenticatedSession("تم تسجيل الدخول، لكن لا يمكن مزامنة المزارع بعد: " + message);
        if (retryReadinessButton != null) {
            retryReadinessButton.setEnabled(true);
            retryReadinessButton.setVisibility(View.VISIBLE);
        }
        evaluateButton.setEnabled(false);
        historyButton.setEnabled(false);
        intelligenceButton.setEnabled(false);
    }

    private void showLoginPanel() {
        if (loginPanel != null) loginPanel.setVisibility(View.VISIBLE);
        if (sessionPanel != null) sessionPanel.setVisibility(View.GONE);
        if (retryReadinessButton != null) retryReadinessButton.setVisibility(View.GONE);
    }

    private void invalidateSession(String message) {
        farmerDatabaseReady = false;
        accessToken = null;
        tokenExpiresAtMillis = 0L;
        sessionBaseUrl = null;
        sessionSubject = null;
        new PilotSessionStore(getApplicationContext()).clear();
        runOnUiThread(() -> {
            if (isFinishing() || isDestroyed()) return;
            showLoginPanel();
            statusView.setText(message);
            evaluateButton.setEnabled(false);
            historyButton.setEnabled(false);
            intelligenceButton.setEnabled(false);
        });
    }

    private void logout() {
        farmerDatabaseReady = false;
        accessToken = null;
        tokenExpiresAtMillis = 0L;
        sessionBaseUrl = null;
        sessionSubject = null;
        new PilotSessionStore(getApplicationContext()).clear();
        showLoginPanel();
        statusView.setText("تم تسجيل الخروج من هذا الجهاز.");
        evaluateButton.setEnabled(false);
        historyButton.setEnabled(false);
        intelligenceButton.setEnabled(false);
        detailsButton.setEnabled(false);
        lastTechnicalDetails = "";
    }

    private void loadFarms() {
        statusView.setText(statusView.getText() + "\nجارٍ تحميل المزارع المحفوظة محلياً...");
        executor.execute(() -> {
            try {
                List<FarmProfile> loaded = farmRepository.getAll();
                runOnUiThread(() -> {
                    farms.clear();
                    farms.addAll(loaded);
                    List<String> labels = new ArrayList<>();
                    for (FarmProfile farm : farms) {
                        labels.add(farm.getName() + " — " + farm.getCropCode());
                    }
                    if (labels.isEmpty()) labels.add("لا توجد مزارع محفوظة");
                    farmSpinner.setAdapter(new ArrayAdapter<>(
                            this, android.R.layout.simple_spinner_dropdown_item, labels));
                    farmSpinner.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
                        @Override
                        public void onItemSelected(android.widget.AdapterView<?> parent,
                                View view, int position, long id) {
                            if (position >= 0 && position < farms.size()) {
                                loadPlots(farms.get(position));
                            } else {
                                plots.clear();
                                updatePlotSpinner();
                            }
                        }

                        @Override
                        public void onNothingSelected(android.widget.AdapterView<?> parent) {
                            plots.clear();
                            updatePlotSpinner();
                        }
                    });
                    if (requestedFarmId != null && !requestedFarmId.trim().isEmpty()) {
                        for (int index = 0; index < farms.size(); index++) {
                            if (requestedFarmId.equals(farms.get(index).getFarmId())) {
                                farmSpinner.setSelection(index);
                                break;
                            }
                        }
                    }
                    if (farms.isEmpty()) {
                        statusView.setText(statusView.getText()
                                + "\nأضف مزرعة ثم احفظ حدود قطعة قبل إجراء التحليل.");
                    }
                });
            } catch (Exception exception) {
                runOnUiThread(() -> statusView.setText(
                        "تعذر تحميل المزارع المحلية: " + safeMessage(exception)));
            }
        });
    }

    private void loadPlots(FarmProfile farm) {
        // Clear the previous farm's plots immediately; never allow a stale
        // plot selection to be submitted with a newly selected farm.
        plots.clear();
        updatePlotSpinner();
        evaluateButton.setEnabled(false);
        executor.execute(() -> {
            try {
                List<PlotProfile> loaded = plotRepository.getByFarmId(farm.getFarmId());
                runOnUiThread(() -> {
                    int selectedFarmPosition = farmSpinner.getSelectedItemPosition();
                    if (selectedFarmPosition < 0 || selectedFarmPosition >= farms.size()
                            || !farms.get(selectedFarmPosition).getFarmId()
                            .equals(farm.getFarmId())) {
                        return;
                    }
                    plots.clear();
                    plots.addAll(loaded);
                    updatePlotSpinner();
                });
            } catch (Exception exception) {
                runOnUiThread(() -> resultView.setText(
                        "تعذر تحميل قطع المزرعة: " + safeMessage(exception)));
            }
        });
    }

    private void updatePlotSpinner() {
        List<String> labels = new ArrayList<>();
        for (PlotProfile plot : plots) {
            labels.add(plot.getName() + " — " + plot.getCropCode()
                    + " — " + String.format(Locale.ROOT, "%.2f", plot.getAreaHectares())
                    + " هكتار");
        }
        if (labels.isEmpty()) labels.add("لا توجد قطع محفوظة لهذه المزرعة");
        plotSpinner.setAdapter(new ArrayAdapter<>(
                this, android.R.layout.simple_spinner_dropdown_item, labels));
    }

    private void loadSavedPlotEvidenceHistory() {
        if (accessToken == null || System.currentTimeMillis() >= tokenExpiresAtMillis) {
            invalidateSession("انتهت جلسة الدخول. سجل الدخول مجدداً لعرض سجل الأدلة.");
            return;
        }
        if (!farmerDatabaseReady) {
            showReadinessBlocked("أعد فحص جاهزية قاعدة المزارع قبل فتح السجل.");
            return;
        }
        int farmPosition = farmSpinner.getSelectedItemPosition();
        int plotPosition = plotSpinner.getSelectedItemPosition();
        if (farmPosition < 0 || farmPosition >= farms.size()
                || plotPosition < 0 || plotPosition >= plots.size()) {
            resultView.setText("اختر مزرعة وقطعة محفوظتين لعرض سجل الأدلة.");
            return;
        }
        FarmProfile farm = farms.get(farmPosition);
        PlotProfile plot = plots.get(plotPosition);
        final String selectedBaseUrl;
        try {
            selectedBaseUrl = PilotAuthClient.normalizeBaseUrl(
                    baseUrlInput.getText().toString().trim());
        } catch (IOException invalidUrl) {
            resultView.setText(safeMessage(invalidUrl));
            return;
        }
        if (sessionBaseUrl == null || !sessionBaseUrl.equals(selectedBaseUrl)) {
            farmerDatabaseReady = false;
            accessToken = null;
            tokenExpiresAtMillis = 0L;
            sessionBaseUrl = null;
            sessionSubject = null;
            new PilotSessionStore(getApplicationContext()).clear();
            evaluateButton.setEnabled(false);
            historyButton.setEnabled(false);
            intelligenceButton.setEnabled(false);
            showLoginPanel();
            statusView.setText("تغير عنوان الخادم. سجل الدخول مجدداً إلى العنوان الجديد.");
            return;
        }
        final String ownerScope = sessionSubject;
        if (ownerScope == null || ownerScope.trim().isEmpty()) {
            resultView.setText("تعذر تحديد حساب الجلسة. سجل الدخول مجدداً.");
            return;
        }

        setBusy(true, "جارٍ مزامنة السجلات وقراءة سجل الأدلة المحفوظة...");
        executor.execute(() -> {
            FarmDatabaseHelper syncDatabase = new FarmDatabaseHelper(getApplicationContext());
            try {
                try {
                    PilotAuthClient.checkFarmerDatabaseReadiness(selectedBaseUrl);
                    farmerDatabaseReady = true;
                } catch (IOException notReady) {
                    farmerDatabaseReady = false;
                    runOnUiThread(() -> {
                        showReadinessBlocked(safeMessage(notReady));
                        resultView.setText("توقفت المزامنة لأن قاعدة بيانات المزارع غير جاهزة: "
                                + safeMessage(notReady));
                        setBusy(false, null);
                    });
                    return;
                }
                RootPulseGatewayClient client =
                        new RootPulseGatewayClient(selectedBaseUrl, tokenProvider);
                String[] remoteIds = awaitRemoteFarmAndPlotIds(
                        syncDatabase, client, ownerScope,
                        farm.getFarmId(), plot.getPlotId());
                RootPulseGatewayClient.GatewayResponse response =
                        client.getSavedPlotEvidenceHistory(remoteIds[0], remoteIds[1]);
                if (response.getStatusCode() < 200 || response.getStatusCode() >= 300) {
                    throw new IOException("تعذر قراءة سجل الأدلة (HTTP "
                            + response.getStatusCode() + ").");
                }
                JsonObject body = JsonParser.parseString(response.getBody()).getAsJsonObject();
                com.google.gson.JsonArray rows = body.has("data")
                        && body.get("data").isJsonArray()
                        ? body.getAsJsonArray("data") : new com.google.gson.JsonArray();
                StringBuilder message = new StringBuilder();
                message.append("المزرعة: ").append(farm.getName()).append("\n")
                        .append("القطعة: ").append(plot.getName()).append("\n")
                        .append("عدد محاولات جمع الأدلة المحفوظة: ").append(rows.size()).append("\n")
                        .append("مصدر السجل: قاعدة بيانات RootPulse").append("\n\n");
                if (rows.size() == 0) {
                    message.append("لا توجد سجلات جمع أدلة لهذه القطعة حتى الآن.");
                } else {
                    int limit = Math.min(rows.size(), 20);
                    for (int index = 0; index < limit; index++) {
                        JsonObject row = rows.get(index).getAsJsonObject();
                        message.append(index + 1).append(") ")
                                .append(scalar(row, "assessment_date", "تاريخ غير محدد"))
                                .append(" — ")
                                .append(EvidenceSnapshotPresentation.statusArabic(
                                        scalar(row, "status", "UNKNOWN")))
                                .append("\n");
                        String trigger = scalar(row, "trigger_type", "");
                        if (!trigger.isEmpty()) {
                            message.append("طريقة الجمع: ")
                                    .append("SCHEDULED".equals(trigger)
                                            ? "تحديث مجدول" : "طلب من التطبيق")
                                    .append("\n");
                        }
                        JsonObject sourceStatuses = object(row, "source_statuses");
                        if (sourceStatuses != null && sourceStatuses.size() > 0) {
                            message.append("حالات المصادر: ");
                            boolean first = true;
                            for (java.util.Map.Entry<String, com.google.gson.JsonElement> entry
                                    : sourceStatuses.entrySet()) {
                                if (!first) message.append("، ");
                                first = false;
                                String sourceStatus = entry.getValue().isJsonPrimitive()
                                        ? entry.getValue().getAsString() : "UNKNOWN";
                                message.append(entry.getKey()).append(": ")
                                        .append(EvidenceSnapshotPresentation.statusArabic(sourceStatus));
                            }
                            message.append("\n");
                        }
                        String errorCode = scalar(row, "error_code", "");
                        if (!errorCode.isEmpty()
                                && errorCode.matches("[A-Z0-9_]{1,80}")) {
                            message.append("رمز الحالة الفنية: ").append(errorCode).append("\n");
                        }
                        message.append("\n");
                    }
                    if (rows.size() > limit) {
                        message.append("يعرض التطبيق أحدث ").append(limit)
                                .append(" سجلاً من أصل ").append(rows.size()).append(".");
                    }
                }
                final String rendered = message.toString();
                runOnUiThread(() -> {
                    new AlertDialog.Builder(this)
                            .setTitle("سجل الأدلة المحفوظة")
                            .setMessage(rendered)
                            .setPositiveButton("إغلاق", null)
                            .show();
                    setBusy(false, null);
                });
            } catch (Exception exception) {
                if ((exception instanceof RootPulseGatewayException
                        && ((RootPulseGatewayException) exception).isAuthenticationFailure())
                        || accessToken == null
                        || System.currentTimeMillis() >= tokenExpiresAtMillis) {
                    invalidateSession("انتهت جلسة الدخول أو رفضها الخادم. سجل الدخول مجدداً.");
                }
                runOnUiThread(() -> {
                    resultView.setText("تعذر تحميل سجل الأدلة: " + safeMessage(exception));
                    setBusy(false, null);
                });
            } finally {
                syncDatabase.close();
            }
        });
    }

    private void loadParcelIntelligence() {
        if (accessToken == null || System.currentTimeMillis() >= tokenExpiresAtMillis) {
            invalidateSession("انتهت جلسة الدخول. سجل الدخول مجدداً لعرض حالة القطعة.");
            return;
        }
        if (!farmerDatabaseReady) {
            showReadinessBlocked("أعد فحص جاهزية قاعدة المزارع قبل عرض حالة القطعة.");
            return;
        }
        int farmPosition = farmSpinner.getSelectedItemPosition();
        int plotPosition = plotSpinner.getSelectedItemPosition();
        if (farmPosition < 0 || farmPosition >= farms.size()
                || plotPosition < 0 || plotPosition >= plots.size()) {
            resultView.setText("اختر مزرعة وقطعة محفوظتين أولاً.");
            return;
        }
        FarmProfile farm = farms.get(farmPosition);
        PlotProfile plot = plots.get(plotPosition);
        final String selectedBaseUrl;
        try {
            selectedBaseUrl = PilotAuthClient.normalizeBaseUrl(
                    baseUrlInput.getText().toString().trim());
        } catch (IOException invalidUrl) {
            resultView.setText(safeMessage(invalidUrl));
            return;
        }
        if (sessionBaseUrl == null || !sessionBaseUrl.equals(selectedBaseUrl)) {
            farmerDatabaseReady = false;
            accessToken = null;
            tokenExpiresAtMillis = 0L;
            sessionBaseUrl = null;
            sessionSubject = null;
            new PilotSessionStore(getApplicationContext()).clear();
            evaluateButton.setEnabled(false);
            historyButton.setEnabled(false);
            intelligenceButton.setEnabled(false);
            showLoginPanel();
            statusView.setText("تغير عنوان الخادم. سجل الدخول مجدداً إلى العنوان الجديد.");
            return;
        }
        final String ownerScope = sessionSubject;
        if (ownerScope == null || ownerScope.trim().isEmpty()) {
            resultView.setText("تعذر تحديد حساب الجلسة. سجل الدخول مجدداً.");
            return;
        }

        setBusy(true, "جارٍ مزامنة السجلات المحلية ثم قراءة حالة القطعة المحفوظة...");
        executor.execute(() -> {
            FarmDatabaseHelper syncDatabase = new FarmDatabaseHelper(getApplicationContext());
            try {
                try {
                    PilotAuthClient.checkFarmerDatabaseReadiness(selectedBaseUrl);
                    farmerDatabaseReady = true;
                } catch (IOException notReady) {
                    farmerDatabaseReady = false;
                    runOnUiThread(() -> {
                        showReadinessBlocked(safeMessage(notReady));
                        resultView.setText("توقفت القراءة لأن قاعدة بيانات المزارع غير جاهزة: "
                                + safeMessage(notReady));
                        setBusy(false, null);
                    });
                    return;
                }
                RootPulseGatewayClient client =
                        new RootPulseGatewayClient(selectedBaseUrl, tokenProvider);
                String[] remoteIds = awaitRemoteFarmAndPlotIds(
                        syncDatabase, client, ownerScope,
                        farm.getFarmId(), plot.getPlotId());
                RootPulseGatewayClient.GatewayResponse response =
                        client.getSavedPlotIntelligence(remoteIds[0], remoteIds[1]);
                if (response.getStatusCode() == 401) {
                    invalidateSession("انتهت جلسة الدخول أو رفضها الخادم. سجل الدخول مجدداً.");
                    throw new IOException("انتهت جلسة الدخول أو رُفضت. سجل الدخول مجدداً.");
                }
                if (response.getStatusCode() < 200 || response.getStatusCode() >= 300) {
                    throw new IOException("تعذر قراءة حالة القطعة (HTTP "
                            + response.getStatusCode() + ").");
                }

                JsonObject json = JsonParser.parseString(response.getBody()).getAsJsonObject();
                ParcelIntelligencePresentation presentation =
                        ParcelIntelligencePresentation.fromJson(json);
                String rendered = renderParcelIntelligencePresentation(
                        presentation, farm, plot);
                String technicalDetails = response.getBody();
                runOnUiThread(() -> {
                    resultView.setText(rendered);
                    lastTechnicalDetails = technicalDetails;
                    detailsButton.setEnabled(!technicalDetails.isEmpty());
                    setBusy(false, null);
                    if (presentation.getState()
                            == ParcelIntelligencePresentation.State.INVALID_RESPONSE) {
                        new AlertDialog.Builder(this)
                                .setTitle("استجابة غير مكتملة")
                                .setMessage(presentation.getSummaryArabic())
                                .setPositiveButton("حسناً", null)
                                .show();
                    }
                });
            } catch (Exception exception) {
                if ((exception instanceof RootPulseGatewayException
                        && ((RootPulseGatewayException) exception).isAuthenticationFailure())
                        || accessToken == null
                        || System.currentTimeMillis() >= tokenExpiresAtMillis) {
                    invalidateSession("انتهت جلسة الدخول أو رفضها الخادم. سجل الدخول مجدداً.");
                }
                runOnUiThread(() -> {
                    resultView.setText("تعذر قراءة حالة القطعة: " + safeMessage(exception));
                    setBusy(false, null);
                });
            } finally {
                syncDatabase.close();
            }
        });
    }

    private static String renderParcelIntelligencePresentation(
            ParcelIntelligencePresentation presentation,
            FarmProfile farm,
            PlotProfile plot) {
        StringBuilder out = new StringBuilder();
        out.append("المزرعة: ").append(farm.getName()).append("\n");
        out.append("القطعة: ").append(plot.getName()).append("\n\n");
        out.append("حالة التحليل: ").append(presentation.getStatusArabic()).append("\n\n");
        out.append(presentation.getSummaryArabic()).append("\n\n");
        out.append("تغير مؤشر الغطاء النباتي: ")
                .append(presentation.getNdviDirectionArabic()).append("\n");
        out.append("تغير مؤشر رطوبة الغطاء النباتي: ")
                .append(presentation.getNdmiDirectionArabic()).append("\n");
        out.append("مقارنة أحدث مؤشر نباتي بتاريخ القطعة: ")
                .append(presentation.getNdviHistoricalDeviationArabic()).append("\n");
        out.append("مقارنة مؤشر رطوبة الغطاء النباتي بتاريخ القطعة: ")
                .append(presentation.getNdmiHistoricalDeviationArabic()).append("\n");
        out.append("اتجاه مؤشر WaPOR L1 (300 متر): ")
                .append(presentation.getWaporL1TrendArabic()).append("\n");
        out.append("اتجاه مؤشر WaPOR L2 (100 متر): ")
                .append(presentation.getWaporL2TrendArabic()).append("\n");
        out.append("مرحلة النمو: ")
                .append(presentation.getPhenologySummaryArabic()).append("\n");
        out.append("\nميزان ماء منطقة الجذور — إعادة بناء تاريخية:\n")
                .append(presentation.getHistoricalRootZoneSummaryArabic()).append("\n");
        out.append("\nميزان ماء منطقة الجذور — حساسية التوقعات:\n")
                .append(presentation.getForecastRootZoneSummaryArabic()).append("\n");
        out.append("\nتحليل المؤشرات النباتية داخل القطعة — خلايا 2×2:\n")
                .append(presentation.getSpatialSubregionsSummaryArabic()).append("\n");
        out.append("\nفحص أحداث الري من أدلة متعددة:\n")
                .append(presentation.getIrrigationEventSummaryArabic()).append("\n");
        out.append("\nعدد المشاهد الفضائية المستخدمة: ")
                .append(presentation.getSentinelObservationCount()).append("\n");
        out.append("عدد مشاهد WaPOR المؤهلة: ")
                .append(presentation.getWaporObservationCount()).append("\n");
        if (presentation.getLatestObservationAgeDays() != null) {
            out.append("عمر أحدث رصد فضائي: ")
                    .append(presentation.getLatestObservationAgeDays())
                    .append(" يومًا\n");
        }
        out.append("\nالمؤشرات الطيفية سطحية وصفية وليست تشخيصًا لمرض.");
        out.append("\nالاستنزاف التاريخي والتنبؤات تقديرات نموذجية وليست قياسًا مباشرًا لرطوبة الجذور.");
        out.append("\nلم يُقيّم النظام الملوحة أو التوصيل الكهربائي للتربة في هذا العرض.");
        out.append("\nلا توجد توصية ري كمية أو مدة تشغيل مضخة في هذه الشاشة.");
        return out.toString();
    }

    private void evaluateSelectedPlot() {
        if (accessToken == null || System.currentTimeMillis() >= tokenExpiresAtMillis) {
            invalidateSession("انتهت جلسة الدخول. سجل الدخول مجدداً لجمع الأدلة.");
            return;
        }
        if (!farmerDatabaseReady) {
            showReadinessBlocked("أعد فحص جاهزية قاعدة المزارع قبل جمع الأدلة.");
            return;
        }
        int farmPosition = farmSpinner.getSelectedItemPosition();
        int plotPosition = plotSpinner.getSelectedItemPosition();
        if (farmPosition < 0 || farmPosition >= farms.size()
                || plotPosition < 0 || plotPosition >= plots.size()) {
            resultView.setText("اختر مزرعة وقطعة محفوظتين قبل جمع الأدلة.");
            return;
        }
        FarmProfile farm = farms.get(farmPosition);
        PlotProfile plot = plots.get(plotPosition);
        final String selectedBaseUrl;
        try {
            selectedBaseUrl = PilotAuthClient.normalizeBaseUrl(
                    baseUrlInput.getText().toString().trim());
        } catch (IOException invalidUrl) {
            resultView.setText(safeMessage(invalidUrl));
            return;
        }
        if (sessionBaseUrl == null || !sessionBaseUrl.equals(selectedBaseUrl)) {
            accessToken = null;
            tokenExpiresAtMillis = 0L;
            sessionBaseUrl = null;
            evaluateButton.setEnabled(false);
            statusView.setText("تغير عنوان الخادم. سجل الدخول مجدداً إلى العنوان الجديد.");
            return;
        }
        if (farm.getLatitude() == null || farm.getLongitude() == null) {
            resultView.setText("لا يوجد موقع للمزرعة. احفظ موقعها أولاً قبل جمع الأدلة.");
            return;
        }

        final String ownerScope = sessionSubject;
        if (ownerScope == null || ownerScope.trim().isEmpty()) {
            resultView.setText("تعذر تحديد حساب جلسة التجربة. سجل الدخول مجدداً.");
            return;
        }

        setBusy(true, "جارٍ مزامنة سجلات المزرعة والقطعة ثم جمع الأدلة...");
        executor.execute(() -> {
            FarmDatabaseHelper syncDatabase = new FarmDatabaseHelper(getApplicationContext());
            try {
                try {
                    PilotAuthClient.checkFarmerDatabaseReadiness(selectedBaseUrl);
                    farmerDatabaseReady = true;
                } catch (IOException notReady) {
                    farmerDatabaseReady = false;
                    runOnUiThread(() -> {
                        showReadinessBlocked(safeMessage(notReady));
                        resultView.setText("توقف فحص القطعة لأن قاعدة بيانات المزارع غير جاهزة: "
                                + safeMessage(notReady));
                        setBusy(false, null);
                    });
                    return;
                }
                RootPulseGatewayClient client = new RootPulseGatewayClient(
                        selectedBaseUrl, tokenProvider);
                String[] remoteIds = awaitRemoteFarmAndPlotIds(
                        syncDatabase, client, ownerScope,
                        farm.getFarmId(), plot.getPlotId());
                String assessmentDate = currentFarmDate();
                RootPulseGatewayClient.GatewayResponse response = client.collectSavedPlotEvidence(
                        remoteIds[0], remoteIds[1], assessmentDate, 7);

                if (response.getStatusCode() == 401) {
                    invalidateSession("انتهت جلسة الدخول أو رفضها الخادم. سجل الدخول مجدداً.");
                    throw new IOException("انتهت جلسة الدخول أو رُفضت. سجل الدخول مجدداً.");
                }
                if (response.getStatusCode() < 200 || response.getStatusCode() >= 300) {
                    throw new IOException("رفض الخادم طلب جمع الأدلة (HTTP "
                            + response.getStatusCode() + "). راجع سجل الخادم.");
                }

                JsonObject json = JsonParser.parseString(response.getBody()).getAsJsonObject();
                EvidenceSnapshotPresentation presentation =
                        EvidenceSnapshotPresentation.fromJson(json);
                String rendered = renderEvidenceCollectionPresentation(
                        presentation, json, farm, plot, assessmentDate);
                String technicalDetails = renderEvidenceCollectionTechnicalDetails(
                        presentation, json, farm, plot, assessmentDate);
                runOnUiThread(() -> {
                    resultView.setText(rendered);
                    lastTechnicalDetails = technicalDetails;
                    detailsButton.setEnabled(!technicalDetails.isEmpty());
                    setBusy(false, null);
                    if (presentation.getState() == EvidenceSnapshotPresentation.State.INVALID_RESPONSE) {
                        new AlertDialog.Builder(this)
                                .setTitle("استجابة غير مكتملة")
                                .setMessage(presentation.getMessageArabic())
                                .setPositiveButton("حسناً", null)
                                .show();
                    }
                });
            } catch (Exception exception) {
                if ((exception instanceof RootPulseGatewayException
                        && ((RootPulseGatewayException) exception).isAuthenticationFailure())
                        || accessToken == null
                        || System.currentTimeMillis() >= tokenExpiresAtMillis) {
                    invalidateSession("انتهت جلسة الدخول أو رفضها الخادم. سجل الدخول مجدداً.");
                }
                runOnUiThread(() -> {
                    resultView.setText("تعذر جمع الأدلة: " + safeMessage(exception));
                    setBusy(false, null);
                });
            } finally {
                syncDatabase.close();
            }
        });
    }

    private String[] awaitRemoteFarmAndPlotIds(
            FarmDatabaseHelper helper, RootPulseGatewayClient client,
            String ownerScope, String localFarmId, String localPlotId)
            throws IOException, InterruptedException {
        SQLiteDatabase db = helper.getWritableDatabase();
        for (int attempt = 0; attempt < 20; attempt++) {
            if (GatewaySyncOutbox.countByStatus(
                    db, ownerScope, GatewaySyncOutbox.DEAD_LETTER) > 0) {
                throw new IOException(
                        "توجد سجلات مزامنة متعثرة تمنع اكتمال تسلسل المزرعة. راجع حالة المزامنة أولاً.");
            }
            String remoteFarmId = GatewayRemoteIdMap.get(
                    db, ownerScope, "FARM", localFarmId);
            String remotePlotId = GatewayRemoteIdMap.get(
                    db, ownerScope, "PLOT", localPlotId);
            if (remoteFarmId != null && remotePlotId != null) {
                int pending = GatewaySyncOutbox.countByStatus(
                        db, ownerScope, GatewaySyncOutbox.PENDING);
                int inFlight = GatewaySyncOutbox.countByStatus(
                        db, ownerScope, GatewaySyncOutbox.IN_FLIGHT);
                int deadLetter = GatewaySyncOutbox.countByStatus(
                        db, ownerScope, GatewaySyncOutbox.DEAD_LETTER);
                if (deadLetter > 0) {
                    throw new IOException(
                            "توجد سجلات مزامنة متعثرة. راجع حالة المزامنة قبل تقييم القطعة.");
                }
                if (pending == 0 && inFlight == 0) {
                    return new String[]{remoteFarmId, remotePlotId};
                }
            }

            if (System.currentTimeMillis() >= tokenExpiresAtMillis) {
                throw new IOException("انتهت جلسة الدخول أثناء مزامنة سجلات المزرعة.");
            }
            GatewaySyncRunner.SyncResult sync = GatewaySyncRunner.runOnce(
                    db, ownerScope,
                    new com.rootpulse.intelligence.data.remote.StandaloneSyncEventHandler(
                            db, client, ownerScope),
                    System.currentTimeMillis(), 100);
            if (sync.authenticationRequired) {
                accessToken = null;
                tokenExpiresAtMillis = 0L;
                sessionBaseUrl = null;
                sessionSubject = null;
                new PilotSessionStore(getApplicationContext()).clear();
                throw new IOException("انتهت جلسة الدخول أثناء مزامنة السجلات. سجل الدخول مجدداً.");
            }
            if (sync.deadLettered > 0) {
                throw new IOException(
                        "تعذر حفظ بعض سجلات المزرعة أو القطعة. راجع حالة المزامنة قبل التقييم.");
            }
            if (sync.retryScheduled > 0) {
                throw new IOException(
                        "تأجلت المزامنة بسبب مشكلة اتصال. أعد المحاولة بعد استقرار الاتصال.");
            }
            int pending = GatewaySyncOutbox.countByStatus(
                    db, ownerScope, GatewaySyncOutbox.PENDING);
            int inFlight = GatewaySyncOutbox.countByStatus(
                    db, ownerScope, GatewaySyncOutbox.IN_FLIGHT);
            if (pending == 0 && inFlight == 0) break;
            if (sync.claimed == 0) Thread.sleep(500L);
        }

        String remoteFarmId = GatewayRemoteIdMap.get(db, ownerScope, "FARM", localFarmId);
        String remotePlotId = GatewayRemoteIdMap.get(db, ownerScope, "PLOT", localPlotId);
        if (remoteFarmId == null || remotePlotId == null) {
            throw new IOException(
                    "لم يؤكد الخادم مزامنة المزرعة والقطعة بعد. تحقق من اتصال الخادم وقاعدة بيانات المزارعين ثم أعد المحاولة.");
        }
        if (GatewaySyncOutbox.countByStatus(db, ownerScope, GatewaySyncOutbox.PENDING) > 0
                || GatewaySyncOutbox.countByStatus(db, ownerScope, GatewaySyncOutbox.IN_FLIGHT) > 0) {
            throw new IOException(
                    "ما زالت هناك سجلات عمليات تنتظر المزامنة. أعد المحاولة بعد اكتمال المزامنة.");
        }
        return new String[]{remoteFarmId, remotePlotId};
    }

    private static String currentFarmDate() {
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        format.setTimeZone(TimeZone.getTimeZone(FARM_TIMEZONE));
        return format.format(new Date());
    }

    private static String renderEvidenceCollectionPresentation(
            EvidenceSnapshotPresentation presentation,
            JsonObject response,
            FarmProfile farm,
            PlotProfile plot,
            String date) {
        StringBuilder out = new StringBuilder();
        out.append("المزرعة: ").append(farm.getName()).append("\n");
        out.append("القطعة: ").append(plot.getName()).append("\n");
        out.append("تاريخ جمع الأدلة: ").append(date).append("\n\n");
        out.append(presentation.getMessageArabic());
        String snapshotId = scalar(response, "snapshot_id", "");
        if (!snapshotId.isEmpty()) {
            out.append("\n\nتم حفظ سجل هذه المحاولة في قاعدة بيانات RootPulse.");
        }
        if (!presentation.getSourceSummariesArabic().isEmpty()) {
            out.append("\n\nحالة المصادر:");
            for (String source : presentation.getSourceSummariesArabic()) {
                out.append("\n• ").append(source);
            }
        } else {
            out.append("\n\nلم تُرجع المحاولة حالات مصادر قابلة للعرض.");
        }
        out.append("\n\nهذه الخطوة مستقلة عن تصنيف المحصول، وهدفها جمع الأدلة وحفظ مصدرها وحالتها.");
        out.append("\nلا تتضمن هذه النتيجة توصية ري أو كمية مياه أو مدة تشغيل للمضخة.");
        return out.toString();
    }

    private static String renderEvidenceCollectionTechnicalDetails(
            EvidenceSnapshotPresentation presentation,
            JsonObject response,
            FarmProfile farm,
            PlotProfile plot,
            String date) {
        StringBuilder out = new StringBuilder();
        out.append("المزرعة: ").append(farm.getName()).append("\n");
        out.append("القطعة: ").append(plot.getName()).append("\n");
        out.append("تاريخ جمع الأدلة: ").append(date).append("\n");
        out.append("حالة مجموعة الأدلة: ").append(presentation.getState().name()).append("\n");
        String snapshotId = scalar(response, "snapshot_id", "");
        if (!snapshotId.isEmpty()) {
            out.append("معرّف سجل الأدلة: ").append(snapshotId).append("\n");
        }
        if ("POSTGRESQL".equals(scalar(response, "persistence", ""))) {
            out.append("حالة الحفظ: محفوظ في قاعدة بيانات PostgreSQL\n");
        }
        String requestId = scalar(response, "request_id", "");
        if (!requestId.isEmpty()) out.append("معرّف الطلب: ").append(requestId).append("\n");
        String errorCode = scalar(response, "error_code", "");
        if (!errorCode.isEmpty() && errorCode.matches("[A-Z0-9_]{1,80}")) {
            out.append("رمز الحالة الفنية: ").append(errorCode).append("\n");
        }
        out.append("\n").append(presentation.getMessageArabic());
        out.append("\n\nحالات المصادر الخام:");
        for (String source : presentation.getSourceSummariesArabic()) {
            out.append("\n• ").append(source);
        }
        out.append("\n\nالتفسير: AVAILABLE يعني أن المصدر أعاد بيانات؛ ولا يعني وحده أن هذه البيانات كافية لتوصية زراعية أو تشغيلية.");
        return out.toString();
    }

    private static String renderPresentation(
            FarmEvidencePresentation presentation,
            JsonObject response,
            FarmProfile farm,
            PlotProfile plot,
            String date) {
        StringBuilder out = new StringBuilder();
        out.append("المزرعة: ").append(farm.getName()).append("\n");
        out.append("القطعة: ").append(plot.getName()).append("\n");
        out.append("تاريخ الفحص: ").append(date).append("\n\n");

        switch (presentation.getState()) {
            case COMPLETED:
                out.append("اكتمل فحص الأدلة المتاحة لهذه القطعة.");
                break;
            case PARTIAL:
                out.append("اكتمل الفحص جزئياً. بعض مصادر البيانات غير متاحة أو لا تغطي القطعة بالدقة الكافية.");
                break;
            case DEFERRED:
                out.append("تم جمع بعض البيانات، لكن تعذر إكمال التقييم بسبب نقص أو عدم تطابق الأدلة.");
                break;
            default:
                out.append("تعذر قراءة نتيجة الفحص بشكل موثوق. لم يتم إصدار أي تعليمات ري.");
                break;
        }

        String assessmentId = scalar(response, "assessment_id", "");
        if (!assessmentId.isEmpty()) {
            out.append("\n\nتم حفظ نتيجة الفحص في سجل المزرعة.");
        }
        out.append("\n\nحالة الري: لا توجد حالياً كمية أو مدة ري معتمدة من هذا الفحص.");
        out.append("\nلا تشغّل المضخة اعتماداً على هذه الشاشة وحدها. تعتمد التوصية الكمية على تحقق التربة وعمق الجذور والمطر الفعّال واستمرارية ميزان الماء ونظام الري واعتماد الأدلة.");
        out.append("\n\nيمكنك تسجيل عمليات الري والمطر والملاحظات الحقلية لتحسين سجل المزرعة والتقييمات اللاحقة.");
        return out.toString();
    }

    private static String renderTechnicalPresentation(
            FarmEvidencePresentation presentation,
            JsonObject response,
            FarmProfile farm,
            PlotProfile plot,
            String date) {
        StringBuilder out = new StringBuilder();
        out.append("المزرعة: ").append(farm.getName()).append("\n");
        out.append("القطعة: ").append(plot.getName()).append("\n");
        out.append("تاريخ التقييم: ").append(date).append("\n");
        String assessmentId = scalar(response, "assessment_id", "");
        if (!assessmentId.isEmpty()) {
            out.append("معرّف التقييم المحفوظ: ").append(assessmentId).append("\n");
        }
        if ("POSTGRESQL".equals(scalar(response, "persistence", ""))) {
            out.append("حالة الحفظ: محفوظ في قاعدة بيانات RootPulse\n");
        }
        out.append("\n").append(presentation.getMessageArabic()).append("\n");
        out.append("حالة العرض: ").append(presentation.getState().name()).append("\n");
        out.append("المصادر المرتبطة: ").append(presentation.getMappedSourceCount()).append("\n");
        out.append("الأدلة غير المطبعة: ")
                .append(presentation.getRetainedUnnormalizedCount()).append("\n");

        JsonObject data = object(response, "data");
        if (data != null) {
            out.append("\nحالة محرك التقييم: ")
                    .append(scalar(data, "assessment_status", "غير محدد"));
            JsonObject assessment = object(data, "assessment");
            JsonObject evidence = object(assessment, "evidence");
            if (evidence != null) {
                out.append("\n\nملخص الأدلة التي دخلت التقييم:");
                appendEvidence(out, evidence, "weather", "الطقس", "et0_mm_day");
                appendEvidence(out, evidence, "historical_weather", "الطقس التاريخي");
                appendEvidence(out, evidence, "root_zone_water_balance",
                        "ميزان منطقة الجذور", "depletion_mm", "total_available_water_mm");
                appendEvidence(out, evidence, "sentinel2", "مؤشرات Sentinel-2",
                        "ndvi_median", "ndmi_median", "valid_pixel_fraction");
                appendEvidence(out, evidence, "wapor", "مؤشر WaPOR النسبي",
                        "relative_moisture_percent", "valid_pixel_fraction");
                appendEvidence(out, evidence, "soilgrids", "مرجع خصائص التربة");
                appendEvidence(out, evidence, "terrain", "السياق التضاريسي");
            } else {
                out.append("\nلم يكتمل التقييم الموحد؛ قد تكون الأدلة جُمعت مع تأجيل مرحلة التقييم.");
            }
            JsonObject forecast = object(data, "forecast_water_balance");
            if (forecast != null) {
                out.append("\nحالة تحليل ميزان الماء المستقبلي: ")
                        .append(scalar(forecast, "status", "غير محدد"))
                        .append(" — ")
                        .append(scalar(forecast, "reason", "لا يوجد سبب إضافي"));
            }
            JsonObject spinup = object(data, "historical_root_zone_spinup");
            if (spinup != null) {
                out.append("\nحالة إعادة بناء الحالة التاريخية للجذور: ")
                        .append(scalar(spinup, "status", "غير محدد"))
                        .append(" — ")
                        .append(scalar(spinup, "reason", "لا يوجد سبب إضافي"));
            }
        }

        out.append("\n\nحالة المصادر الخام:");
        for (String source : presentation.getSourceSummariesArabic()) {
            out.append("\n• ").append(source);
        }
        out.append("\n\nتفسير مهم: ET0 هو طلب جوي مرجعي وليس استهلاك المحصول؛ "
                + "NDVI/NDMI مؤشرات طيفية وليست رطوبة الجذور؛ WaPOR مؤشر رطوبة نسبي "
                + "وليس قياساً مباشراً لمنطقة الجذور. لا يصدر هذا التقييم أمراً بالري "
                + "ولا يمثل اعتماداً حقلياً.");
        return out.toString();
    }

    private static void appendEvidence(
            StringBuilder out, JsonObject evidence, String key, String label,
            String... metricKeys) {
        JsonObject item = object(evidence, key);
        if (item == null) return;
        out.append("\n• ").append(label).append(": ")
                .append(scalar(item, "status",
                        Boolean.parseBoolean(scalar(item, "available", "false"))
                                ? "متاح" : "غير متاح"));
        for (String metric : metricKeys) {
            String value = scalar(item, metric, "");
            if (!value.isEmpty()) {
                out.append(" | ").append(metric).append(" = ").append(value);
            }
        }
        String reason = scalar(item, "reason", "");
        if (!reason.isEmpty()) out.append(" | السبب: ").append(reason);
    }

    private static JsonObject object(JsonObject parent, String key) {
        if (parent == null || !parent.has(key) || !parent.get(key).isJsonObject()) {
            return null;
        }
        return parent.getAsJsonObject(key);
    }

    private static String scalar(JsonObject object, String key, String fallback) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()) return fallback;
        try {
            return object.get(key).getAsString();
        } catch (RuntimeException ignored) {
            return fallback;
        }
    }

    private void setBusy(boolean busy, String message) {
        loginButton.setEnabled(!busy);
        boolean sessionActive = accessToken != null
                && System.currentTimeMillis() < tokenExpiresAtMillis
                && farmerDatabaseReady;
        evaluateButton.setEnabled(!busy && sessionActive);
        if (historyButton != null) historyButton.setEnabled(!busy && sessionActive);
        if (intelligenceButton != null) intelligenceButton.setEnabled(!busy && sessionActive);
        if (message != null) statusView.setText(message);
    }

    private TextView text(String value, int size, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(0xFF26332B);
        view.setGravity(Gravity.RIGHT);
        view.setTextDirection(View.TEXT_DIRECTION_RTL);
        view.setTypeface(android.graphics.Typeface.DEFAULT,
                bold ? android.graphics.Typeface.BOLD : android.graphics.Typeface.NORMAL);
        view.setPadding(0, dp(6), 0, dp(6));
        return view;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private static String safeMessage(Exception exception) {
        String message = exception.getMessage();
        return message == null || message.trim().isEmpty()
                ? exception.getClass().getSimpleName() : message;
    }

    @Override
    protected void onDestroy() {
        try {
            executor.execute(() -> {
                if (farmRepository != null) {
                    farmRepository.close();
                    farmRepository = null;
                }
                if (plotRepository != null) {
                    plotRepository.close();
                    plotRepository = null;
                }
            });
        } catch (RuntimeException ignored) {
            // Executor is already shutting down.
        }
        executor.shutdown();
        accessToken = null;
        tokenExpiresAtMillis = 0L;
        sessionBaseUrl = null;
        sessionSubject = null;
        super.onDestroy();
    }
}
