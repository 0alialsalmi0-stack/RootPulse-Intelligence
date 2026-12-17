package com.rootpulse.intelligence;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalogLoader;
import com.rootpulse.intelligence.data.reference.HadramoutReferenceDataRepository;
import com.rootpulse.intelligence.models.FarmProfile;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Farm profile creation form.
 *
 * Crop selection comes from the bundled, reference-only crop catalog.
 * Optional scientific parameters remain unknown until the user supplies them.
 */
public final class FarmFormActivity extends Activity {

    private static final int COLOR_PRIMARY = Color.rgb(32, 91, 66);
    private static final int COLOR_TEXT = Color.rgb(35, 45, 39);
    private static final int COLOR_MUTED = Color.rgb(102, 113, 106);
    private static final int COLOR_ERROR = Color.rgb(170, 35, 35);

    private EditText nameField;
    private EditText areaField;
    private Spinner cropSelector;
    private final List<String> cropCodes = new ArrayList<>();
    private String cropCatalogLoadError = "";
    private EditText cultivarField;
    private EditText plantingDateField;
    private EditText latitudeField;
    private EditText longitudeField;
    private EditText soilTypeField;
    private EditText fieldCapacityField;
    private EditText wiltingPointField;
    private EditText soilParameterSourceField;
    private EditText irrigationMethodField;
    private EditText flowRateField;
    private EditText efficiencyField;
    private TextView errorText;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService databaseExecutor = Executors.newSingleThreadExecutor();
    private volatile boolean activityDestroyed;
    private boolean saving;
    private Button saveButton;
    private FarmRepository repository;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        repository = new FarmRepository(this);
        setContentView(createForm());
    }

    @Override
    protected void onDestroy() {
        activityDestroyed = true;
        try {
            databaseExecutor.execute(() -> {
                if (repository != null) {
                    repository.close();
                    repository = null;
                }
            });
        } catch (java.util.concurrent.RejectedExecutionException ignored) {
            // Previously accepted database work has already been drained.
        }
        databaseExecutor.shutdown();
        super.onDestroy();
    }

    private View createForm() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(Color.rgb(246, 248, 245));

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        page.setPadding(dp(20), dp(24), dp(20), dp(30));
        scroll.addView(page);

        TextView title = text("إضافة مزرعة", 26, COLOR_TEXT, true);
        page.addView(title);
        TextView intro = text(
                "أدخل المعلومات المتاحة فقط. يمكنك ترك خصائص التربة والتدفق فارغة حتى تتوفر قياسات موثوقة.",
                14, COLOR_MUTED, false);
        intro.setPadding(0, dp(8), 0, dp(18));
        page.addView(intro);

        nameField = addField(page, "اسم المزرعة *", "مثال: مزرعة الوادي", InputType.TYPE_CLASS_TEXT);
        areaField = addField(page, "المساحة (هكتار) *", "مثال: 1.5", decimalInput());
        addCropSelector(page);
        cultivarField = addField(page, "الصنف الزراعي (اختياري)", "اسم الصنف إن كان معروفاً", InputType.TYPE_CLASS_TEXT);
        plantingDateField = addField(page, "تاريخ الزراعة (اختياري)", "YYYY-MM-DD", InputType.TYPE_CLASS_TEXT);
        plantingDateField.setTextDirection(View.TEXT_DIRECTION_LTR);

        addSection(page, "الموقع الجغرافي (اختياري)");
        latitudeField = addField(page, "خط العرض Latitude", "مثال: 15.3694", decimalInput());
        longitudeField = addField(page, "خط الطول Longitude", "مثال: 49.1659", decimalInput());

        addSection(page, "خصائص التربة (اختياري)");
        soilTypeField = addField(page, "نوع التربة", "مثال: Sandy loam", InputType.TYPE_CLASS_TEXT);
        fieldCapacityField = addField(page, "السعة الحقلية FC (m³/m³)", "قيمة تحليل أو قياس موثوق", decimalInput());
        wiltingPointField = addField(page, "نقطة الذبول WP (m³/m³)", "قيمة تحليل أو قياس موثوق", decimalInput());
        soilParameterSourceField = addField(
                page,
                "مصدر قيم FC وWP",
                "مثال: رقم تقرير المختبر أو وصف القياس",
                InputType.TYPE_CLASS_TEXT
        );
        soilParameterSourceField.setTextDirection(View.TEXT_DIRECTION_LTR);

        addSection(page, "نظام الري (اختياري)");
        irrigationMethodField = addField(page, "طريقة الري", "تنقيط، غمر، رش...", InputType.TYPE_CLASS_TEXT);
        flowRateField = addField(page, "معدل التدفق الكلي (م³/ساعة)", "لا تدخل قيمة تقديرية", decimalInput());
        efficiencyField = addField(page, "كفاءة التطبيق (%)", "مثال: 80", decimalInput());

        errorText = text("", 13, COLOR_ERROR, false);
        errorText.setPadding(0, dp(12), 0, dp(8));
        page.addView(errorText);

        saveButton = new Button(this);
        saveButton.setText("حفظ المزرعة على الهاتف");
        saveButton.setTextColor(Color.WHITE);
        saveButton.setBackgroundTintList(
                android.content.res.ColorStateList.valueOf(COLOR_PRIMARY)
        );
        saveButton.setEnabled(cropCodes.size() > 1);
        saveButton.setOnClickListener(v -> saveFarm());
        page.addView(saveButton);

        Button cancel = new Button(this);
        cancel.setText("إلغاء");
        cancel.setOnClickListener(v -> finish());
        page.addView(cancel);

        return scroll;
    }

    private void addCropSelector(LinearLayout parent) {
        TextView label = text(
                "المحصول من الكتالوج المرجعي *",
                14,
                COLOR_TEXT,
                true
        );
        label.setPadding(0, dp(10), 0, dp(5));
        parent.addView(label);

        cropSelector = new Spinner(this);
        cropSelector.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);

        List<String> labels = new ArrayList<>();
        labels.add("اختر المحصول");
        cropCodes.clear();
        cropCodes.add("");

        try {
            CropReferenceCatalog catalog = CropReferenceCatalogLoader.load(
                    getAssets(),
                    HadramoutReferenceDataRepository.CROP_ASSET
            );

            List<CropReferenceCatalog.CropReferenceRecord> crops =
                    new ArrayList<>(catalog.getCrops().values());

            java.util.Collections.sort(
                    crops,
                    new java.util.Comparator<CropReferenceCatalog.CropReferenceRecord>() {
                        @Override
                        public int compare(
                                CropReferenceCatalog.CropReferenceRecord first,
                                CropReferenceCatalog.CropReferenceRecord second
                        ) {
                            String firstName = first.getNameArabic();
                            String secondName = second.getNameArabic();

                            if (firstName == null) {
                                return secondName == null ? 0 : 1;
                            }
                            if (secondName == null) {
                                return -1;
                            }
                            return firstName.compareToIgnoreCase(secondName);
                        }
                    }
            );

            for (CropReferenceCatalog.CropReferenceRecord crop : crops) {
                labels.add(crop.getNameArabic() + " — " + crop.getNameEnglish());
                cropCodes.add(crop.getCode());
            }

            if (crops.isEmpty()) {
                cropCatalogLoadError = "كتالوج المحاصيل لا يحتوي على محاصيل.";
            }
        } catch (Exception exception) {
            cropCodes.clear();
            cropCodes.add("");
            cropCatalogLoadError = "تعذر تحميل كتالوج المحاصيل المحلي.";
        }

        ArrayAdapter<String> adapter = new ArrayAdapter<>(
                this,
                android.R.layout.simple_spinner_item,
                labels
        );
        adapter.setDropDownViewResource(
                android.R.layout.simple_spinner_dropdown_item
        );
        cropSelector.setAdapter(adapter);
        cropSelector.setEnabled(cropCodes.size() > 1);
        parent.addView(cropSelector);

        if (!cropCatalogLoadError.isEmpty()) {
            TextView warning = text(
                    cropCatalogLoadError + " لا يمكن حفظ مزرعة دون اختيار محصول صالح من الكتالوج.",
                    12,
                    COLOR_ERROR,
                    false
            );
            warning.setPadding(0, dp(5), 0, 0);
            parent.addView(warning);
        } else {
            TextView note = text(
                    "الأسماء والقيم هنا مراجع علمية أولية وليست معايرة محلية لحقل المزارع.",
                    12,
                    COLOR_MUTED,
                    false
            );
            note.setPadding(0, dp(5), 0, 0);
            parent.addView(note);
        }
    }

    private void saveFarm() {
        if (saving || activityDestroyed) return;
        try {
            String name = requiredText(nameField, "اسم المزرعة");
            String cropCode = selectedCropCode();
            double area = requiredNumber(areaField, "المساحة");

            Double latitude = optionalNumber(latitudeField, "خط العرض");
            Double longitude = optionalNumber(longitudeField, "خط الطول");
            if ((latitude == null) != (longitude == null)) {
                throw new IllegalArgumentException(
                        "أدخل خط العرض وخط الطول معاً، أو اتركهما فارغين."
                );
            }

            Double fieldCapacity = optionalNumber(fieldCapacityField, "FC");
            Double wiltingPoint = optionalNumber(wiltingPointField, "WP");
            if ((fieldCapacity == null) != (wiltingPoint == null)) {
                throw new IllegalArgumentException(
                        "أدخل FC وWP معاً، أو اتركهما فارغين."
                );
            }

            Double flowRate = optionalNumber(flowRateField, "معدل التدفق");
            Double efficiencyPercent = optionalNumber(efficiencyField, "كفاءة التطبيق");
            Double efficiency = efficiencyPercent == null
                    ? null
                    : efficiencyPercent / 100.0;

            String locationSource = latitude == null
                    ? FarmProfile.LOCATION_UNKNOWN
                    : FarmProfile.LOCATION_MANUAL;

            FarmProfile farm = FarmProfile.create(
                    name,
                    latitude,
                    longitude,
                    area,
                    cropCode,
                    value(cultivarField),
                    normalizeDigits(value(plantingDateField)),
                    value(soilTypeField),
                    fieldCapacity,
                    wiltingPoint,
                    value(soilParameterSourceField),
                    value(irrigationMethodField),
                    flowRate,
                    efficiency,
                    locationSource
            );

            final FarmProfile farmToSave = farm;
            saving = true;
            saveButton.setEnabled(false);
            saveButton.setText("جارٍ الحفظ...");
            errorText.setText("جارٍ حفظ بيانات المزرعة محلياً...");
            databaseExecutor.execute(() -> {
                try {
                    repository.insert(farmToSave);
                    mainHandler.post(() -> {
                        if (activityDestroyed || isFinishing() || isDestroyed()) return;
                        Toast.makeText(this, "تم حفظ بيانات المزرعة محلياً",
                                Toast.LENGTH_SHORT).show();
                        setResult(RESULT_OK);
                        finish();
                    });
                } catch (Exception exception) {
                    mainHandler.post(() -> {
                        if (activityDestroyed || isFinishing() || isDestroyed()) return;
                        saving = false;
                        saveButton.setEnabled(true);
                        saveButton.setText("حفظ المزرعة على الهاتف");
                        errorText.setText(
                                "تعذر حفظ المزرعة. تحقق من البيانات وحاول مجدداً.");
                    });
                }
            });

        } catch (IllegalArgumentException ex) {
            errorText.setText(ex.getMessage());
        } catch (Exception ex) {
            saving = false;
            if (saveButton != null) {
                saveButton.setEnabled(true);
                saveButton.setText("حفظ المزرعة على الهاتف");
            }
            errorText.setText("تعذر حفظ المزرعة. تحقق من البيانات وحاول مجدداً.");
        }
    }

    private String selectedCropCode() {
        if (cropSelector == null || cropCodes.size() <= 1) {
            throw new IllegalArgumentException(
                    cropCatalogLoadError.isEmpty()
                            ? "لا توجد محاصيل متاحة في الكتالوج المحلي."
                            : cropCatalogLoadError
            );
        }

        int position = cropSelector.getSelectedItemPosition();
        if (position <= 0 || position >= cropCodes.size()) {
            throw new IllegalArgumentException("اختر المحصول من القائمة.");
        }

        return cropCodes.get(position);
    }

    private EditText addField(
            LinearLayout parent,
            String label,
            String hint,
            int inputType
    ) {
        TextView labelView = text(label, 14, COLOR_TEXT, true);
        labelView.setPadding(0, dp(10), 0, dp(5));
        parent.addView(labelView);

        EditText field = new EditText(this);
        field.setSingleLine(true);
        field.setTextSize(15);
        field.setHint(hint);
        field.setInputType(inputType);
        field.setTextDirection(
                inputType == InputType.TYPE_CLASS_TEXT
                        ? View.TEXT_DIRECTION_RTL
                        : View.TEXT_DIRECTION_LTR
        );
        field.setPadding(dp(12), dp(10), dp(12), dp(10));
        parent.addView(field);
        return field;
    }

    private void addSection(LinearLayout parent, String label) {
        TextView section = text(label, 18, COLOR_PRIMARY, true);
        section.setPadding(0, dp(22), 0, dp(4));
        parent.addView(section);
    }

    private String requiredText(EditText field, String label) {
        String value = value(field);
        if (value.isEmpty()) {
            throw new IllegalArgumentException(label + " مطلوب.");
        }
        return value;
    }

    private double requiredNumber(EditText field, String label) {
        Double value = optionalNumber(field, label);
        if (value == null) {
            throw new IllegalArgumentException(label + " مطلوب.");
        }
        return value;
    }

    private Double optionalNumber(EditText field, String label) {
        String value = normalizeDigits(value(field));
        if (value.isEmpty()) {
            return null;
        }
        try {
            return Double.parseDouble(value);
        } catch (NumberFormatException ex) {
            throw new IllegalArgumentException(
                    "قيمة " + label + " غير رقمية."
            );
        }
    }

    private String value(EditText field) {
        return field == null || field.getText() == null
                ? ""
                : field.getText().toString().trim();
    }

    private String normalizeDigits(String value) {
        StringBuilder result = new StringBuilder();
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c >= '\u0660' && c <= '\u0669') {
                result.append((char) ('0' + (c - '\u0660')));
            } else if (c >= '\u06F0' && c <= '\u06F9') {
                result.append((char) ('0' + (c - '\u06F0')));
            } else if (c == '\u066B' || c == ',') {
                result.append('.');
            } else if (!Character.isWhitespace(c)) {
                result.append(c);
            }
        }
        return result.toString();
    }

    private int decimalInput() {
        return InputType.TYPE_CLASS_NUMBER
                | InputType.TYPE_NUMBER_FLAG_DECIMAL
                | InputType.TYPE_NUMBER_FLAG_SIGNED;
    }

    private TextView text(String value, int sizeSp, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(sizeSp);
        view.setTextColor(color);
        view.setTextDirection(View.TEXT_DIRECTION_RTL);
        view.setTypeface(android.graphics.Typeface.DEFAULT,
                bold ? android.graphics.Typeface.BOLD : android.graphics.Typeface.NORMAL);
        return view;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
