package com.rootpulse.intelligence;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.ArrayAdapter;
import android.widget.TextView;
import android.widget.Toast;

import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.CropReferenceRecord;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.models.FarmProfile;

/**
 * Farm profile creation form. Optional scientific parameters remain unknown
 * until the user supplies them.
 */
public final class FarmFormActivity extends Activity {

    private static final int COLOR_PRIMARY = Color.rgb(32, 91, 66);
    private static final int COLOR_TEXT = Color.rgb(35, 45, 39);
    private static final int COLOR_MUTED = Color.rgb(102, 113, 106);
    private static final int COLOR_ERROR = Color.rgb(170, 35, 35);

    private EditText nameField;
    private EditText areaField;
    private Spinner cropSpinner;
    private List<CropReferenceRecord> cropOptions;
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

    private FarmRepository repository;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        repository = new FarmRepository(this);
        try {
            setContentView(createForm());
        } catch (RuntimeException ex) {
            Toast.makeText(this,
                    "تعذر تحميل دليل المحاصيل المرجعي. لم يتم حفظ أي بيانات.",
                    Toast.LENGTH_LONG).show();
            finish();
        }
    }

    @Override
    protected void onDestroy() {
        if (repository != null) {
            repository.close();
            repository = null;
        }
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

        Button save = new Button(this);
        save.setText("حفظ المزرعة على الهاتف");
        save.setTextColor(Color.WHITE);
        save.setBackgroundTintList(
                android.content.res.ColorStateList.valueOf(COLOR_PRIMARY)
        );
        save.setOnClickListener(v -> saveFarm());
        page.addView(save);

        Button cancel = new Button(this);
        cancel.setText("إلغاء");
        cancel.setOnClickListener(v -> finish());
        page.addView(cancel);

        return scroll;
    }

    private void addCropSelector(LinearLayout parent) {
        TextView label = text("المحصول *", 14, COLOR_TEXT, true);
        label.setPadding(0, dp(10), 0, dp(5));
        parent.addView(label);

        CropReferenceCatalog catalog;
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(
                        getAssets().open("crop_reference_catalog.json"),
                        StandardCharsets.UTF_8
                )
        )) {
            StringBuilder json = new StringBuilder();
            String line;
            while ((line = reader.readLine()) != null) {
                json.append(line);
            }
            catalog = CropReferenceCatalog.fromJson(json.toString());
        } catch (IOException | IllegalArgumentException ex) {
            throw new IllegalStateException(
                    "Unable to load the bundled crop reference catalog.", ex
            );
        }

        cropOptions = new ArrayList<>(catalog.getCrops().values());
        if (cropOptions.isEmpty()) {
            throw new IllegalStateException("The crop catalog contains no crops.");
        }

        List<String> labels = new ArrayList<>();
        for (CropReferenceRecord crop : cropOptions) {
            labels.add(crop.getNameArabic() + " — " + crop.getNameEnglish()
                    + " (" + crop.getCode() + ")");
        }

        cropSpinner = new Spinner(this);
        ArrayAdapter<String> adapter = new ArrayAdapter<>(
                this,
                android.R.layout.simple_spinner_item,
                labels
        );
        adapter.setDropDownViewResource(
                android.R.layout.simple_spinner_dropdown_item
        );
        cropSpinner.setAdapter(adapter);
        cropSpinner.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        parent.addView(cropSpinner);

        TextView note = text(
                "اختيار المحصول يحدد مرجع المحصول فقط؛ ولا يعني أن معاملاته مكتملة أو معتمدة محليًا.",
                12, COLOR_MUTED, false
        );
        note.setPadding(0, dp(5), 0, 0);
        parent.addView(note);
    }

    private String selectedCropCode() {
        if (cropSpinner == null || cropOptions == null
                || cropSpinner.getSelectedItemPosition() < 0
                || cropSpinner.getSelectedItemPosition() >= cropOptions.size()) {
            throw new IllegalArgumentException("اختر محصولًا من القائمة المرجعية.");
        }
        return cropOptions.get(cropSpinner.getSelectedItemPosition()).getCode();
    }

    private void saveFarm() {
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

            repository.insert(farm);
            Toast.makeText(this, "تم حفظ بيانات المزرعة محلياً", Toast.LENGTH_SHORT).show();
            setResult(RESULT_OK);
            finish();

        } catch (IllegalArgumentException ex) {
            errorText.setText(ex.getMessage());
        } catch (Exception ex) {
            errorText.setText("تعذر حفظ المزرعة. تحقق من البيانات وحاول مجدداً.");
        }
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
