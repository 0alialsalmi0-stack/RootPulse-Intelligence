package com.rootpulse.intelligence;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalogLoader;
import com.rootpulse.intelligence.data.remote.OpenMeteoForecastClient;
import com.rootpulse.intelligence.data.remote.RootPulseApiClient;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.science.OpenMeteoEt0Adapter;
import com.rootpulse.intelligence.science.FarmWeatherNarrative;
import com.rootpulse.intelligence.science.FarmDataReadiness;

import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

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
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    private FarmRepository farmRepository;
    private LinearLayout farmListContainer;
    private TextView emptyState;
    private TextView apiStatus;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(COLOR_PRIMARY);
        getWindow().setNavigationBarColor(Color.rgb(22, 64, 47));
        setContentView(createContentView());
        farmRepository = new FarmRepository(this);
        if (!BuildConfig.ROOTPULSE_API_BASE_URL.trim().isEmpty()) {
            checkRootPulseApi();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshFarmList();
    }

    @Override
    protected void onDestroy() {
        networkExecutor.shutdownNow();
        if (farmRepository != null) {
            farmRepository.close();
            farmRepository = null;
        }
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

        LinearLayout statusCard = card();
        statusCard.addView(text("حالة النظام", 14, COLOR_MUTED, true));
        TextView status = text(
                "إدارة المزارع محلية وتعمل دون اتصال",
                16, COLOR_PRIMARY, true);
        status.setPadding(0, dp(8), 0, dp(4));
        statusCard.addView(status);
        statusCard.addView(text(
                "بيانات الطقس المعروضة توقعات تقديرية. لا تصدر هذه الشاشة توصية ري تشغيلية.",
                13, COLOR_TEXT, false));
        apiStatus = text(
                BuildConfig.ROOTPULSE_API_BASE_URL.trim().isEmpty()
                        ? "خادم RootPulse: لم يضبط عنوان الخدمة بعد."
                        : "خادم RootPulse: جارٍ فحص الاتصال...",
                13, COLOR_MUTED, false);
        apiStatus.setPadding(0, dp(10), 0, dp(4));
        statusCard.addView(apiStatus);

        Button checkApi = new Button(this);
        checkApi.setText("فحص اتصال خادم RootPulse");
        checkApi.setOnClickListener(v -> checkRootPulseApi());
        statusCard.addView(checkApi);
        page.addView(statusCard);

        TextView farmsTitle = text("مزارعي", 21, COLOR_TEXT, true);
        farmsTitle.setPadding(0, dp(24), 0, dp(10));
        page.addView(farmsTitle);

        Button addFarm = new Button(this);
        addFarm.setText("إضافة مزرعة جديدة");
        addFarm.setTextSize(15);
        addFarm.setTextColor(Color.WHITE);
        addFarm.setBackgroundTintList(
                android.content.res.ColorStateList.valueOf(COLOR_PRIMARY)
        );
        addFarm.setOnClickListener(v ->
                startActivity(new Intent(this, FarmFormActivity.class))
        );
        page.addView(addFarm);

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

    private void refreshFarmList() {
        if (farmRepository == null || farmListContainer == null) {
            return;
        }
        farmListContainer.removeAllViews();
        List<FarmProfile> farms = farmRepository.getAll();
        emptyState.setVisibility(farms.isEmpty() ? View.VISIBLE : View.GONE);
        for (FarmProfile farm : farms) {
            farmListContainer.addView(createFarmCard(farm));
        }
    }

    private View createFarmCard(FarmProfile farm) {
        LinearLayout layout = card();
        layout.addView(text(farm.getName(), 18, COLOR_PRIMARY, true));

        TextView crop = text(
                "المحصول: " + farm.getCropCode()
                        + (farm.getCultivar().isEmpty() ? "" : " — " + farm.getCultivar()),
                14, COLOR_TEXT, false);
        crop.setPadding(0, dp(7), 0, 0);
        layout.addView(crop);

        layout.addView(text(
                "المساحة: " + farm.getAreaHectares() + " هكتار",
                14, COLOR_TEXT, false));

        String location = farm.getLatitude() == null
                ? "الموقع: غير محدد"
                : "الموقع: " + farm.getLatitude() + ", " + farm.getLongitude();
        layout.addView(text(location, 13, COLOR_MUTED, false));

        if (farm.getFieldCapacity() != null) {
            layout.addView(text(
                    "FC: " + farm.getFieldCapacity()
                            + " • WP: " + farm.getWiltingPoint()
                            + " • الجودة: " + farm.getSoilParameterQuality(),
                    13, COLOR_MUTED, false));
            layout.addView(text(
                    "المصدر: " + farm.getSoilParameterSource(),
                    12, COLOR_MUTED, false));
        } else {
            layout.addView(text(
                    "خصائص الاحتفاظ بالماء في التربة: غير مدخلة",
                    13, COLOR_MUTED, false));
        }

        if (farm.getFlowRateM3PerHour() != null) {
            layout.addView(text(
                    "التدفق: " + farm.getFlowRateM3PerHour() + " م³/ساعة",
                    13, COLOR_MUTED, false));
        }

        layout.addView(text(
                FarmDataReadiness.build(farm),
                13, COLOR_MUTED, false));

        TextView weatherResult = text(
                farm.getLatitude() == null
                        ? "أدخل إحداثيات المزرعة لجلب الطقس."
                        : "لم يتم جلب بيانات الطقس بعد.",
                13, COLOR_TEXT, false);
        weatherResult.setPadding(0, dp(10), 0, dp(4));
        layout.addView(weatherResult);

        Button weatherButton = new Button(this);
        weatherButton.setText("جلب توقعات الطقس لهذه المزرعة");
        weatherButton.setEnabled(farm.getLatitude() != null
                && farm.getLongitude() != null);
        weatherButton.setOnClickListener(v ->
                loadFarmWeather(farm, weatherResult, weatherButton));
        layout.addView(weatherButton);

        return layout;
    }

    private void loadFarmWeather(
            FarmProfile farm,
            TextView resultView,
            Button button
    ) {
        if (farm.getLatitude() == null || farm.getLongitude() == null) {
            resultView.setText("لا يمكن جلب الطقس دون إحداثيات معروفة.");
            return;
        }

        button.setEnabled(false);
        resultView.setText("جارٍ الاتصال بمصدر الطقس Open-Meteo...");
        networkExecutor.execute(() -> {
            String result;
            try {
                OpenMeteoForecastClient client =
                        new OpenMeteoForecastClient();
                OpenMeteoForecastClient.ForecastResponse response =
                        client.fetchForecast(
                                farm.getLatitude(),
                                farm.getLongitude()
                        );

                TimeZone farmTimeZone =
                        TimeZone.getTimeZone(response.getTimezone());
                Calendar calendar = Calendar.getInstance(farmTimeZone);
                SimpleDateFormat dateFormat =
                        new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
                dateFormat.setTimeZone(farmTimeZone);
                String targetDate = dateFormat.format(calendar.getTime());

                OpenMeteoEt0Adapter.DailyWeatherEvidence evidence =
                        OpenMeteoEt0Adapter.select(
                                response, targetDate, System.currentTimeMillis());

                OpenMeteoForecastClient.DailyForecast daily = null;
                for (OpenMeteoForecastClient.DailyForecast record
                        : response.getDailyForecasts()) {
                    if (targetDate.equals(record.getDate())) {
                        daily = record;
                        break;
                    }
                }

                Double minimumTemperature = daily != null && daily.hasTemperatureRange()
                        ? daily.getTemperatureMinC() : null;
                Double maximumTemperature = daily != null && daily.hasTemperatureRange()
                        ? daily.getTemperatureMaxC() : null;
                String cropNameArabic = resolveCropNameArabic(farm.getCropCode());
                result = FarmWeatherNarrative.build(
                        farm.getCropCode(),
                        cropNameArabic,
                        targetDate,
                        evidence.getEt0MmPerDay(),
                        evidence.getRawPrecipitationMm(),
                        minimumTemperature,
                        maximumTemperature
                );
            } catch (Exception exception) {
                result = "تعذر جلب التوقعات أو التحقق منها: "
                        + safeMessage(exception);
            }

            final String finalResult = result;
            mainHandler.post(() -> {
                if (isFinishing() || isDestroyed()) {
                    return;
                }
                resultView.setText(finalResult);
                button.setEnabled(true);
            });
        });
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
}
