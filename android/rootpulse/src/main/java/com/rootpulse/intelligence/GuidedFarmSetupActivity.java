package com.rootpulse.intelligence;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.location.Criteria;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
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
import android.widget.Toast;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalogLoader;
import com.rootpulse.intelligence.data.reference.HadramoutReferenceDataRepository;
import com.rootpulse.intelligence.models.FarmProfile;

import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;

/**
 * Accessible, Arabic-first, three-step farm onboarding.
 *
 * The flow asks only for the minimum information needed to create a farm.
 * Scientific soil and irrigation values are optional and remain unverified.
 * GPS captures one point only; it does not draw or validate plot boundaries.
 */
public final class GuidedFarmSetupActivity extends Activity {

    private static final int COLOR_PRIMARY = Color.rgb(32, 91, 66);
    private static final int COLOR_TEXT = Color.rgb(35, 45, 39);
    private static final int COLOR_MUTED = Color.rgb(102, 113, 106);
    private static final int COLOR_BACKGROUND = Color.rgb(246, 248, 245);
    private static final int COLOR_ERROR = Color.rgb(170, 35, 35);
    private static final int REQUEST_LOCATION = 741;
    public static final String EXTRA_FARM_ID = "com.rootpulse.intelligence.EXTRA_FARM_ID";

    private final List<String> cropCodes = new ArrayList<>();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private FarmRepository repository;
    private FarmProfile editingFarm;
    private TextToSpeech textToSpeech;
    private boolean speechReady;
    private boolean saving;
    private int step = 0;

    private LinearLayout page;
    private LinearLayout[] stepPanels;
    private TextView progress;
    private TextView errorText;
    private Button nextButton;

    private EditText nameField;
    private EditText areaField;
    private EditText latitudeField;
    private EditText longitudeField;
    private Spinner cropSelector;
    private EditText cultivarField;
    private EditText plantingDateField;
    private TextView locationStatus;
    private EditText soilTypeField;
    private EditText fieldCapacityField;
    private EditText wiltingPointField;
    private EditText soilSourceField;
    private EditText irrigationMethodField;
    private EditText flowRateField;
    private EditText efficiencyField;

