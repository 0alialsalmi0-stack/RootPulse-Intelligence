package com.rootpulse.intelligence;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.Context;
import android.graphics.Color;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.text.InputType;
import android.text.method.LinkMovementMethod;
import android.text.util.Linkify;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.Toast;
import android.widget.TextView;

import com.rootpulse.integration.GatewaySyncOutbox;
import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;
import com.rootpulse.intelligence.data.remote.PilotSessionStore;
import com.rootpulse.intelligence.data.remote.StandaloneSyncScheduler;
import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.local.FarmWeatherSnapshotStore;
import com.rootpulse.intelligence.data.local.PlotRepository;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalogLoader;
import com.rootpulse.intelligence.data.remote.OpenMeteoForecastClient;
import com.rootpulse.intelligence.data.remote.FarmWeatherSnapshotFetcher;
import com.rootpulse.intelligence.data.remote.RootPulseApiClient;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.FarmOperation;
import com.rootpulse.intelligence.models.PlotProfile;
import com.rootpulse.intelligence.science.OpenMeteoEt0Adapter;
import com.rootpulse.intelligence.science.FarmWeatherNarrative;
import com.rootpulse.intelligence.science.FarmDataReadiness;
import com.rootpulse.intelligence.science.CropPhenologyReferenceResolver;

import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.HashMap;
import java.util.Map;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Arabic-first RootPulse home screen with offline farms, forecast retrieval,
 * and an optional public backend health check.
 */
public final class MainActivity extends Activity {

    private static final int COLOR_BACKGROUND = Color.rgb(246, 248, 245);
    private static final int COLOR_PRIMARY = Color.rgb(32, 91, 66);
    private static final int COLOR_TEXT = Color.rgb(35, 45, 39);
    private static final int COLOR_MUTED = Color.rgb(102, 113, 106);
    private static final int COLOR_CARD = Color.WHITE;

    private final ExecutorService networkExecutor =
            Executors.newSingleThreadExecutor();
    private final ExecutorService databaseExecutor =
            Executors.newSingleThreadExecutor();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final AtomicLong farmListGeneration = new AtomicLong();
    private volatile boolean activityDestroyed;

    private FarmRepository farmRepository;
    private PlotRepository plotRepository;
    private LinearLayout farmListContainer;
    private TextView emptyState;
    private TextView apiStatus;
    private TextView syncStatus;
    private Button syncNowButton;
    private final Map<String, Long> automaticWeatherFetchAt = new HashMap<>();
    private static final long AUTOMATIC_WEATHER_REFRESH_INTERVAL_MILLIS =
            30L * 60L * 1000L;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(COLOR_PRIMARY);
        getWindow().setNavigationBarColor(Color.rgb(22, 64, 47));
        setContentView(createContentView());
        farmRepository = new FarmRepository(this);
        plotRepository = new PlotRepository(this);
        WeatherRefreshScheduler.ensureScheduled(this);
        if (!BuildConfig.ROOTPULSE_API_BASE_URL.trim().isEmpty()) {
            checkRootPulseApi();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshFarmList();
        refreshSyncStatus();
    }

    @Override
    protected void onDestroy() {
        activityDestroyed = true;
        farmListGeneration.incrementAndGet();
        networkExecutor.shutdownNow();
        // Queue repository closure after all accepted database work. Repositories
        // are confined to this single executor, so no in-flight query is closed.
        try {
            databaseExecutor.execute(() -> {
                if (farmRepository != null) {
                    farmRepository.close();
                    farmRepository = null;
                }
                if (plotRepository != null) {
                    plotRepository.close();
                    plotRepository = null;
                }
            });
        } catch (java.util.concurrent.RejectedExecutionException ignored) {
            // The executor can only be rejected if shutdown has already started.
        }
        databaseExecutor.shutdown();
        super.onDestroy();
    }

    private View createContentView() {
        ScrollView scrollView = new ScrollView(this);
        scrollView.setFillViewport(true);
        scrollView.setBackgroundColor(COLOR_BACKGROUND);

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(20), dp(24), dp(20), dp(28));
        page.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        scrollView.addView(page);

        TextView brand = text("RootPulse Intelligence", 14, COLOR_PRIMARY, true);
        page.addView(brand);

        TextView title = text("نبض الجذور", 30, COLOR_TEXT, true);
        title.setPadding(0, dp(8), 0, dp(4));
        page.addView(title);

        TextView subtitle = text(
                "إدارة المزارع والمياه والري الزراعي في حضرموت",
                15, COLOR_MUTED, false);
        subtitle.setPadding(0, 0, 0, dp(18));
        page.addView(subtitle);

        LinearLayout todayCard = card();
        todayCard.setBackgroundColor(Color.rgb(230, 244, 236));
        todayCard.addView(text("حالة الري اليوم", 17, COLOR_PRIMARY, true));
        todayCard.addView(text(
                "لا توجد توصية ري معتمدة حالياً. ستظهر التوصية عندما تكتمل بيانات الطقس والمحصول والتربة وحدود الحقل وتتحقق جودتها.",
                15, COLOR_TEXT, false));
        Button whyButton = new Button(this);
        whyButton.setText("كيف نصل إلى القرار؟");
        whyButton.setOnClickListener(v -> new AlertDialog.Builder(this)
                .setTitle("مصادر القرار")
                .setMessage("تعتمد المنظومة على بيانات الطقس، وصور الأقمار المجانية بعد معالجتها والتحقق من جودتها، وبيانات المحاصيل والتربة المنشورة علمياً. لا نحول مؤشر الغطاء النباتي إلى رطوبة جذور، ولا نصدر كمية ري عند نقص الأدلة.")
                .setPositiveButton("حسناً", null)
                .show());
        todayCard.addView(whyButton);
        page.addView(todayCard);

        LinearLayout indicators = new LinearLayout(this);
        indicators.setOrientation(LinearLayout.HORIZONTAL);
        indicators.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        indicators.setWeightSum(3f);
        indicators.addView(summaryTile("🌤️", "الطقس", "حسب الموقع"));
        indicators.addView(summaryTile("🛰️", "الأقمار", "بانتظار تحليل الصور"));
        indicators.addView(summaryTile("🟫", "التربة", "لا توجد قراءة مباشرة"));
        page.addView(indicators);

