package com.rootpulse.intelligence;

import android.app.Activity;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import com.rootpulse.intelligence.data.reference.AgriculturalCalendarCatalog;
import com.rootpulse.intelligence.data.reference.AgriculturalCalendarCatalogLoader;

import java.util.ArrayList;
import java.util.Calendar;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;

/** Farmer-facing view of the sourced, historical monthly Hadhramaut calendar. */
public final class AgriculturalCalendarActivity extends Activity {
    public static final String EXTRA_CROP_CODE = "com.rootpulse.intelligence.EXTRA_CALENDAR_CROP";
    private static final String ASSET = "agricultural_calendar_hadhramaut_2018.json";
    private static final String[] MONTHS = {
            "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
            "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"
    };
    private AgriculturalCalendarCatalog catalog;
    private Spinner cropSpinner;
    private Spinner monthSpinner;
    private TextView result;
    private List<AgriculturalCalendarCatalog.CropSeason> crops;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        try {
            catalog = AgriculturalCalendarCatalogLoader.load(getAssets(), ASSET);
        } catch (Exception error) {
            showLoadError();
            return;
        }

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(18), dp(18), dp(18), dp(24));
        page.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);

        TextView title = text("التقويم الزراعي الموسمي", 23, true);
        page.addView(title);
        page.addView(text("مرجع حضرموت والهضبة الشرقية — FAO-FSIS، أغسطس 2018", 14, false));
        page.addView(text("هذا تقويم شهري تاريخي مرجعي، وليس تنبؤاً بموسم السنة الحالية أو وصفة ري.", 14, false));

        page.addView(text("المحصول والعروة", 15, true));
        cropSpinner = new Spinner(this);
        crops = new ArrayList<>(catalog.getCropSeasons().values());
        List<String> cropLabels = new ArrayList<>();
        for (AgriculturalCalendarCatalog.CropSeason crop : crops) {
            cropLabels.add(crop.getNameArabic());
        }
        cropSpinner.setAdapter(new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_dropdown_item, cropLabels));
        page.addView(cropSpinner);

        page.addView(text("الشهر الميلادي", 15, true));
        monthSpinner = new Spinner(this);
        monthSpinner.setAdapter(new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_dropdown_item, MONTHS));
        int currentMonth = Calendar.getInstance(TimeZone.getTimeZone("Asia/Aden")).get(Calendar.MONTH);
        monthSpinner.setSelection(currentMonth);
        page.addView(monthSpinner);

        result = text("", 16, false);
        result.setPadding(0, dp(16), 0, dp(12));
        page.addView(result);

        page.addView(text("كيف تستخدم هذا التقويم؟", 17, true));
        page.addView(text("• استخدم المواعيد كنوافذ مرجعية للمراجعة مع المرشد الزراعي المحلي.\n"
                + "• لا تُحوّل الشهر إلى يوم زراعة أو ري تلقائي. أدخل تاريخ الزراعة الفعلي والصنف ومرحلة النمو.\n"
                + "• قرار الري يحتاج بيانات الطقس وET₀/ETc والتربة وعمق الجذور والري السابق.\n"
                + "• اختلاف الوادي والارتفاع ونظام الري قد يغيّر الموعد الفعلي.", 14, false));
        page.addView(text("المصدر الأساسي: FAO Yemen FSIS Development Programme, Yemen Seasonal Calendar "
                + "(Desert – Dry and Hadramout Eastern Plateau), August 2018; reproduced in "
                + "Acacia Water (2021), Annex 3, pp. 125–126.", 12, false));
        page.addView(text("المراجع المقارنة: FAO Crop Calendar، FAO DIEM Yemen 2023، وFAO GIEWS. "
                + "لا تُدمج اختلافاتها تلقائياً مع تقويم حضرموت.", 12, false));

        ScrollView scroll = new ScrollView(this);
        scroll.addView(page);
        setContentView(scroll);

        String requested = getIntent().getStringExtra(EXTRA_CROP_CODE);
        int cropIndex = findCropIndex(requested);
        if (cropIndex >= 0) cropSpinner.setSelection(cropIndex);
        cropSpinner.setOnItemSelectedListener(new SimpleSelectionListener(this::render));
        monthSpinner.setOnItemSelectedListener(new SimpleSelectionListener(this::render));
        render();
    }

    private int findCropIndex(String requested) {
        if (requested == null) return -1;
        String normalized = requested.trim().toUpperCase(Locale.ROOT);
        if ("DATE_PALM".equals(normalized)) normalized = "PALM";
        if ("MAIZE_GRAIN".equals(normalized)) normalized = "MAIZE_SPRING";
        if ("SORGHUM_GRAIN".equals(normalized)) normalized = "SORGHUM_SPRING";
        if ("ALFALFA_HAY_AVERAGE".equals(normalized)) normalized = "ALFALFA_SPRING";
        if ("ONION_DRY".equals(normalized)) normalized = "ONION_SPRING";
        if ("WHEAT_SPRING".equals(normalized)) normalized = "WHEAT";
        if ("SESAME".equals(normalized)) normalized = "SESAME_SPRING";
        for (int i = 0; i < crops.size(); i++) {
            String code = crops.get(i).getCode();
            if (code.equals(normalized) || code.startsWith(normalized + "_")) return i;
        }
        return -1;
    }

    private void render() {
        if (result == null || cropSpinner == null || monthSpinner == null
                || cropSpinner.getSelectedItemPosition() < 0) return;
        AgriculturalCalendarCatalog.CropSeason crop =
                crops.get(cropSpinner.getSelectedItemPosition());
        int month = monthSpinner.getSelectedItemPosition() + 1;
        List<String> activities = crop.getActivitiesForMonth(month);
        StringBuilder message = new StringBuilder();
        message.append(crop.getNameArabic()).append(" — ").append(MONTHS[month - 1]).append("\n\n");
        if (activities.isEmpty()) {
            message.append("لا يسجل المرجع نشاطاً محدداً لهذا المحصول في هذا الشهر.");
        } else {
            message.append("الأنشطة المذكورة في المرجع:\n");
            for (String activity : activities) {
                message.append("• ").append(activityArabic(activity)).append("\n");
            }
        }
        message.append("\nهذه نافذة شهرية تاريخية. تحقق من حالة الحقل والموسم الفعلي قبل التنفيذ.");
        result.setText(message.toString());
    }

    private String activityArabic(String code) {
        switch (code) {
            case "LAND_PREPARATION": return "تهيئة الأرض";
            case "PLANTING": return "الزراعة";
            case "AGRONOMIC_OPERATION": return "عمليات الخدمة الزراعية";
            case "FERTILIZER_APPLICATION": return "إضافة السماد (كما ورد في المصدر؛ لا يحدد هذا العرض جرعة)";
            case "HARVEST": return "الحصاد";
            default: return code;
        }
    }

    private void showLoadError() {
        TextView error = text("تعذر تحميل ملف التقويم الزراعي المحلي. تحقق من سلامة ملفات التطبيق.", 16, false);
        setContentView(error);
    }

    private TextView text(String value, int size, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(0xFF263238);
        if (bold) view.setTypeface(null, android.graphics.Typeface.BOLD);
        view.setPadding(0, dp(7), 0, dp(7));
        view.setGravity(Gravity.START);
        return view;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private interface RenderCallback { void run(); }

    private static final class SimpleSelectionListener
            implements android.widget.AdapterView.OnItemSelectedListener {
        private final RenderCallback callback;
        SimpleSelectionListener(RenderCallback callback) { this.callback = callback; }
        @Override public void onItemSelected(android.widget.AdapterView<?> parent,
                View view, int position, long id) { callback.run(); }
        @Override public void onNothingSelected(android.widget.AdapterView<?> parent) { }
    }
}
