package com.rootpulse.intelligence;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.models.FarmProfile;

import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Arabic-first RootPulse home screen with local farm list.
 *
 * Database reads are deliberately kept off the main thread. The UI is rendered
 * immediately and refreshed asynchronously so first-run SQLite creation or a
 * large local farm list cannot block Activity startup.
 */
public final class MainActivity extends Activity {

    private static final int COLOR_BACKGROUND = Color.rgb(246, 248, 245);
    private static final int COLOR_PRIMARY = Color.rgb(32, 91, 66);
    private static final int COLOR_TEXT = Color.rgb(35, 45, 39);
    private static final int COLOR_MUTED = Color.rgb(102, 113, 106);
    private static final int COLOR_CARD = Color.WHITE;

    private final ExecutorService databaseExecutor =
            Executors.newSingleThreadExecutor();

    private FarmRepository farmRepository;
    private LinearLayout farmListContainer;
    private TextView emptyState;
    private boolean activityDestroyed;
    private int refreshGeneration;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(COLOR_PRIMARY);
        getWindow().setNavigationBarColor(Color.rgb(22, 64, 47));
        setContentView(createContentView());
        farmRepository = new FarmRepository(getApplicationContext());
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshFarmList();
    }

    @Override
    protected void onDestroy() {
        activityDestroyed = true;
        refreshGeneration++;

        FarmRepository repositoryToClose = farmRepository;
        farmRepository = null;

        if (repositoryToClose != null) {
            databaseExecutor.execute(repositoryToClose::close);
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

        LinearLayout statusCard = card();
        statusCard.addView(text("حالة النظام", 14, COLOR_MUTED, true));
        TextView status = text("نسخة تطوير — إدارة المزارع تعمل دون اتصال", 16, COLOR_PRIMARY, true);
        status.setPadding(0, dp(8), 0, dp(4));
        statusCard.addView(status);
        statusCard.addView(text(
                "يمكنك حفظ بيانات المزرعة محلياً. لم يتم تفعيل توصيات الري التشغيلية بعد.",
                13, COLOR_TEXT, false));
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
                "جارٍ تحميل بيانات المزارع...",
                14, COLOR_MUTED, false);
        emptyState.setPadding(0, dp(18), 0, dp(8));
        page.addView(emptyState);

        farmListContainer = new LinearLayout(this);
        farmListContainer.setOrientation(LinearLayout.VERTICAL);
        farmListContainer.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        farmListContainer.setPadding(0, dp(10), 0, 0);
        page.addView(farmListContainer);

        TextView note = text(
                "البيانات الاختيارية التي لم تدخلها ستبقى غير معروفة؛ لا يستبدل التطبيق القيم المفقودة بتخمينات.",
                12, COLOR_MUTED, false);
        note.setPadding(dp(4), dp(22), dp(4), 0);
        page.addView(note);

        TextView footer = text("الإصدار 0.2.0 • قيد التطوير", 12, COLOR_MUTED, false);
        footer.setGravity(Gravity.CENTER);
        footer.setPadding(0, dp(24), 0, 0);
        page.addView(footer);

        return scrollView;
    }

    private void refreshFarmList() {
        final FarmRepository repository = farmRepository;
        if (repository == null || farmListContainer == null || activityDestroyed) {
            return;
        }

        final int requestId = ++refreshGeneration;
        emptyState.setText("جارٍ تحميل بيانات المزارع...");
        emptyState.setVisibility(View.VISIBLE);

        databaseExecutor.execute(() -> {
            List<FarmProfile> farms = null;
            RuntimeException failure = null;

            try {
                farms = repository.getAll();
            } catch (RuntimeException exception) {
                failure = exception;
            }

            final List<FarmProfile> loadedFarms = farms;
            final RuntimeException loadFailure = failure;

            runOnUiThread(() -> {
                if (activityDestroyed || requestId != refreshGeneration
                        || farmListContainer == null || emptyState == null) {
                    return;
                }

                farmListContainer.removeAllViews();

                if (loadFailure != null || loadedFarms == null) {
                    emptyState.setText(
                            "تعذر تحميل بيانات المزارع محلياً. أعد فتح التطبيق، "
                                    + "وإذا استمرت المشكلة افحص سجل قاعدة البيانات."
                    );
                    emptyState.setVisibility(View.VISIBLE);
                    return;
                }

                emptyState.setVisibility(
                        loadedFarms.isEmpty() ? View.VISIBLE : View.GONE
                );
                if (loadedFarms.isEmpty()) {
                    emptyState.setText(
                            "لا توجد مزارع محفوظة حتى الآن. أضف مزرعتك الأولى للبدء."
                    );
                }

                for (FarmProfile farm : loadedFarms) {
                    farmListContainer.addView(createFarmCard(farm));
                }
            });
        });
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
        return layout;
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