        LinearLayout technicalCard = card();
        technicalCard.setVisibility(View.GONE);
        technicalCard.addView(text("حالة الاتصال بالخادم", 14, COLOR_MUTED, true));
        apiStatus = text(
                BuildConfig.ROOTPULSE_API_BASE_URL.trim().isEmpty()
                        ? "لم يضبط عنوان الخدمة بعد."
                        : "جارٍ فحص الاتصال...",
                13, COLOR_MUTED, false);
        technicalCard.addView(apiStatus);
        Button checkApi = new Button(this);
        checkApi.setText("فحص الاتصال");
        checkApi.setOnClickListener(v -> checkRootPulseApi());
        technicalCard.addView(checkApi);
        page.addView(technicalCard);

        Button technicalToggle = new Button(this);
        technicalToggle.setText("تفاصيل الاتصال (للدعم الفني)");
        technicalToggle.setOnClickListener(v -> technicalCard.setVisibility(
                technicalCard.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE));
        page.addView(technicalToggle);

        TextView farmsTitle = text("مزارعي", 21, COLOR_TEXT, true);
        farmsTitle.setPadding(0, dp(24), 0, dp(10));
        page.addView(farmsTitle);

        Button addFarm = new Button(this);
        addFarm.setText("إضافة مزرعة — خطوات مبسطة");
        addFarm.setTextSize(15);
        addFarm.setTextColor(Color.WHITE);
        addFarm.setBackgroundTintList(
                android.content.res.ColorStateList.valueOf(COLOR_PRIMARY)
        );
        addFarm.setOnClickListener(v ->
                startActivity(new Intent(this, GuidedFarmSetupActivity.class))
        );
        page.addView(addFarm);

        Button pilotConnection = new Button(this);
        pilotConnection.setText("الدخول إلى حساب المزرعة / تحديث المزامنة");
        pilotConnection.setTextSize(14);
        pilotConnection.setOnClickListener(v ->
                startActivity(new Intent(this, PilotConnectionActivity.class))
        );
        page.addView(pilotConnection);

        LinearLayout syncCard = card();
        syncCard.addView(text("مزامنة بيانات المزارع", 16, COLOR_PRIMARY, true));
        syncStatus = text(
                "البيانات محفوظة على الهاتف. سجّل الدخول لربطها بحسابك ومزامنتها.",
                13, COLOR_MUTED, false);
        syncCard.addView(syncStatus);
        syncNowButton = new Button(this);
        syncNowButton.setText("تسجيل الدخول / تحديث المزامنة");
        syncNowButton.setOnClickListener(v -> {
            try {
                PilotSessionStore.Session session =
                        new PilotSessionStore(getApplicationContext()).load();
                if (session == null || !session.isValidAt(System.currentTimeMillis())) {
                    startActivity(new Intent(this, PilotConnectionActivity.class));
                } else {
                    StandaloneSyncScheduler.syncNow(getApplicationContext());
                    refreshSyncStatus();
                }
            } catch (java.io.IOException unavailable) {
                startActivity(new Intent(this, PilotConnectionActivity.class));
            }
        });
        syncCard.addView(syncNowButton);
        page.addView(syncCard);

        emptyState = text(
                "لا توجد مزارع محفوظة حتى الآن. أضف مزرعتك الأولى للبدء.",
                14, COLOR_MUTED, false);
        emptyState.setPadding(0, dp(18), 0, dp(8));
        page.addView(emptyState);

        farmListContainer = new LinearLayout(this);
        farmListContainer.setOrientation(LinearLayout.VERTICAL);
        farmListContainer.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        farmListContainer.setPadding(0, dp(10), 0, 0);
        page.addView(farmListContainer);

        TextView note = text(
                "ET0 التقديري والمطر الخام لا يكفيان وحدهما لتحديد كمية الري. المطر الخام ليس مطرًا فعالًا، وخصائص التربة غير الموثقة لا تُعامل كقياسات.",
                12, COLOR_MUTED, false);
        note.setPadding(dp(4), dp(22), dp(4), 0);
        page.addView(note);

        TextView footer = text("الإصدار 0.3.0 • قيد التطوير", 12, COLOR_MUTED, false);
        footer.setGravity(Gravity.CENTER);
        footer.setPadding(0, dp(24), 0, 0);
        page.addView(footer);

