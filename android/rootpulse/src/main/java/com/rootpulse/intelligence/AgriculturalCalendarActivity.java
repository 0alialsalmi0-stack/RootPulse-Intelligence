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

/** Farmer-facing view of sourced, historical monthly Hadhramaut calendars. */
public final class AgriculturalCalendarActivity extends Activity {
    public static final String EXTRA_CROP_CODE = "com.rootpulse.intelligence.EXTRA_CALENDAR_CROP";
    private static final String INLAND_ASSET = "agricultural_calendar_hadhramaut_2018.json";
    private static final String COAST_ASSET = "agricultural_calendar_hadhramaut_coastal_2018.json";
    private static final String[] ZONES = {
            "اختر النطاق الزراعي",
            "وادي حضرموت والهضبة الشرقية / المناطق الداخلية",
            "ساحل بحر العرب وخليج عدن / المناطق الساحلية"
    };
    private static final String[] MONTHS = {
            "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
            "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"
    };

    private AgriculturalCalendarCatalog catalog;
    private Spinner zoneSpinner;
    private Spinner cropSpinner;
    private Spinner monthSpinner;
    private TextView result;
    private List<AgriculturalCalendarCatalog.CropSeason> crops = new ArrayList<>();

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(18), dp(18), dp(18), dp(24));
        page.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);

        page.addView(text("التقويم الزراعي الموسمي", 23, true));
        page.addView(text("تقويمات مرجعية منشورة لبيئات زراعية مختلفة في حضرموت — FAO-FSIS، أغسطس 2018.", 14, false));
        page.addView(text("اختر نطاق مزرعتك أولاً. لا تستخدم تقويم الساحل لمزرعة داخل الوادي أو العكس.", 14, true));

        page.addView(text("النطاق الزراعي", 15, true));
        zoneSpinner = new Spinner(this);
        zoneSpinner.setAdapter(new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_dropdown_item, ZONES));
        page.addView(zoneSpinner);

        page.addView(text("المحصول والعروة", 15, true));
        cropSpinner = new Spinner(this);
        cropSpinner.setEnabled(false);
        cropSpinner.setAdapter(new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_dropdown_item,
                new String[]{"اختر النطاق أولاً"}));
        page.addView(cropSpinner);

        page.addView(text("الشهر الميلادي", 15, true));
        monthSpinner = new Spinner(this);
        monthSpinner.setAdapter(new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_dropdown_item, MONTHS));
        int currentMonth = Calendar.getInstance(
                TimeZone.getTimeZone("Asia/Aden")).get(Calendar.MONTH);
        monthSpinner.setSelection(currentMonth);
        page.addView(monthSpinner);

        result = text("اختر النطاق الزراعي لعرض التقويم المطابق.", 16, false);
        result.setPadding(0, dp(16), 0, dp(12));
        page.addView(result);

        page.addView(text("حدود الاستخدام", 17, true));
        page.addView(text("• المواعيد نوافذ شهرية مرجعية تاريخية وليست تنبؤاً بموسم السنة الحالية.\n"
                + "• لا تُحوّل الشهر إلى يوم زراعة أو ري تلقائي. يلزم تاريخ الزراعة الفعلي والصنف ومرحلة النمو.\n"
                + "• لا يحدد التقويم كمية السماد أو الري. قرار الري يحتاج بيانات الطقس وET₀/ETc والتربة وعمق الجذور والري السابق.\n"
                + "• اختلاف الوادي والارتفاع والملوحة ونظام الري قد يغيّر الموعد الفعلي.", 14, false));
        page.addView(text("المصادر: FAO Yemen FSIS Development Programme (August 2018), Annex 3 "
                + "(Hadhramaut Eastern Plateau / dry interior) and Annex 4 "
                + "(Arabian Sea Coast & Gulf of Aden, including coastal Hadhramaut); "
                + "reproduced in Acacia Water (2021), pp. 125–129.", 12, false));
        page.addView(text("المراجع المقارنة: FAO Crop Calendar، FAO DIEM Yemen 2023، وFAO GIEWS. "
                + "تُعرض كأدلة مقارنة ولا تُدمج آلياً إذا اختلف النطاق الجغرافي أو الموسم.", 12, false));

        ScrollView scroll = new ScrollView(this);
        scroll.addView(page);
        setContentView(scroll);

        zoneSpinner.setOnItemSelectedListener(new SimpleSelectionListener(
                () -> loadSelectedZone()));
        cropSpinner.setOnItemSelectedListener(new SimpleSelectionListener(this::render));
        monthSpinner.setOnItemSelectedListener(new SimpleSelectionListener(this::render));
    }

    private void loadSelectedZone() {
        int selected = zoneSpinner.getSelectedItemPosition();
        if (selected <= 0) {
            catalog = null;
            crops.clear();
            cropSpinner.setEnabled(false);
            cropSpinner.setAdapter(new ArrayAdapter<>(this,
                    android.R.layout.simple_spinner_dropdown_item,
                    new String[]{"اختر النطاق أولاً"}));
            result.setText("اختر النطاق الزراعي لعرض التقويم المطابق.");
            return;
        }
        String asset = selected == 1 ? INLAND_ASSET : COAST_ASSET;
        try {
            catalog = AgriculturalCalendarCatalogLoader.load(getAssets(), asset);
            crops = new ArrayList<>(catalog.getCropSeasons().values());
            List<String> labels = new ArrayList<>();
            labels.add("اختر المحصول والعروة");
            for (AgriculturalCalendarCatalog.CropSeason crop : crops) {
                labels.add(crop.getNameArabic());
            }
            cropSpinner.setAdapter(new ArrayAdapter<>(this,
                    android.R.layout.simple_spinner_dropdown_item, labels));
            cropSpinner.setEnabled(true);
            int cropIndex = findCropIndex(getIntent().getStringExtra(EXTRA_CROP_CODE));
            cropSpinner.setSelection(cropIndex >= 0 ? cropIndex + 1 : 0);
            result.setText("تم تحميل " + catalog.getTitleArabic()
                    + ". اختر المحصول والعروة ثم الشهر.");
        } catch (Exception error) {
            catalog = null;
            crops.clear();
            cropSpinner.setEnabled(false);
            result.setText("تعذر تحميل ملف التقويم المحدد. لا تستخدم تقويماً بديلاً لنطاق مختلف.");
        }
    }

    private int findCropIndex(String requested) {
        if (requested == null) return -1;
        String normalized = requested.trim().toUpperCase(Locale.ROOT);
        if ("DATE_PALM".equals(normalized)) normalized = "PALM";
        if ("MAIZE_GRAIN".equals(normalized)) normalized = "MAIZE";
        if ("SORGHUM_GRAIN".equals(normalized)) normalized = "SORGHUM";
        if ("ALFALFA_HAY_AVERAGE".equals(normalized)) normalized = "ALFALFA";
        if ("ONION_DRY".equals(normalized)) normalized = "ONION";
        if ("WHEAT_SPRING".equals(normalized)) normalized = "WHEAT";
        if ("SESAME".equals(normalized)) normalized = "SESAME";
        for (int i = 0; i < crops.size(); i++) {
            String code = crops.get(i).getCode();
            if (code.equals(normalized) || code.contains(normalized)) return i;
        }
        return -1;
    }

    private void render() {
        if (result == null || catalog == null || cropSpinner == null
                || monthSpinner == null || cropSpinner.getSelectedItemPosition() <= 0) return;
        int cropIndex = cropSpinner.getSelectedItemPosition() - 1;
        if (cropIndex < 0 || cropIndex >= crops.size()) return;
        AgriculturalCalendarCatalog.CropSeason crop = crops.get(cropIndex);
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
        message.append("\nالمصدر: ").append(crop.getSourceId())
                .append("\nهذه نافذة شهرية تاريخية. تحقق من حالة الحقل والموسم الفعلي قبل التنفيذ.");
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
