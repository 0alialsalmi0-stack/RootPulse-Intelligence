package com.rootpulse.intelligence;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.local.PlotRepository;
import com.rootpulse.intelligence.models.FarmOperation;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Offline-readable farm and plot operation history. */
public final class FarmHistoryActivity extends Activity {
    public static final String EXTRA_FARM_ID =
            "com.rootpulse.intelligence.EXTRA_HISTORY_FARM_ID";

    private final ExecutorService databaseExecutor =
            Executors.newSingleThreadExecutor();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private volatile boolean destroyed;
    private LinearLayout entries;
    private TextView status;
    private TextView plotDetails;
    private Spinner filter;
    private List<FarmOperation> operations = new ArrayList<>();
    private List<PlotProfile> plots = new ArrayList<>();
    private final Map<String, String> plotNames = new HashMap<>();

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        String farmId = getIntent().getStringExtra(EXTRA_FARM_ID);
        if (farmId == null || farmId.trim().isEmpty()) {
            finish();
            return;
        }
        setContentView(buildLayout());
        loadHistory(farmId.trim());
    }

    private View buildLayout() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(Color.rgb(246, 248, 245));
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(40, 48, 40, 48);
        page.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        scroll.addView(page);

        TextView title = text("سجل المزرعة والقطع", 24, Color.rgb(32, 91, 66), true);
        page.addView(title);
        TextView note = text(
                "السجل محفوظ محليًا ويظل قابلًا للقراءة دون اتصال. تُزامن السجلات إلى خادم RootPulse المستقل عند إعداد حساب التجربة وتوفر الاتصال.",
                13, Color.rgb(102, 113, 106), false);
        note.setPadding(0, 12, 0, 18);
        page.addView(note);

        filter = new Spinner(this);
        page.addView(filter);
        plotDetails = text("اختر قطعة لعرض بياناتها الأساسية.", 13, Color.DKGRAY, false);
        plotDetails.setPadding(0, 12, 0, 12);
        page.addView(plotDetails);
        status = text("جارٍ تحميل السجل المحلي...", 14, Color.DKGRAY, false);
        status.setPadding(0, 16, 0, 12);
        page.addView(status);
        entries = new LinearLayout(this);
        entries.setOrientation(LinearLayout.VERTICAL);
        page.addView(entries);
        return scroll;
    }

    private void loadHistory(String farmId) {
        databaseExecutor.execute(() -> {
            FarmProfile farm = null;
            List<PlotProfile> loadedPlots = new ArrayList<>();
            List<FarmOperation> loadedOperations = new ArrayList<>();
            Exception failure = null;
            try (FarmRepository farms = new FarmRepository(this);
                 PlotRepository plotRepository = new PlotRepository(this)) {
                farm = farms.getById(farmId);
                if (farm == null) throw new IllegalArgumentException("المزرعة غير موجودة.");
                loadedPlots = plotRepository.getByFarmId(farmId);
                loadedOperations = farms.getRecentOperationsForFarm(farmId, 100);
            } catch (Exception exception) {
                failure = exception;
            }
            final FarmProfile resultFarm = farm;
            final List<PlotProfile> resultPlots = loadedPlots;
            final List<FarmOperation> resultOperations = loadedOperations;
            final Exception resultFailure = failure;
            mainHandler.post(() -> {
                if (destroyed || isFinishing() || isDestroyed()) return;
                if (resultFailure != null || resultFarm == null) {
                    status.setText("تعذر تحميل السجل: "
                            + (resultFailure == null ? "المزرعة غير موجودة."
                            : safeMessage(resultFailure)));
                    return;
                }
                setTitle("سجل " + resultFarm.getName());
                plots = resultPlots;
                operations = resultOperations;
                plotNames.clear();
                List<String> labels = new ArrayList<>();
                labels.add("كل سجلات المزرعة والقطع");
                labels.add("سجلات المزرعة العامة فقط");
                for (PlotProfile plot : plots) {
                    plotNames.put(plot.getPlotId(), plot.getName());
                    labels.add(plot.getName());
                }
                ArrayAdapter<String> adapter = new ArrayAdapter<>(
                        this, android.R.layout.simple_spinner_item, labels);
                adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
                filter.setAdapter(adapter);
                filter.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
                    @Override public void onItemSelected(
                            android.widget.AdapterView<?> parent, View view,
                            int position, long id) {
                        renderHistory(position);
                    }
                    @Override public void onNothingSelected(android.widget.AdapterView<?> parent) { }
                });
                renderHistory(filter.getSelectedItemPosition());
                status.setText("المزرعة: " + resultFarm.getName()
                        + " — السجلات الأخيرة المعروضة (حتى 100): " + operations.size());
            });
        });
    }

    private void renderHistory(int selection) {
        if (entries == null) return;
        entries.removeAllViews();
        if (selection >= 2 && selection - 2 < plots.size()) {
            PlotProfile selected = plots.get(selection - 2);
            String cultivar = selected.getCultivar().isEmpty()
                    ? "غير محدد" : selected.getCultivar();
            String planting = selected.getPlantingDateIso().isEmpty()
                    ? "غير مسجل" : selected.getPlantingDateIso();
            String soilQuality = "USER_ENTERED_UNVERIFIED".equals(
                    selected.getSoilParameterQuality())
                    ? "مدخل يدويًا وغير متحقق" : selected.getSoilParameterQuality();
            plotDetails.setText("بيانات القطعة: " + selected.getName()
                    + "\nالمحصول: " + selected.getCropCode()
                    + "\nالصنف: " + cultivar
                    + "\nتاريخ الزراعة: " + planting
                    + (selected.getAreaHectares() == null
                    ? "\nمساحة المزرعة: تُحسب من حدود القطع المحفوظة"
                    : String.format(Locale.ROOT, "\nالمساحة المسجلة: %.3f هكتار", selected.getAreaHectares()))
                    + "\nحالة بيانات التربة: " + soilQuality
                    + "\nالحدود: مضلع GeoJSON محفوظ محليًا");
        } else {
            plotDetails.setText("عرض السجل حسب المزرعة أو القطعة المحددة.");
        }
        int shown = 0;
        for (FarmOperation operation : operations) {
            boolean include;
            if (selection == 0) {
                include = true;
            } else if (selection == 1) {
                include = operation.getPlotId() == null;
            } else {
                String selectedPlotId = plots.get(selection - 2).getPlotId();
                include = selectedPlotId.equals(operation.getPlotId());
            }
            if (!include) continue;
            entries.addView(renderOperation(operation));
            shown++;
        }
        if (shown == 0) {
            entries.addView(text("لا توجد سجلات ضمن هذا الاختيار.", 14,
                    Color.rgb(102, 113, 106), false));
        }
    }

    private View renderOperation(FarmOperation operation) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(24, 20, 24, 20);
        card.setBackgroundColor(Color.WHITE);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                -1, -2);
        params.bottomMargin = 18;
        card.setLayoutParams(params);

        String type;
        switch (operation.getType()) {
            case IRRIGATION: type = "عملية ري"; break;
            case OBSERVED_RAINFALL: type = "مطر مرصود"; break;
            default: type = "ملاحظة حقلية"; break;
        }
        card.addView(text(type, 17, Color.rgb(32, 91, 66), true));
        SimpleDateFormat date = new SimpleDateFormat(
                "yyyy-MM-dd HH:mm", Locale.ROOT);
        card.addView(text(date.format(new Date(operation.getOccurredAtEpochMillis())),
                12, Color.GRAY, false));
        String plot = operation.getPlotId() == null
                ? "المزرعة بالكامل"
                : (plotNames.containsKey(operation.getPlotId())
                ? plotNames.get(operation.getPlotId()) : "قطعة غير معروفة");
        card.addView(text("النطاق: " + plot, 13, Color.DKGRAY, false));
        if (operation.getWaterDepthMm() == null) {
            card.addView(text("الكمية: غير محددة", 13, Color.DKGRAY, false));
        } else {
            String basis = operation.getQuantityBasis() == FarmOperation.QuantityBasis.MEASURED
                    ? "قياس" : "تقدير";
            card.addView(text(String.format(Locale.ROOT,
                    "الكمية: %.2f مم (%s)", operation.getWaterDepthMm(), basis),
                    13, Color.DKGRAY, false));
        }
        if (!operation.getSourceDescription().isEmpty()) {
            card.addView(text("المصدر: " + operation.getSourceDescription(),
                    12, Color.GRAY, false));
        }
        if (!operation.getNotes().isEmpty()) {
            card.addView(text(operation.getNotes(), 14, Color.DKGRAY, false));
        }
        return card;
    }

    private TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setGravity(Gravity.START);
        if (bold) view.setTypeface(null, android.graphics.Typeface.BOLD);
        return view;
    }

    private static String safeMessage(Exception exception) {
        String message = exception.getMessage();
        return message == null || message.trim().isEmpty()
                ? "حدث خطأ غير محدد." : message;
    }

    @Override
    protected void onDestroy() {
        destroyed = true;
        databaseExecutor.shutdownNow();
        super.onDestroy();
    }
}