        return scrollView;
    }

    private void refreshSyncStatus() {
        if (activityDestroyed || syncStatus == null || syncNowButton == null) return;
        try {
            databaseExecutor.execute(() -> {
                String message;
                boolean sessionActive = false;
                try {
                    PilotSessionStore.Session session =
                            new PilotSessionStore(getApplicationContext()).load();
                    if (session == null || !session.isValidAt(System.currentTimeMillis())) {
                        message = "البيانات محفوظة على الهاتف. سجّل الدخول لمزامنتها مع الخادم.";
                    } else {
                        sessionActive = true;
                        FarmDatabaseHelper helper = new FarmDatabaseHelper(getApplicationContext());
                        try {
                            android.database.sqlite.SQLiteDatabase db = helper.getReadableDatabase();
                            int pending = GatewaySyncOutbox.countByStatus(
                                    db, session.getSubject(), GatewaySyncOutbox.PENDING);
                            int dead = GatewaySyncOutbox.countByStatus(
                                    db, session.getSubject(), GatewaySyncOutbox.DEAD_LETTER);
                            int acknowledged = GatewaySyncOutbox.countByStatus(
                                    db, session.getSubject(), GatewaySyncOutbox.ACKNOWLEDGED);
                            message = "المزامنة مرتبطة بحسابك. المؤكد: " + acknowledged
                                    + " • بانتظار الإرسال: " + pending
                                    + " • يحتاج مراجعة: " + dead;
                        } finally {
                            helper.close();
                        }
                    }
                } catch (Exception failure) {
                    message = "تعذر قراءة حالة المزامنة حالياً. ستظل بيانات المزرعة محفوظة على الهاتف.";
                }
                final String result = message;
                final boolean active = sessionActive;
                mainHandler.post(() -> {
                    if (activityDestroyed || isFinishing() || isDestroyed()
                            || syncStatus == null || syncNowButton == null) return;
                    syncStatus.setText(result);
                    syncNowButton.setText(active ? "مزامنة البيانات الآن" : "تسجيل الدخول للمزامنة");
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException ignored) {
            // Activity is already shutting down.
        }
    }

    private void refreshFarmList() {
        if (activityDestroyed || farmRepository == null || farmListContainer == null) {
            return;
        }
        final long generation = farmListGeneration.incrementAndGet();
        farmListContainer.removeAllViews();
        if (emptyState != null) emptyState.setVisibility(View.GONE);
        databaseExecutor.execute(() -> {
            try {
                List<FarmProfile> farms = farmRepository.getAll();
                Map<String, Integer> operationCounts =
                        farmRepository.getRecentOperationCounts(3);
                List<FarmCardData> cards = new java.util.ArrayList<>();
                long nowMillis = System.currentTimeMillis();
                for (FarmProfile farm : farms) {
                    int recentOperationCount = operationCounts.containsKey(farm.getFarmId())
                            ? operationCounts.get(farm.getFarmId()) : 0;
                    FarmWeatherSnapshotStore.Snapshot weather =
                            FarmWeatherSnapshotStore.get(getApplicationContext(), farm.getFarmId());
                    if (weather != null && !weather.matchesCoordinates(
                            farm.getLatitude(), farm.getLongitude())) {
                        FarmWeatherSnapshotStore.remove(getApplicationContext(), farm.getFarmId());
                        weather = null;
                    }
                    CropPhenologyReferenceResolver.Result phenology =
                            CropPhenologyReferenceResolver.resolveForFarm(
                                    getApplicationContext(), farm, weather, nowMillis);
                    cards.add(new FarmCardData(
                            farm, recentOperationCount, weather, phenology,
                            resolveCropNameArabic(farm.getCropCode())));
                }
                final List<FarmCardData> result = cards;
                mainHandler.post(() -> {
                    if (!shouldApplyFarmListResult(generation, farmListGeneration.get(),
                            activityDestroyed, isFinishing()) || isDestroyed()
                            || farmListContainer == null || emptyState == null) {
                        return;
                    }
                    farmListContainer.removeAllViews();
                    if (result.isEmpty()) {
                        emptyState.setText(
                                "لا توجد مزارع محفوظة حتى الآن. أضف مزرعتك الأولى للبدء.");
                        emptyState.setVisibility(View.VISIBLE);
                    } else {
                        emptyState.setVisibility(View.GONE);
                    }
                    for (FarmCardData data : result) {
                        farmListContainer.addView(createFarmCard(data));
                    }
                });
            } catch (Exception exception) {
                final String message = safeMessage(exception);
                mainHandler.post(() -> {
                    if (!shouldApplyFarmListResult(generation, farmListGeneration.get(),
                            activityDestroyed, isFinishing()) || isDestroyed()
                            || farmListContainer == null) return;
                    farmListContainer.removeAllViews();
                    if (emptyState != null) {
                        emptyState.setText("تعذر تحميل المزارع محليًا: " + message);
                        emptyState.setVisibility(View.VISIBLE);
                    }
                });
            }
        });
    }

    private View createFarmCard(FarmCardData data) {
        FarmProfile farm = data.farm;
        LinearLayout layout = card();
        layout.addView(text(farm.getName(), 20, COLOR_PRIMARY, true));

        String cropName = data.cropName;
        layout.addView(text(
                "🌱 " + cropName + (farm.getAreaHectares() != null
                        ? "  •  " + format(farm.getAreaHectares()) + " هكتار" : ""),
                15, COLOR_TEXT, false));

        String location = farm.getLatitude() == null
                ? "الموقع لم يُحدد بعد"
                : FarmProfile.LOCATION_BOUNDARY_CENTROID.equals(farm.getLocationSource())
                ? "تم تحديد مركز المزرعة من حدود القطعة لربط الطقس"
                : "تم ربط المزرعة بنقطة موقع";
        layout.addView(text(location, 13, COLOR_MUTED, false));

        LinearLayout statusTiles = new LinearLayout(this);
        statusTiles.setOrientation(LinearLayout.HORIZONTAL);
        statusTiles.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        statusTiles.setWeightSum(2f);
        statusTiles.addView(compactTile("🛰️ الأقمار",
                "لم تكتمل معالجة صور الحقل"));
        statusTiles.addView(compactTile("🟫 رطوبة الجذور",
                "لا توجد قراءة مباشرة"));
        layout.addView(statusTiles);

        layout.addView(text(
                data.recentOperationCount == 0
                        ? "لا توجد عمليات مسجلة بعد."
                        : "آخر العمليات المسجلة: " + data.recentOperationCount,
                13, COLOR_MUTED, false));

        LinearLayout weatherHeading = new LinearLayout(this);
        weatherHeading.setOrientation(LinearLayout.HORIZONTAL);
        weatherHeading.setGravity(Gravity.CENTER_VERTICAL);
        weatherHeading.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        WeatherIconView weatherIcon = new WeatherIconView(this);
        LinearLayout.LayoutParams weatherIconParams =
                new LinearLayout.LayoutParams(dp(42), dp(42));
        weatherIconParams.setMargins(0, 0, dp(8), 0);
        weatherHeading.addView(weatherIcon, weatherIconParams);
        weatherHeading.addView(text("الطقس المحلي للمزرعة", 16, COLOR_PRIMARY, true));
        layout.addView(weatherHeading);

        FarmWeatherSnapshotStore.Snapshot cachedWeather = data.weather;
        long nowMillis = System.currentTimeMillis();
        CropPhenologyReferenceResolver.Result phenology = data.phenology;
        TextView phenologyResult = text(
                buildCropPhenologyNarrative(phenology),
                14, COLOR_TEXT, true);
        layout.addView(phenologyResult);

        TextView weatherResult = text(
                farm.getLatitude() == null || farm.getLongitude() == null
                        ? "حدد موقع المزرعة أو احفظ حدود قطعة لاحتساب مركزها وعرض الطقس."
                        : cachedWeather == null
                        ? "لا توجد توقعات محفوظة بعد؛ جارٍ طلب أحدث بيانات الطقس..."
                        : buildFarmWeatherNarrative(farm, cachedWeather),
                14, COLOR_TEXT, false);
        weatherResult.setPadding(0, dp(10), 0, dp(4));
        layout.addView(weatherResult);

        Button weatherButton = new Button(this);
        weatherButton.setText("تحديث الطقس");
        weatherButton.setEnabled(farm.getLatitude() != null
                && farm.getLongitude() != null);
        weatherButton.setOnClickListener(v ->
                loadFarmWeather(farm, weatherResult, weatherButton, phenologyResult));
        boolean cachedWeatherIsRecent = cachedWeather != null
                && nowMillis >= cachedWeather.getRetrievedAtMillis()
                && nowMillis - cachedWeather.getRetrievedAtMillis()
                < AUTOMATIC_WEATHER_REFRESH_INTERVAL_MILLIS;
        if (farm.getLatitude() != null && farm.getLongitude() != null
                && !cachedWeatherIsRecent
                && shouldAutomaticallyRefreshWeather(automaticWeatherFetchAt,
                farm.getFarmId(), nowMillis)) {
            loadFarmWeather(farm, weatherResult, weatherButton, phenologyResult);
        }
        layout.addView(weatherButton);

        Button assessmentButton = new Button(this);
        assessmentButton.setText("فحص حالة هذه المزرعة");
        assessmentButton.setTextSize(14);
        assessmentButton.setOnClickListener(v -> {
            Intent assessmentIntent = new Intent(this, PilotConnectionActivity.class);
            assessmentIntent.putExtra(PilotConnectionActivity.EXTRA_FARM_ID, farm.getFarmId());
            startActivity(assessmentIntent);
        });
        layout.addView(assessmentButton);

        Button calendarButton = new Button(this);
        calendarButton.setText("التقويم الزراعي الموسمي");
        calendarButton.setOnClickListener(v -> {
            Intent calendarIntent = new Intent(this, AgriculturalCalendarActivity.class);
            calendarIntent.putExtra(AgriculturalCalendarActivity.EXTRA_CROP_CODE,
                    farm.getCropCode());
            startActivity(calendarIntent);
        });
        layout.addView(calendarButton);
        Button manageButton = new Button(this);
        manageButton.setText("إدارة المزرعة");
        manageButton.setOnClickListener(v ->
                showFarmActions(farm, weatherResult, weatherButton, phenologyResult));
        layout.addView(manageButton);
        return layout;
    }

    private String buildCropPhenologyNarrative(
            CropPhenologyReferenceResolver.Result result
    ) {
        String narrative = "🌿 مرحلة النمو المرجعية: " + cropPhenologyLabel(result);
        if (result != null && (
                "STAGE_RESOLVED".equals(result.getStatus())
                || "STAGE_AMBIGUOUS".equals(result.getStatus())
                || "REFERENCE_DURATION_CONFLICT".equals(result.getStatus()))) {
            narrative += "\nتقدير زمني من مرجع FAO-56، وليس رصداً مباشراً لحالة النبات.";
        }
        return narrative;
    }

    private String cropPhenologyLabel(
            CropPhenologyReferenceResolver.Result result
    ) {
        if (result == null) {
            return "غير متاحة";
        }
        String status = result.getStatus();
        if ("STAGE_RESOLVED".equals(status) && !result.getPossibleStages().isEmpty()) {
            return stageNameArabic(result.getPossibleStages().get(0));
        }
        if ("STAGE_AMBIGUOUS".equals(status)) {
            List<String> labels = new java.util.ArrayList<>();
            for (String stage : result.getPossibleStages()) {
                if (!"CYCLE_COMPLETE".equals(stage)
                        && !"REFERENCE_DURATION_CONFLICT".equals(stage)) {
                    labels.add(stageNameArabic(stage));
                }
            }
            return labels.isEmpty() ? "أكثر من احتمال مرجعي"
                    : android.text.TextUtils.join(" أو ", labels);
        }
        if ("REFERENCE_DURATION_CONFLICT".equals(status)) {
            return "غير محسومة — تعارض في مدد المرجع";
        }
        if ("REFERENCE_CYCLE_COMPLETE".equals(status)) {
            return "انتهت المدة المرجعية للدورة";
        }
        if ("PLANTING_DATE_MISSING".equals(status)) {
            return "غير محددة — تاريخ الزراعة غير مسجل";
        }
        if ("FARM_TIMEZONE_UNAVAILABLE".equals(status)) {
            return "ستظهر بعد تحديد المنطقة الزمنية";
        }
        if ("NO_APPLICABLE_PLANTING_WINDOW".equals(status)) {
            return "غير محددة — لا يوجد سيناريو مطابق";
        }
        if ("STAGE_DURATION_REFERENCE_UNAVAILABLE".equals(status)
                || "UNSUPPORTED_CROP".equals(status)) {
            return "لا يتوفر مرجع مناسب لهذا المحصول";
        }
        return "غير محسومة حالياً";
    }

    private String stageNameArabic(String stage) {
        switch (stage) {
            case "INITIAL":
                return "المرحلة الابتدائية";
            case "DEVELOPMENT":
                return "مرحلة التطور";
            case "MID_SEASON":
                return "منتصف الموسم";
            case "LATE_SEASON":
                return "المرحلة المتأخرة";
            default:
                return "مرحلة غير محددة";
        }
    }

    /**
     * Draws the farm weather glyph with Canvas so it does not depend on the
     * device's emoji font or colour-emoji support.
     */
    private final class WeatherIconView extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

        WeatherIconView(Context context) {
            super(context);
            setContentDescription("أيقونة الطقس المحلي للمزرعة");
            setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            float scale = getResources().getDisplayMetrics().density;
            canvas.save();
            canvas.scale(scale, scale);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(2.2f);
            paint.setStrokeCap(Paint.Cap.ROUND);
            paint.setColor(Color.rgb(226, 157, 39));
            float sunX = 15f, sunY = 15f;
            canvas.drawCircle(sunX, sunY, 6f, paint);
            for (int angle = 0; angle < 360; angle += 45) {
                double radians = Math.toRadians(angle);
                canvas.drawLine(
                        sunX + (float) Math.cos(radians) * 9f,
                        sunY + (float) Math.sin(radians) * 9f,
                        sunX + (float) Math.cos(radians) * 12f,
                        sunY + (float) Math.sin(radians) * 12f,
                        paint);
            }
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(Color.rgb(105, 139, 157));
            canvas.drawCircle(23f, 27f, 7f, paint);
            canvas.drawCircle(31f, 24f, 9f, paint);
            canvas.drawCircle(38f, 28f, 6f, paint);
            canvas.drawRoundRect(19f, 27f, 42f, 34f, 4f, 4f, paint);
            canvas.restore();
        }
    }

    private LinearLayout summaryTile(String emoji, String label, String value) {
        LinearLayout tile = new LinearLayout(this);
        tile.setOrientation(LinearLayout.VERTICAL);
        tile.setGravity(Gravity.CENTER);
        tile.setPadding(dp(6), dp(12), dp(6), dp(12));
        tile.setBackgroundColor(Color.WHITE);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        params.setMargins(dp(3), dp(8), dp(3), dp(8));
        tile.setLayoutParams(params);
        tile.addView(text(emoji, 23, COLOR_TEXT, true));
        tile.addView(text(label, 14, COLOR_PRIMARY, true));
        tile.addView(text(value, 11, COLOR_MUTED, false));
        return tile;
    }

    private LinearLayout compactTile(String title, String value) {
        LinearLayout tile = new LinearLayout(this);
        tile.setOrientation(LinearLayout.VERTICAL);
        tile.setPadding(dp(8), dp(10), dp(8), dp(10));
        tile.setBackgroundColor(Color.rgb(246, 248, 245));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        params.setMargins(dp(3), dp(8), dp(3), dp(8));
        tile.setLayoutParams(params);
        tile.addView(text(title, 13, COLOR_PRIMARY, true));
        tile.addView(text(value, 12, COLOR_MUTED, false));
        return tile;
    }

    private void showFarmActions(
            FarmProfile farm,
            TextView weatherResult,
            Button weatherButton,
            TextView phenologyResult
    ) {
        String[] actions = {
                "تعديل بيانات المزرعة",
                "تحديد / إدارة حدود القطع الزراعية",
                "عرض سجل المزرعة والقطع",
                "تسجيل عملية أو ملاحظة",
                "تحديث الطقس",
                "حذف المزرعة"
        };
        new AlertDialog.Builder(this)
                .setTitle(farm.getName())
                .setItems(actions, (dialog, index) -> {
                    if (index == 0) {
                        Intent intent = new Intent(this, GuidedFarmSetupActivity.class);
                        intent.putExtra(GuidedFarmSetupActivity.EXTRA_FARM_ID, farm.getFarmId());
                        startActivity(intent);
                    } else if (index == 1) {
                        Intent boundaryIntent = new Intent(this, PlotBoundaryActivity.class);
                        boundaryIntent.putExtra(PlotBoundaryActivity.EXTRA_FARM_ID, farm.getFarmId());
                        startActivity(boundaryIntent);
                    } else if (index == 2) {
                        Intent historyIntent = new Intent(this, FarmHistoryActivity.class);
                        historyIntent.putExtra(FarmHistoryActivity.EXTRA_FARM_ID, farm.getFarmId());
                        startActivity(historyIntent);
                    } else if (index == 3) {
                        showOperationTypeChooser(farm);
                    } else if (index == 4) {
                        if (farm.getLatitude() == null || farm.getLongitude() == null) {
                            new AlertDialog.Builder(this)
                                    .setMessage("حدد موقع المزرعة أولاً لعرض الطقس المحلي.")
                                    .setPositiveButton("حسناً", null)
                                    .show();
                        } else {
                            loadFarmWeather(farm, weatherResult, weatherButton, phenologyResult);
                        }
                    } else if (index == 5) {
                        confirmDeleteFarm(farm);
                    }
                })
                .setNegativeButton("إغلاق", null)
                .show();
    }

    private void confirmDeleteFarm(FarmProfile farm) {
        new AlertDialog.Builder(this)
                .setTitle("حذف المزرعة؟")
                .setMessage("سيؤدي الحذف إلى إزالة ملف المزرعة والقطع الزراعية وسجل العمليات المحلي المرتبط بها. لا يمكن التراجع عن ذلك.")
                .setNegativeButton("إلغاء", null)
                .setPositiveButton("حذف نهائي", (dialog, which) -> {
                    databaseExecutor.execute(() -> {
                        try {
                            int deleted = farmRepository.delete(farm.getFarmId());
                            if (deleted == 1) {
                                FarmWeatherSnapshotStore.remove(
                                        getApplicationContext(), farm.getFarmId());
                            }
                            mainHandler.post(() -> {
                                if (activityDestroyed || isFinishing() || isDestroyed()) return;
                                if (deleted == 1) {
                                    refreshFarmList();
                                    Toast.makeText(this, "تم حذف المزرعة وسجلها المحلي.",
                                            Toast.LENGTH_LONG).show();
                                } else {
                                    Toast.makeText(this, "لم يتم العثور على المزرعة لحذفها.",
                                            Toast.LENGTH_LONG).show();
                                }
                            });
                        } catch (Exception exception) {
                            final String message = safeMessage(exception);
                            mainHandler.post(() -> {
                                if (!activityDestroyed && !isFinishing() && !isDestroyed()) {
                                    Toast.makeText(this, "تعذر حذف المزرعة: " + message,
                                            Toast.LENGTH_LONG).show();
                                }
                            });
                        }
                    });
                })
                .show();
    }

    private void showOperationTypeChooser(FarmProfile farm) {
        FarmOperation.Type[] types = new FarmOperation.Type[]{
                FarmOperation.Type.IRRIGATION,
                FarmOperation.Type.OBSERVED_RAINFALL,
                FarmOperation.Type.FIELD_OBSERVATION
        };
        String[] labels = new String[]{
                "تسجيل عملية ري",
                "تسجيل أمطار مرصودة",
                "إضافة ملاحظة حقلية"
        };
        new AlertDialog.Builder(this)
                .setTitle("ما العملية التي تريد تسجيلها؟")
                .setItems(labels, (dialog, index) ->
                        showOperationEntryDialog(farm, types[index]))
                .setNegativeButton("إلغاء", null)
                .show();
    }

    private void showOperationEntryDialog(
            FarmProfile farm,
            FarmOperation.Type type
    ) {
        databaseExecutor.execute(() -> {
            try {
                List<PlotProfile> plots = plotRepository.getByFarmId(farm.getFarmId());
                mainHandler.post(() -> {
                    if (!activityDestroyed && !isFinishing() && !isDestroyed()) {
                        showOperationEntryDialogWithPlots(farm, type, plots);
                    }
                });
            } catch (Exception exception) {
                final String message = safeMessage(exception);
                mainHandler.post(() -> {
                    if (!activityDestroyed && !isFinishing() && !isDestroyed()) {
                        Toast.makeText(this, "تعذر تحميل القطع الزراعية: " + message,
                                Toast.LENGTH_LONG).show();
                    }
                });
            }
        });
    }

    private void showOperationEntryDialogWithPlots(
            FarmProfile farm,
            FarmOperation.Type type,
            List<PlotProfile> farmPlots
    ) {
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(16), dp(8), dp(16), 0);

        TextView timing = text(
                "سيُحفظ وقت التسجيل الحالي. يمكنك توثيق تفاصيل العملية في الملاحظات.",
                12, COLOR_MUTED, false);
        form.addView(timing);

        EditText amountInput = null;
        Spinner basisSpinner = null;
        EditText sourceInput = null;

        if (type != FarmOperation.Type.FIELD_OBSERVATION) {
            amountInput = new EditText(this);
            amountInput.setSingleLine(true);
            amountInput.setInputType(
                    InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL
            );
            amountInput.setHint(type == FarmOperation.Type.IRRIGATION
                    ? "عمق مياه الري (مم) — اتركه فارغًا إن لم تعرفه"
                    : "عمق المطر المرصود (مم) — مطلوب");
            form.addView(amountInput);

            basisSpinner = new Spinner(this);
            ArrayAdapter<String> basisAdapter = new ArrayAdapter<>(
                    this,
                    android.R.layout.simple_spinner_item,
                    new String[]{"قياس فعلي", "تقدير ميداني"}
            );
            basisAdapter.setDropDownViewResource(
                    android.R.layout.simple_spinner_dropdown_item
            );
            basisSpinner.setAdapter(basisAdapter);
            form.addView(basisSpinner);

            sourceInput = new EditText(this);
            sourceInput.setSingleLine(true);
            sourceInput.setHint("مصدر الكمية: مقياس مطر، عداد تدفق، أو تقدير المزارع");
            form.addView(sourceInput);
        }

        List<String> plotLabels = new java.util.ArrayList<>();
        plotLabels.add("المزرعة بالكامل — لا يُنسب لقطعة محددة");
        for (PlotProfile plot : farmPlots) {
            plotLabels.add(plot.getName());
        }
        TextView plotLabel = text(
                "القطعة المرتبطة بالسجل",
                13, COLOR_TEXT, true
        );
        form.addView(plotLabel);
        Spinner plotSpinner = new Spinner(this);
        ArrayAdapter<String> plotAdapter = new ArrayAdapter<>(
                this,
                android.R.layout.simple_spinner_item,
                plotLabels
        );
        plotAdapter.setDropDownViewResource(
                android.R.layout.simple_spinner_dropdown_item
        );
        plotSpinner.setAdapter(plotAdapter);
        form.addView(plotSpinner);
        TextView plotNote = text(
                "لريّ قطعة محددة اخترها هنا. سجلات الري العامة لا تُوزّع على القطع تلقائياً.",
                11, COLOR_MUTED, false
        );
        form.addView(plotNote);

        EditText notesInput = new EditText(this);
        notesInput.setMinLines(2);
        notesInput.setMaxLines(4);
        notesInput.setGravity(Gravity.TOP | Gravity.START);
        notesInput.setHint(type == FarmOperation.Type.FIELD_OBSERVATION
                ? "اكتب ما لاحظته في الحقل (مطلوب)"
                : "ملاحظات إضافية (اختياري)");
        form.addView(notesInput);

        TextView status = text("", 12, COLOR_MUTED, false);
        form.addView(status);

        String title;
        if (type == FarmOperation.Type.IRRIGATION) {
            title = "تسجيل عملية ري";
        } else if (type == FarmOperation.Type.OBSERVED_RAINFALL) {
            title = "تسجيل أمطار مرصودة";
        } else {
            title = "ملاحظة حقلية";
        }

        final EditText amountField = amountInput;
        final Spinner basisField = basisSpinner;
        final EditText sourceField = sourceInput;

        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle(title)
                .setView(form)
                .setNegativeButton("إلغاء", null)
                .setPositiveButton("حفظ", null)
                .create();

        dialog.setOnShowListener(ignored -> dialog.getButton(
                AlertDialog.BUTTON_POSITIVE
        ).setOnClickListener(view -> {
            try {
                Double depthMm = null;
                FarmOperation.QuantityBasis basis =
                        FarmOperation.QuantityBasis.NOT_QUANTIFIED;
                String source = sourceField == null
                        ? "" : sourceField.getText().toString().trim();

                if (amountField != null) {
                    String rawAmount = amountField.getText().toString().trim();
                    if (!rawAmount.isEmpty()) {
                        depthMm = Double.parseDouble(normalizeNumericInput(rawAmount));
                        basis = basisField.getSelectedItemPosition() == 0
                                ? FarmOperation.QuantityBasis.MEASURED
                                : FarmOperation.QuantityBasis.ESTIMATED;
                    } else if (type == FarmOperation.Type.OBSERVED_RAINFALL) {
                        throw new IllegalArgumentException(
                                "أدخل عمق المطر المرصود بالمليمتر."
                        );
                    }
                }

                int selectedPlotIndex = plotSpinner.getSelectedItemPosition();
                if (type == FarmOperation.Type.IRRIGATION
                        && !farmPlots.isEmpty()
                        && selectedPlotIndex == 0) {
                    throw new IllegalArgumentException(
                            "اختر القطعة التي تمت ريّها. إذا شمل الري عدة قطع، "
                                    + "سجّل كمية كل قطعة على حدة حتى لا نوزّع المياه بالتخمين."
                    );
                }
                FarmOperation operation;
                if (selectedPlotIndex > 0) {
                    PlotProfile selectedPlot = farmPlots.get(selectedPlotIndex - 1);
                    operation = FarmOperation.createForPlot(
                            farm.getFarmId(),
                            selectedPlot.getPlotId(),
                            type,
                            System.currentTimeMillis(),
                            depthMm,
                            basis,
                            source,
                            notesInput.getText().toString()
                    );
                } else {
                    operation = FarmOperation.create(
                            farm.getFarmId(),
                            type,
                            System.currentTimeMillis(),
                            depthMm,
                            basis,
                            source,
                            notesInput.getText().toString()
                    );
                }
                final FarmOperation operationToSave = operation;
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);
                status.setText("جارٍ حفظ السجل محليًا...");
                databaseExecutor.execute(() -> {
                    try {
                        farmRepository.insertOperation(operationToSave);
                        mainHandler.post(() -> {
                            if (activityDestroyed || isFinishing() || isDestroyed()) return;
                            dialog.dismiss();
                            refreshFarmList();
                            Toast.makeText(this, "تم حفظ سجل المزرعة محليًا.",
                                    Toast.LENGTH_SHORT).show();
                        });
                    } catch (Exception exception) {
                        final String message = safeMessage(exception);
                        mainHandler.post(() -> {
                            if (activityDestroyed || isFinishing() || isDestroyed()) return;
                            status.setText("تعذر حفظ السجل: " + message);
                            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
                        });
                    }
                });
            } catch (Exception exception) {
                status.setText("تعذر تجهيز السجل: " + safeMessage(exception));
            }
        }));
        dialog.show();
    }

    static String normalizeNumericInput(String input) {
        if (input == null) {
            return "";
        }
        StringBuilder normalized = new StringBuilder();
        for (int i = 0; i < input.length(); i++) {
            char c = input.charAt(i);
            if (c >= '\u0660' && c <= '\u0669') {
                normalized.append((char) ('0' + c - '\u0660'));
            } else if (c >= '\u06F0' && c <= '\u06F9') {
                normalized.append((char) ('0' + c - '\u06F0'));
            } else if (c == '\u066B' || c == ',') {
                normalized.append('.');
            } else if (c != '\u066C' && !Character.isWhitespace(c)) {
                normalized.append(c);
            }
        }
        return normalized.toString();
    }

    private String formatOperation(FarmOperation operation) {
        SimpleDateFormat dateFormat =
                new SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.ROOT);
        String date = dateFormat.format(
                new java.util.Date(operation.getOccurredAtEpochMillis())
        );

        String typeLabel;
        if (operation.getType() == FarmOperation.Type.IRRIGATION) {
            typeLabel = "ري";
        } else if (operation.getType() == FarmOperation.Type.OBSERVED_RAINFALL) {
            typeLabel = "مطر مرصود";
        } else {
            typeLabel = "ملاحظة حقلية";
        }

        StringBuilder label = new StringBuilder();
        label.append("• ").append(date).append(" — ").append(typeLabel);
        if (operation.getPlotId() != null) {
            label.append(" — معرّف القطعة: ").append(operation.getPlotId());
        } else {
            label.append(" — سجل على مستوى المزرعة");
        }
        if (operation.getWaterDepthMm() == null) {
            label.append(" — الكمية غير مقاسة");
        } else {
            label.append(" — ").append(String.format(
                    Locale.ROOT, "%.1f", operation.getWaterDepthMm()
            )).append(" مم (")
                    .append(operation.getQuantityBasis()
                            == FarmOperation.QuantityBasis.MEASURED
                            ? "قياس" : "تقدير")
                    .append(")");
        }
        if (!operation.getSourceDescription().isEmpty()) {
            label.append(" — المصدر: ").append(operation.getSourceDescription());
        }
        if (!operation.getNotes().isEmpty()) {
            label.append("\n").append(operation.getNotes());
        }
        return label.toString();
    }

    static boolean shouldApplyFarmListResult(
            long requestedGeneration,
            long currentGeneration,
            boolean destroyed,
            boolean finishing
    ) {
        return !destroyed && !finishing && requestedGeneration == currentGeneration;
    }

    static boolean shouldAutomaticallyRefreshWeather(
            Map<String, Long> attempts, String farmId, long nowMillis
    ) {
        if (attempts == null || farmId == null || farmId.trim().isEmpty()) {
            return false;
        }
        Long previousAttempt = attempts.get(farmId);
        if (previousAttempt != null
                && nowMillis - previousAttempt < AUTOMATIC_WEATHER_REFRESH_INTERVAL_MILLIS) {
            return false;
        }
        attempts.put(farmId, nowMillis);
        return true;
    }

    private void loadFarmWeather(
            FarmProfile farm,
            TextView resultView,
            Button button,
            TextView phenologyView
    ) {
        if (farm.getLatitude() == null || farm.getLongitude() == null) {
            resultView.setText("أضف موقع المزرعة لعرض الطقس.");
            return;
        }

        button.setEnabled(false);
        resultView.setText("جارٍ تحديث الطقس...");
        networkExecutor.execute(() -> {
            String result;
            try {
                FarmWeatherSnapshotStore.Snapshot snapshot =
                        FarmWeatherSnapshotFetcher.fetchAndStore(
                                getApplicationContext(), farm, System.currentTimeMillis());
                result = buildFarmWeatherNarrative(farm, snapshot);
            } catch (Exception exception) {
                FarmWeatherSnapshotStore.Snapshot cached =
                        FarmWeatherSnapshotStore.get(getApplicationContext(), farm.getFarmId());
                if (cached != null && cached.matchesCoordinates(
                        farm.getLatitude(), farm.getLongitude())) {
                    result = buildFarmWeatherNarrative(farm, cached)
                            + "\\nتعذر التحديث الآن؛ نعرض آخر بيانات محفوظة.";
                } else {
                    result = "تعذر تحديث الطقس الآن. حاول مجدداً عند توفر الإنترنت.";
                }
            }

            FarmWeatherSnapshotStore.Snapshot latestSnapshot =
                    FarmWeatherSnapshotStore.get(getApplicationContext(), farm.getFarmId());
            CropPhenologyReferenceResolver.Result phenology =
                    CropPhenologyReferenceResolver.resolveForFarm(
                            getApplicationContext(), farm, latestSnapshot,
                            System.currentTimeMillis());
            final String finalResult = result;
            final String finalPhenology = buildCropPhenologyNarrative(phenology);
            mainHandler.post(() -> {
                if (isFinishing() || isDestroyed()) {
                    return;
                }
                resultView.setText(finalResult);
                Linkify.addLinks(resultView, Linkify.WEB_URLS);
                resultView.setMovementMethod(LinkMovementMethod.getInstance());
                phenologyView.setText(finalPhenology);
                button.setEnabled(true);
            });
        });
    }

    private String buildFarmWeatherNarrative(
            FarmProfile farm,
            FarmWeatherSnapshotStore.Snapshot snapshot
    ) {
        if (farm == null || snapshot == null) {
            throw new IllegalArgumentException("Farm and cached weather snapshot are required.");
        }
        Double rainfall = snapshot.getRawPrecipitationMm();
        Double minimum = snapshot.getTemperatureMinC();
        Double maximum = snapshot.getTemperatureMaxC();
        String condition;
        if (rainfall == null) {
            condition = "بيانات الطقس غير مكتملة";
        } else if (rainfall >= 1.0) {
            condition = "أمطار متوقعة";
        } else if (maximum != null && maximum >= 38.0) {
            condition = "حرارة مرتفعة";
        } else if (minimum != null && minimum <= 5.0) {
            condition = "احتمال برودة";
        } else if (minimum != null && maximum != null) {
            condition = "لا توجد أمطار مهمة متوقعة";
        } else {
            condition = "توقعات الطقس متاحة";
        }
        long ageMillis = Math.max(0L,
                System.currentTimeMillis() - snapshot.getRetrievedAtMillis());
        String updated;
        if (ageMillis < 10L * 60L * 1000L) {
            updated = "آخر تحديث: قبل قليل";
        } else if (ageMillis < 60L * 60L * 1000L) {
            updated = "آخر تحديث: منذ أقل من ساعة";
        } else if (ageMillis < 24L * 60L * 60L * 1000L) {
            updated = "آخر تحديث: منذ عدة ساعات";
        } else if (ageMillis < 48L * 60L * 60L * 1000L) {
            updated = "آخر تحديث: أمس — البيانات قديمة";
        } else {
            updated = "آخر تحديث: منذ عدة أيام — البيانات قديمة";
        }
        return condition + "\n" + updated + "\nالمصدر: Open-Meteo • CC BY 4.0.";
    }

    private String resolveCropNameArabic(String cropCode) {
        try {
            CropReferenceCatalog catalog = CropReferenceCatalogLoader.load(
                    getAssets(), "crop_reference_catalog.json"
            );
            CropReferenceCatalog.CropReferenceRecord crop =
                    catalog.findCrop(cropCode);
            if (crop != null && crop.getNameArabic() != null
                    && !crop.getNameArabic().trim().isEmpty()) {
                return crop.getNameArabic();
            }
        } catch (java.io.IOException | RuntimeException ignored) {
            // Keep the registered crop code as a safe fallback if reference
            // metadata cannot be loaded; weather retrieval remains available.
        }
        return cropCode;
    }

    static String withOpenMeteoAttribution(String narrative) {
        if (narrative == null || narrative.trim().isEmpty()) {
            throw new IllegalArgumentException("Weather narrative is required.");
        }
        return narrative
                + "\n\nمصدر بيانات الطقس: Open-Meteo (https://open-meteo.com/) "
                + "— ترخيص البيانات: CC BY 4.0 "
                + "(https://creativecommons.org/licenses/by/4.0/). "
                + "تم تنسيق القيم وعرضها في ملخص زراعي؛ وهي تقديرات نموذجية "
                + "وليست قياسات ميدانية.";
    }

    private void checkRootPulseApi() {
        if (apiStatus == null) {
            return;
        }
        String baseUrl = BuildConfig.ROOTPULSE_API_BASE_URL.trim();
        if (baseUrl.isEmpty()) {
            apiStatus.setText(
                    "خادم RootPulse: لم يضبط عنوان HTTPS. خدمة الخادم لم يثبت نشرها بعد."
            );
            return;
        }

        apiStatus.setText("خادم RootPulse: جارٍ فحص /healthz...");
        networkExecutor.execute(() -> {
            String message;
            try {
                RootPulseApiClient.HealthStatus health =
                        new RootPulseApiClient(baseUrl).fetchHealth();
                message = "خادم RootPulse متصل. المصادقة الخادمية: "
                        + (health.isAuthenticationConfigured()
                        ? "مهيأة" : "غير مهيأة")
                        + ". المطر الفعال: غير محسوب.";
            } catch (Exception exception) {
                message = "تعذر تأكيد اتصال خادم RootPulse: "
                        + safeMessage(exception);
            }

            final String finalMessage = message;
            mainHandler.post(() -> {
                if (!isFinishing() && !isDestroyed() && apiStatus != null) {
                    apiStatus.setText(finalMessage);
                }
            });
        });
    }

    private String safeMessage(Exception exception) {
        String message = exception.getMessage();
        return message == null || message.trim().isEmpty()
                ? exception.getClass().getSimpleName()
                : message;
    }

    private String format(Double value) {
        return value == null ? "غير متاح"
                : String.format(Locale.ROOT, "%.1f", value);
    }

    private String format(double value) {
        return String.format(Locale.ROOT, "%.1f", value);
    }

    private LinearLayout card() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        layout.setPadding(dp(16), dp(16), dp(16), dp(16));
        layout.setBackgroundColor(COLOR_CARD);

        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        params.bottomMargin = dp(12);
        layout.setLayoutParams(params);
        return layout;
    }

    private TextView text(String value, int sizeSp, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(sizeSp);
        view.setTextColor(color);
        view.setGravity(Gravity.RIGHT);
        view.setTextDirection(View.TEXT_DIRECTION_RTL);
        view.setTypeface(Typeface.DEFAULT, bold ? Typeface.BOLD : Typeface.NORMAL);
        view.setLineSpacing(dp(3), 1.0f);
        return view;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private static final class FarmCardData {
        final FarmProfile farm;
        final int recentOperationCount;
        final FarmWeatherSnapshotStore.Snapshot weather;
        final CropPhenologyReferenceResolver.Result phenology;
        final String cropName;

        FarmCardData(
                FarmProfile farm,
                int recentOperationCount,
                FarmWeatherSnapshotStore.Snapshot weather,
                CropPhenologyReferenceResolver.Result phenology,
                String cropName
        ) {
            this.farm = farm;
            this.recentOperationCount = recentOperationCount;
            this.weather = weather;
            this.phenology = phenology;
            this.cropName = cropName;
        }
    }
}