    private Double latitude;
    private Double longitude;
    private String locationSource = FarmProfile.LOCATION_UNKNOWN;
    private LocationListener pendingLocationListener;
    private Runnable locationTimeout;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        repository = new FarmRepository(this);
        String requestedFarmId = getIntent().getStringExtra(EXTRA_FARM_ID);
        if (requestedFarmId != null && !requestedFarmId.trim().isEmpty()) {
            editingFarm = repository.getById(requestedFarmId.trim());
            if (editingFarm == null) {
                Toast.makeText(this, "المزرعة المطلوبة غير موجودة.", Toast.LENGTH_LONG).show();
                setResult(RESULT_CANCELED);
                finish();
                return;
            }
        }
        textToSpeech = new TextToSpeech(this, status -> {
            TextToSpeech engine = textToSpeech;
            if (status == TextToSpeech.SUCCESS && engine != null
                    && !isFinishing() && !isDestroyed()) {
                int languageStatus = engine.setLanguage(new Locale("ar"));
                speechReady = languageStatus != TextToSpeech.LANG_MISSING_DATA
                        && languageStatus != TextToSpeech.LANG_NOT_SUPPORTED;
            }
        });
        setContentView(createScreen());
        if (savedInstanceState != null) {
            restoreScreenState(savedInstanceState);
        } else if (editingFarm != null) {
            populateExistingFarm();
        }
        int initialStep = savedInstanceState == null ? 0
                : savedInstanceState.getInt("guided_step", 0);
        showStep(Math.max(0, Math.min(2, initialStep)));
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        saveField(outState, "farm_name", nameField);
        saveField(outState, "farm_area", areaField);
        saveField(outState, "latitude", latitudeField);
        saveField(outState, "longitude", longitudeField);
        saveField(outState, "cultivar", cultivarField);
        saveField(outState, "planting_date", plantingDateField);
        saveField(outState, "soil_type", soilTypeField);
        saveField(outState, "field_capacity", fieldCapacityField);
        saveField(outState, "wilting_point", wiltingPointField);
        saveField(outState, "soil_source", soilSourceField);
        saveField(outState, "irrigation_method", irrigationMethodField);
        saveField(outState, "flow_rate", flowRateField);
        saveField(outState, "efficiency", efficiencyField);
        outState.putInt("guided_step", step);
        outState.putInt("crop_position",
                cropSelector == null ? 0 : cropSelector.getSelectedItemPosition());
        outState.putBoolean("has_latitude", latitude != null);
        if (latitude != null && longitude != null) {
            outState.putDouble("latitude", latitude);
            outState.putDouble("longitude", longitude);
        }
        outState.putString("location_source", locationSource);
    }

    private void saveField(Bundle state, String key, EditText field) {
        state.putString(key, value(field));
    }

    private void restoreScreenState(Bundle state) {
        restoreField(state, "farm_name", nameField);
        restoreField(state, "farm_area", areaField);
        restoreField(state, "latitude", latitudeField);
        restoreField(state, "longitude", longitudeField);
        restoreField(state, "cultivar", cultivarField);
        restoreField(state, "planting_date", plantingDateField);
        restoreField(state, "soil_type", soilTypeField);
        restoreField(state, "field_capacity", fieldCapacityField);
        restoreField(state, "wilting_point", wiltingPointField);
        restoreField(state, "soil_source", soilSourceField);
        restoreField(state, "irrigation_method", irrigationMethodField);
        restoreField(state, "flow_rate", flowRateField);
        restoreField(state, "efficiency", efficiencyField);
        if (cropSelector != null) {
            int position = state.getInt("crop_position", 0);
            if (position >= 0 && position < cropCodes.size()) {
                cropSelector.setSelection(position);
            }
        }
        if (state.getBoolean("has_latitude", false)) {
            latitude = state.getDouble("latitude");
            longitude = state.getDouble("longitude");
        } else {
            latitude = null;
            longitude = null;
        }
        locationSource = state.getString("location_source",
                FarmProfile.LOCATION_UNKNOWN);
        if (locationStatus != null) {
            locationStatus.setText(latitude == null
                    ? "لم يتم تحديد الموقع. يمكنك المتابعة بدونه."
                    : "تم الاحتفاظ بنقطة الموقع المحفوظة.");
        }
    }

    private void restoreField(Bundle state, String key, EditText field) {
        if (field != null) {
            field.setText(state.getString(key, ""));
        }
    }

    private void populateExistingFarm() {
        nameField.setText(editingFarm.getName());
        areaField.setText(Double.toString(editingFarm.getAreaHectares()));
        cultivarField.setText(editingFarm.getCultivar());
        plantingDateField.setText(editingFarm.getPlantingDateIso());
        soilTypeField.setText(editingFarm.getSoilType());
        fieldCapacityField.setText(editingFarm.getFieldCapacity() == null
                ? "" : Double.toString(editingFarm.getFieldCapacity()));
        wiltingPointField.setText(editingFarm.getWiltingPoint() == null
                ? "" : Double.toString(editingFarm.getWiltingPoint()));
        soilSourceField.setText(editingFarm.getSoilParameterSource());
        irrigationMethodField.setText(editingFarm.getIrrigationMethod());
        flowRateField.setText(editingFarm.getFlowRateM3PerHour() == null
                ? "" : Double.toString(editingFarm.getFlowRateM3PerHour()));
        efficiencyField.setText(editingFarm.getApplicationEfficiency() == null
                ? "" : Double.toString(editingFarm.getApplicationEfficiency() * 100.0));
        int cropPosition = cropCodes.indexOf(editingFarm.getCropCode());
        if (cropPosition > 0) {
            cropSelector.setSelection(cropPosition);
        }
        latitude = editingFarm.getLatitude();
        longitude = editingFarm.getLongitude();
        locationSource = editingFarm.getLocationSource();
        if (FarmProfile.LOCATION_MANUAL.equals(locationSource)) {
            latitudeField.setText(Double.toString(latitude));
            longitudeField.setText(Double.toString(longitude));
        }
        if (locationStatus != null) {
            locationStatus.setText(latitude == null
                    ? "الموقع غير محدد."
                    : "تم تحميل نقطة الموقع المحفوظة. اضغط تحديد الموقع لاستبدالها.");
        }
    }

    @Override
    public void onBackPressed() {
        if (step > 0) {
            showStep(step - 1);
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        removePendingLocationUpdate();
        if (textToSpeech != null) {
            textToSpeech.stop();
            textToSpeech.shutdown();
            textToSpeech = null;
        }
        if (repository != null) {
            repository.close();
            repository = null;
        }
        super.onDestroy();
    }

    private View createScreen() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(COLOR_BACKGROUND);

        page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        page.setPadding(dp(20), dp(22), dp(20), dp(30));
        scroll.addView(page);

        page.addView(text("نبض الجذور", 15, COLOR_PRIMARY, true));
        page.addView(text(editingFarm == null
                ? "أضف مزرعتك خطوة بخطوة" : "تعديل بيانات المزرعة",
                27, COLOR_TEXT, true));
        TextView intro = text(
                "أجب عن الأسئلة السهلة فقط. لا تحتاج إلى معرفة المصطلحات الزراعية.",
                17, COLOR_MUTED, false);
        intro.setPadding(0, dp(8), 0, dp(14));
        page.addView(intro);

        progress = text("", 16, COLOR_PRIMARY, true);
        progress.setPadding(0, dp(4), 0, dp(12));
        page.addView(progress);

        stepPanels = new LinearLayout[]{panel(), panel(), panel()};
        buildStepOne(stepPanels[0]);
        buildStepTwo(stepPanels[1]);
        buildStepThree(stepPanels[2]);
        for (LinearLayout panel : stepPanels) {
            page.addView(panel);
        }

        errorText = text("", 15, COLOR_ERROR, true);
        errorText.setPadding(0, dp(10), 0, dp(6));
        page.addView(errorText);

        nextButton = actionButton("التالي", true);
        nextButton.setOnClickListener(v -> advance());
        page.addView(nextButton);

        Button back = actionButton("رجوع", false);
        back.setOnClickListener(v -> {
            if (step == 0) {
                finish();
            } else {
                showStep(step - 1);
            }
        });
        page.addView(back);

        TextView footer = text(
                "يمكنك ترك بيانات التربة والري غير المعروفة فارغة. لن نخمنها بدلاً عنك.",
                13, COLOR_MUTED, false);
        footer.setPadding(0, dp(16), 0, 0);
        page.addView(footer);
        return scroll;
    }

    private void buildStepOne(LinearLayout panel) {
        addStepHeading(panel, "١ من ٣ — اسم المزرعة ومساحتها",
                "مثال: مزرعة الوادي. إذا لم تعرف المساحة بدقة، استخدم أقرب تقدير موثوق لديك.");
        nameField = addInput(panel, "ما اسم مزرعتك؟", "مثال: مزرعة الوادي");
        areaField = addInput(panel, "كم مساحة المزرعة بالهكتار؟",
                "مثال: 1.5", decimalInput());
        addSpeakButton(panel,
                "اكتب اسم المزرعة، ثم اكتب مساحتها بالهكتار. يمكنك طلب المساعدة من أحد أفراد الأسرة إذا لم تعرف المساحة.");
    }

    private void buildStepTwo(LinearLayout panel) {
        addStepHeading(panel, "٢ من ٣ — ماذا تزرع؟",
                "اختر المحصول الذي تزرعه في هذه المزرعة.");
        addCropSelector(panel);
        cultivarField = addInput(panel, "اسم الصنف (اختياري)",
                "اتركه فارغاً إذا لم تعرف اسم الصنف.");
        plantingDateField = addInput(panel, "متى زرعت؟ (اختياري)",
                "السنة-الشهر-اليوم، مثال 2026-10-15");
        plantingDateField.setTextDirection(View.TEXT_DIRECTION_LTR);
        addSpeakButton(panel,
                "اختر اسم المحصول من القائمة. إذا كنت لا تعرف الصنف أو تاريخ الزراعة، اتركهما فارغين.");
    }

    private void buildStepThree(LinearLayout panel) {
        addStepHeading(panel, "٣ من ٣ — أين تقع المزرعة؟",
                "يمكنك تحديد نقطة داخل المزرعة تلقائياً، أو إدخال الإحداثيات يدويًا، أو تخطي هذه الخطوة.");
        Button locate = actionButton("📍 حدّد موقعي داخل المزرعة", true);
        locate.setOnClickListener(v -> requestFarmLocation());
        panel.addView(locate);
        locationStatus = text(
                "لم يتم تحديد الموقع. يمكنك المتابعة بدونه.",
                15, COLOR_MUTED, false);
        locationStatus.setPadding(0, dp(8), 0, dp(12));
        panel.addView(locationStatus);
        panel.addView(text("أو أدخل إحداثيات المزرعة يدويًا (اختياري)", 16,
                COLOR_TEXT, true));
        latitudeField = addInput(panel, "خط العرض Latitude", "مثال: 15.3694",
                decimalInput());
        longitudeField = addInput(panel, "خط الطول Longitude", "مثال: 49.1659",
                decimalInput());
        latitudeField.setTextDirection(View.TEXT_DIRECTION_LTR);
        longitudeField.setTextDirection(View.TEXT_DIRECTION_LTR);
        Button clearLocation = actionButton("مسح نقطة الموقع", false);
        clearLocation.setOnClickListener(v -> {
            latitude = null;
            longitude = null;
            locationSource = FarmProfile.LOCATION_UNKNOWN;
            latitudeField.setText("");
            longitudeField.setText("");
            locationStatus.setText("تم مسح نقطة الموقع. يمكنك المتابعة دون موقع.");
        });
        panel.addView(clearLocation);
        TextView locationNote = text(
                "مهم: هذا يحدد نقطة واحدة للموقع فقط، ولا يرسم حدود الأرض. لا تحفظ هاتفك في مكان بعيد عن المزرعة عند تحديد الموقع.",
                13, COLOR_MUTED, false);
        panel.addView(locationNote);

        Button advanced = actionButton("بيانات إضافية (اختيارية لمن يعرفها)", false);
        advanced.setOnClickListener(v -> {
            View details = panel.findViewWithTag("advanced-fields");
            if (details != null) {
                details.setVisibility(details.getVisibility() == View.VISIBLE
                        ? View.GONE : View.VISIBLE);
            }
        });
        panel.addView(advanced);

        LinearLayout details = panel();
        details.setTag("advanced-fields");
        details.setVisibility(View.GONE);
        details.addView(text(
                "لا تدخل أرقاماً من التخمين. اترك الحقول فارغة إذا لم تكن لديك نتائج تحليل أو قياس.",
                14, COLOR_MUTED, false));
        soilTypeField = addInput(details, "نوع التربة (إن كنت تعرفه)",
                "مثال: رملية أو طينية");
        fieldCapacityField = addInput(details, "السعة الحقلية FC (م³/م³، اختياري)",
                "قيمة من تحليل التربة", decimalInput());
        wiltingPointField = addInput(details, "نقطة الذبول WP (م³/م³، اختياري)",
                "قيمة من تحليل التربة", decimalInput());
        soilSourceField = addInput(details, "مصدر تحليل التربة",
                "مثال: تقرير المختبر أو تاريخ القياس");
        irrigationMethodField = addInput(details, "طريقة الري",
                "مثال: تنقيط أو غمر أو رش");
        flowRateField = addInput(details, "تدفق الماء (متر مكعب/ساعة)",
                "لا تدخل قيمة إلا إذا كانت مقاسة", decimalInput());
        efficiencyField = addInput(details, "كفاءة الري (%)",
                "اتركها فارغة إذا لم تكن معروفة", decimalInput());
        panel.addView(details);
        addSpeakButton(panel,
                "اضغط على تحديد موقعي وأنت داخل المزرعة. البيانات الإضافية اختيارية، ولا تكتب قيمة لا تعرف مصدرها.");
    }

    private void addCropSelector(LinearLayout parent) {
        parent.addView(text("المحصول", 18, COLOR_TEXT, true));
        cropSelector = new Spinner(this);
        cropSelector.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        cropSelector.setMinimumHeight(dp(60));

        List<String> labels = new ArrayList<>();
        labels.add("🌱 اختر المحصول");
        cropCodes.clear();
        cropCodes.add("");
        try {
            CropReferenceCatalog catalog = CropReferenceCatalogLoader.load(
                    getAssets(), HadramoutReferenceDataRepository.CROP_ASSET);
            List<CropReferenceCatalog.CropReferenceRecord> crops =
                    new ArrayList<>(catalog.getCrops().values());
            Collections.sort(crops,
                    new Comparator<CropReferenceCatalog.CropReferenceRecord>() {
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
                    });
            for (CropReferenceCatalog.CropReferenceRecord crop : crops) {
                labels.add(cropEmoji(crop.getCode()) + " "
                        + crop.getNameArabic() + " — " + crop.getNameEnglish());
                cropCodes.add(crop.getCode());
            }
        } catch (Exception exception) {
            cropCodes.clear();
            cropCodes.add("");
            labels.clear();
            labels.add("تعذر تحميل قائمة المحاصيل");
        }
        if (editingFarm != null && !cropCodes.contains(editingFarm.getCropCode())) {
            labels.add("المحصول المسجل سابقًا: " + editingFarm.getCropCode());
            cropCodes.add(editingFarm.getCropCode());
        }
        ArrayAdapter<String> adapter = new ArrayAdapter<>(
                this, android.R.layout.simple_spinner_item, labels);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        cropSelector.setAdapter(adapter);
        cropSelector.setEnabled(cropCodes.size() > 1);
        parent.addView(cropSelector);
        parent.addView(text(
                "إذا لم تجد المحصول، لا تختر محصولاً مشابهاً؛ أخبر فريق الدعم باسم المحصول.",
                13, COLOR_MUTED, false));
    }

    private void addStepHeading(LinearLayout parent, String title, String help) {
        parent.addView(text(title, 21, COLOR_PRIMARY, true));
        TextView description = text(help, 17, COLOR_TEXT, false);
        description.setPadding(0, dp(8), 0, dp(14));
        parent.addView(description);
    }

    private void addSpeakButton(LinearLayout parent, String spokenText) {
        Button speak = actionButton("🔊 استمع إلى الشرح", false);
        speak.setOnClickListener(v -> speak(spokenText));
        parent.addView(speak);
    }

    private void showStep(int selectedStep) {
        step = selectedStep;
        for (int i = 0; i < stepPanels.length; i++) {
            stepPanels[i].setVisibility(i == step ? View.VISIBLE : View.GONE);
        }
        progress.setText("الخطوة " + (step + 1) + " من 3");
        nextButton.setText(step == 2
                ? (editingFarm == null ? "احفظ المزرعة" : "احفظ التعديلات")
                : "التالي");
        errorText.setText("");
        if (step == 0) {
            speak("الخطوة الأولى. اكتب اسم المزرعة ومساحتها.");
        } else if (step == 1) {
            speak("الخطوة الثانية. اختر المحصول الذي تزرعه.");
        } else {
            speak("الخطوة الثالثة. حدد موقع المزرعة إذا أردت، ثم احفظ.");
        }
    }

    private void advance() {
        errorText.setText("");
        try {
            if (step == 0) {
                requiredText(nameField, "اسم المزرعة");
                requiredNumber(areaField, "المساحة");
                showStep(1);
            } else if (step == 1) {
                selectedCropCode();
                showStep(2);
            } else {
                saveFarm();
            }
        } catch (IllegalArgumentException exception) {
            errorText.setText(exception.getMessage());
            speak(exception.getMessage());
        }
    }

    private void saveFarm() {
        if (saving) {
            return;
        }
        saving = true;
        nextButton.setEnabled(false);
        try {
            String name = requiredText(nameField, "اسم المزرعة");
            double area = requiredNumber(areaField, "المساحة");
            if (name.length() > 100) {
                throw new IllegalArgumentException("اسم المزرعة يجب ألا يتجاوز 100 حرف.");
            }
            if (area > 100000.0) {
                throw new IllegalArgumentException("المساحة يجب ألا تتجاوز 100,000 هكتار.");
            }
            String cropCode = selectedCropCode();
            String plantingDate = normalizeDigits(value(plantingDateField));
            if (!plantingDate.isEmpty() && !isValidIsoDate(plantingDate)) {
                throw new IllegalArgumentException(
                        "تاريخ الزراعة غير صالح. استخدم الصيغة YYYY-MM-DD.");
            }

            Double fieldCapacity = optionalNumber(fieldCapacityField, "FC");
            Double wiltingPoint = optionalNumber(wiltingPointField, "WP");
            if ((fieldCapacity == null) != (wiltingPoint == null)) {
                throw new IllegalArgumentException(
                        "إذا أدخلت بيانات التربة، أدخل القيمتين FC وWP معاً.");
            }
            if (fieldCapacity != null && (wiltingPoint < 0.0
                    || fieldCapacity > 1.0 || fieldCapacity <= wiltingPoint)) {
                throw new IllegalArgumentException(
                        "تحقق من القيم: يجب أن تكون 0 ≤ WP < FC ≤ 1 بوحدة م³/م³.");
            }
            String soilSource = value(soilSourceField);
            if (fieldCapacity != null && soilSource.isEmpty()) {
                throw new IllegalArgumentException(
                        "اكتب مصدر قيم التربة، أو اترك قيم FC وWP فارغة.");
            }
            if (fieldCapacity == null) {
                soilSource = "";
            }

            Double flowRate = optionalNumber(flowRateField, "تدفق الماء");
            if (flowRate != null && (flowRate <= 0.0 || flowRate > 1000000.0)) {
                throw new IllegalArgumentException(
                        "معدل التدفق يجب أن يكون أكبر من صفر ولا يتجاوز 1,000,000 م³/ساعة.");
            }
            Double efficiencyPercent = optionalNumber(efficiencyField, "كفاءة الري");
            if (efficiencyPercent != null
                    && (efficiencyPercent <= 0.0 || efficiencyPercent > 100.0)) {
                throw new IllegalArgumentException(
                        "كفاءة الري يجب أن تكون أكبر من صفر وحتى 100%.");
            }
            Double efficiency = efficiencyPercent == null
                    ? null : efficiencyPercent / 100.0;

            Double manualLatitude = optionalNumber(latitudeField, "خط العرض");
            Double manualLongitude = optionalNumber(longitudeField, "خط الطول");
            if ((manualLatitude == null) != (manualLongitude == null)) {
                throw new IllegalArgumentException(
                        "أدخل خط العرض وخط الطول معًا، أو اتركهما فارغين.");
            }
            if (manualLatitude != null && (manualLatitude < -90.0
                    || manualLatitude > 90.0 || manualLongitude < -180.0
                    || manualLongitude > 180.0)) {
                throw new IllegalArgumentException(
                        "خط العرض يجب أن يكون بين -90 و90، وخط الطول بين -180 و180.");
            }
            Double savedLatitude = latitude;
            Double savedLongitude = longitude;
            String savedLocationSource = locationSource;
            if (manualLatitude != null) {
                savedLatitude = manualLatitude;
                savedLongitude = manualLongitude;
                savedLocationSource = FarmProfile.LOCATION_MANUAL;
            }

            FarmProfile farm;
            if (editingFarm == null) {
                farm = FarmProfile.create(
                        name, savedLatitude, savedLongitude, area, cropCode,
                        value(cultivarField),
                        plantingDate,
                        value(soilTypeField),
                        fieldCapacity, wiltingPoint, soilSource,
                        value(irrigationMethodField), flowRate, efficiency,
                        savedLocationSource
                );
                repository.insert(farm);
            } else {
                farm = new FarmProfile(
                        editingFarm.getFarmId(), name, savedLatitude, savedLongitude, area, cropCode,
                        value(cultivarField), plantingDate,
                        value(soilTypeField), fieldCapacity, wiltingPoint, soilSource,
                        fieldCapacity == null ? "UNKNOWN" : "USER_ENTERED_UNVERIFIED",
                        value(irrigationMethodField), flowRate, efficiency,
                        savedLocationSource, editingFarm.getCreatedAtEpochMillis()
                );
                if (repository.update(farm) != 1) {
                    throw new IllegalStateException("لم يتم تحديث سجل المزرعة.");
                }
            }
            Toast.makeText(this, editingFarm == null
                    ? "تم حفظ المزرعة على الهاتف" : "تم تحديث بيانات المزرعة",
                    Toast.LENGTH_LONG).show();
            speak(editingFarm == null
                    ? "تم حفظ المزرعة بنجاح." : "تم تحديث المزرعة بنجاح.");
            setResult(RESULT_OK);
            finish();
        } catch (IllegalArgumentException exception) {
            saving = false;
            nextButton.setEnabled(true);
            errorText.setText(exception.getMessage());
            speak(exception.getMessage());
        } catch (Exception exception) {
            saving = false;
            nextButton.setEnabled(true);
            errorText.setText("تعذر حفظ المزرعة. تحقق من البيانات وحاول مرة أخرى.");
        }
    }

    private void requestFarmLocation() {
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                != PackageManager.PERMISSION_GRANTED
                && checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{
                    Manifest.permission.ACCESS_FINE_LOCATION,
                    Manifest.permission.ACCESS_COARSE_LOCATION
            }, REQUEST_LOCATION);
            return;
        }
        acquireFarmLocation();
    }

    private void acquireFarmLocation() {
        LocationManager manager = (LocationManager) getSystemService(Context.LOCATION_SERVICE);
        if (manager == null) {
            locationStatus.setText("خدمة تحديد الموقع غير متاحة على هذا الجهاز.");
            return;
        }
        String provider = null;
        try {
            boolean fine = checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                    == PackageManager.PERMISSION_GRANTED;
            if (fine) {
                provider = manager.isProviderEnabled(LocationManager.GPS_PROVIDER)
                        ? LocationManager.GPS_PROVIDER
                        : manager.getBestProvider(new Criteria(), true);
            } else {
                // Approximate-only permission must never fall back to GPS_PROVIDER.
                provider = manager.isProviderEnabled(LocationManager.NETWORK_PROVIDER)
                        ? LocationManager.NETWORK_PROVIDER : null;
            }
            if (provider == null) {
                locationStatus.setText("شغّل خدمة الموقع في الهاتف ثم حاول مرة أخرى.");
                return;
            }

            Location last = manager.getLastKnownLocation(provider);
            if (isAcceptableLocation(last, 300000L)) {
                acceptLocation(last);
                return;
            }

            locationStatus.setText("جارٍ تحديد موقعك... ابقَ داخل المزرعة وانتظر.");
            removePendingLocationUpdate();
            pendingLocationListener = new LocationListener() {
                @Override
                public void onLocationChanged(Location location) {
                    acceptLocation(location);
                    removePendingLocationUpdate();
                }
                @Override public void onProviderDisabled(String name) {
                    locationStatus.setText("تم إيقاف خدمة الموقع. يمكنك المحاولة مرة أخرى.");
                }
                @Override public void onProviderEnabled(String name) { }
                @Override public void onStatusChanged(String name, int status, Bundle extras) { }
            };
            manager.requestSingleUpdate(provider, pendingLocationListener, Looper.getMainLooper());
            locationTimeout = () -> {
                removePendingLocationUpdate();
                locationStatus.setText("لم نتمكن من تحديد الموقع خلال الوقت المحدد. حاول في مكان مفتوح أو تابع دون موقع.");
            };
            mainHandler.postDelayed(locationTimeout, 20000L);
        } catch (SecurityException exception) {
            locationStatus.setText("لم يسمح الهاتف بتحديد الموقع. تحقق من إذن الموقع.");
        } catch (Exception exception) {
            locationStatus.setText("تعذر تحديد الموقع الآن. يمكنك المتابعة بدونه.");
        }
    }

    private void acceptLocation(Location location) {
        if (!isAcceptableLocation(location, 300000L)) {
            locationStatus.setText("إشارة الموقع ضعيفة جداً. انتقل إلى مكان مفتوح وحاول مرة أخرى.");
            return;
        }
        latitude = location.getLatitude();
        longitude = location.getLongitude();
        locationSource = FarmProfile.LOCATION_DEVICE;
        if (latitudeField != null) {
            latitudeField.setText("");
            longitudeField.setText("");
        }
        locationStatus.setText("تم تحديد نقطة داخل المزرعة. دقة الجهاز التقريبية: "
                + Math.round(location.getAccuracy()) + " متر.");
        speak("تم تحديد موقع المزرعة. تذكر أن هذه نقطة واحدة وليست حدود الأرض.");
    }

    static boolean isAcceptableLocation(Location location, long maximumAgeMillis) {
        if (location == null || !isFinite(location.getLatitude())
                || !isFinite(location.getLongitude())
                || location.getLatitude() < -90.0 || location.getLatitude() > 90.0
                || location.getLongitude() < -180.0 || location.getLongitude() > 180.0
                || !(Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? location.hasAccuracy() : location.getAccuracy() > 0f)
                || !isFinite(location.getAccuracy())
                || location.getAccuracy() < 0f || location.getAccuracy() > 1000f) {
            return false;
        }
        long now = System.currentTimeMillis();
        return location.getTime() > 0L && location.getTime() <= now
                && now - location.getTime() <= maximumAgeMillis;
    }

    private void removePendingLocationUpdate() {
        if (locationTimeout != null) {
            mainHandler.removeCallbacks(locationTimeout);
            locationTimeout = null;
        }
        if (pendingLocationListener == null) {
            return;
        }
        try {
            LocationManager manager = (LocationManager) getSystemService(Context.LOCATION_SERVICE);
            if (manager != null) {
                manager.removeUpdates(pendingLocationListener);
            }
        } catch (SecurityException ignored) {
            // Permission may have been revoked while the screen was open.
        }
        pendingLocationListener = null;
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_LOCATION) {
            boolean granted = false;
            for (int result : grantResults) {
                granted |= result == PackageManager.PERMISSION_GRANTED;
            }
            if (granted) {
                acquireFarmLocation();
            } else {
                locationStatus.setText("لم تمنح إذن الموقع. يمكنك المتابعة دون تحديده.");
            }
        }
    }

    private void speak(String message) {
        if (message == null || message.trim().isEmpty()) {
            return;
        }
        if (speechReady && textToSpeech != null) {
            textToSpeech.speak(message, TextToSpeech.QUEUE_FLUSH, null, "rootpulse-guide");
        } else {
            Toast.makeText(this, message, Toast.LENGTH_LONG).show();
        }
    }

    private LinearLayout panel() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        layout.setPadding(dp(16), dp(18), dp(16), dp(18));
        layout.setBackgroundColor(Color.WHITE);
        return layout;
    }

    private EditText addInput(LinearLayout parent, String label, String hint) {
        return addInput(parent, label, hint, InputType.TYPE_CLASS_TEXT);
    }

    private EditText addInput(LinearLayout parent, String label, String hint, int inputType) {
        TextView title = text(label, 17, COLOR_TEXT, true);
        title.setPadding(0, dp(12), 0, dp(6));
        parent.addView(title);
        EditText field = new EditText(this);
        field.setSingleLine(true);
        field.setTextSize(18);
        field.setMinHeight(dp(58));
        field.setPadding(dp(14), dp(10), dp(14), dp(10));
        field.setHint(hint);
        field.setInputType(inputType);
        field.setTextDirection(inputType == InputType.TYPE_CLASS_TEXT
                ? View.TEXT_DIRECTION_RTL : View.TEXT_DIRECTION_LTR);
        field.setContentDescription(label + ". " + hint);
        parent.addView(field);
        return field;
    }

    private Button actionButton(String label, boolean primary) {
        Button button = new Button(this);
        button.setText(label);
        button.setTextSize(17);
        button.setMinHeight(dp(62));
        button.setAllCaps(false);
        button.setTextColor(primary ? Color.WHITE : COLOR_PRIMARY);
        button.setBackgroundTintList(android.content.res.ColorStateList.valueOf(
                primary ? COLOR_PRIMARY : Color.rgb(230, 244, 236)));
        button.setContentDescription(label);
        return button;
    }

    private TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setTextDirection(View.TEXT_DIRECTION_RTL);
        view.setGravity(Gravity.START);
        view.setTypeface(android.graphics.Typeface.DEFAULT,
                bold ? android.graphics.Typeface.BOLD : android.graphics.Typeface.NORMAL);
        return view;
    }

    private String selectedCropCode() {
        int position = cropSelector == null ? 0 : cropSelector.getSelectedItemPosition();
        if (position <= 0 || position >= cropCodes.size()) {
            throw new IllegalArgumentException("اختر المحصول من القائمة أولاً.");
        }
        return cropCodes.get(position);
    }

    private String cropEmoji(String code) {
        switch (code) {
            case "TOMATO": return "🍅";
            case "ONION": return "🧅";
            case "DATE_PALM": return "🌴";
            case "COWPEA": return "🫘";
            case "CORN":
            case "MAIZE": return "🌽";
            case "ALFALFA": return "🌿";
            case "POTATO": return "🥔";
            case "CUCUMBER": return "🥒";
            case "CARROT": return "🥕";
            default: return "🌱";
        }
    }

    private String requiredText(EditText field, String label) {
        String result = value(field);
        if (result.isEmpty()) {
            throw new IllegalArgumentException("أدخل " + label + " من فضلك.");
        }
        return result;
    }

    private double requiredNumber(EditText field, String label) {
        Double result = optionalNumber(field, label);
        if (result == null || result <= 0.0) {
            throw new IllegalArgumentException("أدخل " + label + " أكبر من صفر.");
        }
        return result;
    }

    private Double optionalNumber(EditText field, String label) {
        String raw = normalizeDigits(value(field));
        if (raw.isEmpty()) {
            return null;
        }
        try {
            double parsed = Double.parseDouble(raw);
            if (Double.isNaN(parsed) || Double.isInfinite(parsed)) {
                throw new NumberFormatException("not finite");
            }
            return parsed;
        } catch (NumberFormatException exception) {
            throw new IllegalArgumentException("قيمة " + label + " غير صحيحة.");
        }
    }

    private String value(EditText field) {
        return field == null || field.getText() == null
                ? "" : field.getText().toString().trim();
    }

    private String normalizeDigits(String input) {
        StringBuilder output = new StringBuilder();
        for (int i = 0; i < input.length(); i++) {
            char c = input.charAt(i);
            if (c >= '\u0660' && c <= '\u0669') {
                output.append((char) ('0' + c - '\u0660'));
            } else if (c >= '\u06F0' && c <= '\u06F9') {
                output.append((char) ('0' + c - '\u06F0'));
            } else if (c == '\u066B' || c == ',') {
                output.append('.');
            } else if (c != '\u066C' && !Character.isWhitespace(c)) {
                output.append(c);
            }
        }
        return output.toString();
    }

    private boolean isValidIsoDate(String value) {
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        format.setLenient(false);
        ParsePosition position = new ParsePosition(0);
        return format.parse(value, position) != null
                && position.getIndex() == value.length();
    }

    private int decimalInput() {
        return InputType.TYPE_CLASS_NUMBER
                | InputType.TYPE_NUMBER_FLAG_DECIMAL
                | InputType.TYPE_NUMBER_FLAG_SIGNED;
    }

    private static boolean isFinite(double value) {
        return !Double.isNaN(value) && !Double.isInfinite(value);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
