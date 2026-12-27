package com.rootpulse.intelligence;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.content.Context;
import android.content.Intent;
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
import java.util.Calendar;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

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
    private final ExecutorService databaseExecutor = Executors.newSingleThreadExecutor();
    private volatile boolean activityDestroyed;
    private boolean editingRequested;
    private FarmRepository repository;
    private FarmProfile editingFarm;
    private TextToSpeech textToSpeech;
    private boolean speechReady;
    private boolean saving;
    private boolean pendingLocationSettingsReturn;
    private boolean resumeLocationOnForeground;
    private boolean locationPermissionPromptAttempted;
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
    private Spinner waterSourceSelector;
    private Spinner irrigationMethodSelector;
    private final List<String> waterSourceValues = new ArrayList<>();
    private final List<String> irrigationMethodValues = new ArrayList<>();
    private Button speechToggle;
    private boolean speechEnabled = false;
    private int lastSpokenStep = -1;
    private EditText cultivarField;
    private EditText plantingDateField;
    private Button plantingDateButton;
    private boolean plantingDateChanged;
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
        editingRequested = requestedFarmId != null && !requestedFarmId.trim().isEmpty();
        if (!editingRequested) {
            initializeScreen(savedInstanceState);
            return;
        }
        setContentView(createLoadingScreen());
        final String farmId = requestedFarmId.trim();
        databaseExecutor.execute(() -> {
            FarmProfile loadedFarm = null;
            Exception loadError = null;
            try {
                loadedFarm = repository.getById(farmId);
            } catch (Exception exception) {
                loadError = exception;
            }
            final FarmProfile result = loadedFarm;
            final Exception error = loadError;
            mainHandler.post(() -> {
                if (activityDestroyed || isFinishing() || isDestroyed()) return;
                if (error != null || result == null) {
                    Toast.makeText(this, error == null
                            ? "المزرعة المطلوبة غير موجودة."
                            : "تعذر تحميل بيانات المزرعة.", Toast.LENGTH_LONG).show();
                    setResult(RESULT_CANCELED);
                    finish();
                    return;
                }
                editingFarm = result;
                initializeScreen(savedInstanceState);
            });
        });
    }

    private View createLoadingScreen() {
        TextView loading = text("جارٍ تحميل بيانات المزرعة...", 18, COLOR_TEXT, true);
        loading.setGravity(Gravity.CENTER);
        loading.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        loading.setBackgroundColor(COLOR_BACKGROUND);
        return loading;
    }

    private void initializeScreen(Bundle savedInstanceState) {
        if (activityDestroyed || isFinishing() || isDestroyed()) return;
        setContentView(createScreen());
        if (savedInstanceState != null
                && savedInstanceState.getBoolean("guided_screen_initialized", false)) {
            restoreScreenState(savedInstanceState);
        } else if (editingFarm != null) {
            populateExistingFarm();
        }
        int initialStep = savedInstanceState == null ? 0
                : savedInstanceState.getInt("guided_step", 0);
        showStep(Math.max(0, Math.min(2, initialStep)));
        textToSpeech = new TextToSpeech(this, status -> {
            TextToSpeech engine = textToSpeech;
            if (status == TextToSpeech.SUCCESS && engine != null
                    && !activityDestroyed && !isFinishing() && !isDestroyed()) {
                int languageStatus = engine.setLanguage(new Locale("ar"));
                speechReady = languageStatus != TextToSpeech.LANG_MISSING_DATA
                        && languageStatus != TextToSpeech.LANG_NOT_SUPPORTED;
                if (speechReady) speakCurrentStepIfNeeded();
            }
        });
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putBoolean("guided_screen_initialized", nameField != null);
        saveField(outState, "farm_name", nameField);
        saveField(outState, "farm_area", areaField);
        saveField(outState, "latitude", latitudeField);
        saveField(outState, "longitude", longitudeField);
        saveField(outState, "cultivar", cultivarField);
        saveField(outState, "planting_date", plantingDateField);
        outState.putBoolean("planting_date_changed", plantingDateChanged);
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
        outState.putBoolean("location_permission_prompt_attempted",
                locationPermissionPromptAttempted);
        outState.putBoolean("speech_enabled", speechEnabled);
        outState.putInt("last_spoken_step", lastSpokenStep);
        outState.putInt("water_source_position",
                waterSourceSelector == null ? 0 : waterSourceSelector.getSelectedItemPosition());
        outState.putInt("irrigation_method_position",
                irrigationMethodSelector == null ? 0 : irrigationMethodSelector.getSelectedItemPosition());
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
        plantingDateChanged = state.getBoolean("planting_date_changed", false);
        updatePlantingDateButton();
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
        locationPermissionPromptAttempted =
                state.getBoolean("location_permission_prompt_attempted", false);
        speechEnabled = state.getBoolean("speech_enabled", false);
        lastSpokenStep = state.getInt("last_spoken_step", -1);
        if (waterSourceSelector != null) {
            int position = state.getInt("water_source_position", 0);
            if (position >= 0 && position < waterSourceValues.size()) {
                waterSourceSelector.setSelection(position);
            }
        }
        if (irrigationMethodSelector != null) {
            int position = state.getInt("irrigation_method_position", 0);
            if (position >= 0 && position < irrigationMethodValues.size()) {
                irrigationMethodSelector.setSelection(position);
            }
        }
        updateSpeechToggle();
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
        int cropPosition = cropCodes.indexOf(editingFarm.getCropCode());
        if (cropPosition > 0) {
            cropSelector.setSelection(cropPosition);
        }
        selectSpinnerValue(waterSourceSelector, waterSourceValues,
                editingFarm.getWaterSource());
        selectSpinnerValue(irrigationMethodSelector, irrigationMethodValues,
                editingFarm.getIrrigationMethod());
        if (plantingDateField != null) {
            plantingDateField.setText(editingFarm.getPlantingDateIso());
            plantingDateChanged = false;
            updatePlantingDateButton();
        }
        latitude = editingFarm.getLatitude();
        longitude = editingFarm.getLongitude();
        locationSource = editingFarm.getLocationSource();
        if (locationStatus != null) {
            locationStatus.setText(latitude == null
                    ? "لم يتم تحديد الموقع. يمكنك المتابعة دون موقع."
                    : "تم تحميل موقع المزرعة. يمكنك تحديثه أو المتابعة.");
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
        activityDestroyed = true;
        if (repository != null) {
            try {
                databaseExecutor.execute(() -> {
                    repository.close();
                    repository = null;
                });
            } catch (java.util.concurrent.RejectedExecutionException ignored) {
                // Repository work is no longer accepted after destruction.
            }
        }
        databaseExecutor.shutdown();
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
        page.addView(text(!editingRequested
                ? "أضف مزرعتك خطوة بخطوة" : "تعديل بيانات المزرعة",
                27, COLOR_TEXT, true));
        TextView intro = text(
                "أجب عن الأسئلة السهلة فقط. لا تحتاج إلى معرفة المصطلحات الزراعية.",
                17, COLOR_MUTED, false);
        intro.setPadding(0, dp(8), 0, dp(14));
        page.addView(intro);

        speechToggle = actionButton("🔇 الشرح الصوتي التلقائي: متوقف", false);
        speechToggle.setOnClickListener(v -> {
            speechEnabled = !speechEnabled;
            if (!speechEnabled && textToSpeech != null) {
                textToSpeech.stop();
            }
            updateSpeechToggle();
            if (speechEnabled) {
                lastSpokenStep = -1;
                speakCurrentStepIfNeeded();
            }
        });
        page.addView(speechToggle);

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
        addStepHeading(panel, "١ من ٣ — عرّف مزرعتك",
                "ابدأ باسم بسيط للمزرعة، ثم أدخل مساحتها التقريبية إذا كانت معروفة.");
        nameField = addInput(panel, "اسم المزرعة", "مثال: مزرعة الوادي");
        areaField = addInput(panel, "المساحة التقريبية (هكتار)",
                "مثال: 1.5", decimalInput());
        addSpeakButton(panel,
                "اكتب اسم المزرعة والمساحة التقريبية. المساحة تساعد في حساب إجمالي كمية المياه، ويجب ألا تدخل رقماً تخمينياً.");
    }

    private void buildStepTwo(LinearLayout panel) {
        addStepHeading(panel, "٢ من ٣ — ماذا تزرع وكيف تروي؟",
                "اختر ما تعرفه من القوائم. لا نطلب منك قياسات أو مصطلحات علمية.");
        addCropSelector(panel);
        waterSourceSelector = addChoiceSpinner(panel, "من أين تحصل على الماء؟",
                new String[]{"اختر مصدر المياه", "بئر", "قناة أو شبكة", "مياه أمطار مجمعة", "مصدر آخر"},
                new String[]{"", "WELL", "CANAL_OR_NETWORK", "RAINWATER", "OTHER"},
                waterSourceValues);
        irrigationMethodSelector = addChoiceSpinner(panel, "كيف تروي مزرعتك؟",
                new String[]{"اختر طريقة الري", "تنقيط", "غمر", "رش", "طريقة أخرى"},
                new String[]{"", "DRIP", "FLOOD", "SPRINKLER", "OTHER"},
                irrigationMethodValues);

        plantingDateField = new EditText(this);
        plantingDateField.setVisibility(View.GONE);
        panel.addView(plantingDateField);
        plantingDateButton = actionButton("تاريخ الزراعة (اختياري)", false);
        plantingDateButton.setOnClickListener(v -> showPlantingDatePicker());
        panel.addView(plantingDateButton);

        addSpeakButton(panel,
                "اختر المحصول ومصدر المياه وطريقة الري. ويمكنك اختيار تاريخ الزراعة إن كنت تتذكره؛ هذا يساعد على تقدير مرحلة النمو، ويمكنك تخطيه.");
    }

    private void showPlantingDatePicker() {
        Calendar calendar = Calendar.getInstance();
        String existing = value(plantingDateField).trim();
        if (existing.matches("\\d{4}-\\d{2}-\\d{2}")) {
            try {
                SimpleDateFormat iso = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
                iso.setLenient(false);
                java.util.Date parsed = iso.parse(existing);
                if (parsed != null) calendar.setTime(parsed);
            } catch (java.text.ParseException ignored) {
                // Ignore an invalid legacy value and start from today.
            }
        }
        DatePickerDialog dialog = new DatePickerDialog(
                this,
                (view, year, month, dayOfMonth) -> {
                    plantingDateField.setText(String.format(Locale.ROOT,
                            "%04d-%02d-%02d", year, month + 1, dayOfMonth));
                    plantingDateChanged = true;
                    updatePlantingDateButton();
                },
                calendar.get(Calendar.YEAR),
                calendar.get(Calendar.MONTH),
                calendar.get(Calendar.DAY_OF_MONTH));
        dialog.setButton(AlertDialog.BUTTON_NEUTRAL, "مسح التاريخ", (window, which) -> {
            plantingDateField.setText("");
            plantingDateChanged = true;
            updatePlantingDateButton();
        });
        dialog.show();
    }

    private void updatePlantingDateButton() {
        if (plantingDateButton == null || plantingDateField == null) return;
        String date = value(plantingDateField).trim();
        plantingDateButton.setText(date.isEmpty()
                ? "تاريخ الزراعة (اختياري)"
                : "تاريخ الزراعة: " + date);
    }

    private void buildStepThree(LinearLayout panel) {
        addStepHeading(panel, "٣ من ٣ — أين تقع المزرعة؟",
                "اختر هذا الخيار فقط إذا كنت واقفاً داخل المزرعة الآن. إذا كانت مزرعتك في مكان آخر، لا تستخدم موقع هاتفك؛ احفظ المزرعة وحدد مكانها لاحقاً من الخريطة.");
        Button locate = actionButton("📍 أنا داخل المزرعة الآن", true);
        locate.setOnClickListener(v -> {
            new AlertDialog.Builder(this)
                    .setTitle("تأكيد موقع المزرعة")
                    .setMessage("هل أنت واقف الآن داخل المزرعة التي تريد تسجيلها؟")
                    .setPositiveButton("نعم، حدّد موقعي", (dialog, which) -> requestFarmLocation())
                    .setNegativeButton("لا، المزرعة بعيدة", (dialog, which) -> {
                        removePendingLocationUpdate();
                        resumeLocationOnForeground = false;
                        latitude = null;
                        longitude = null;
                        locationSource = FarmProfile.LOCATION_UNKNOWN;
                        locationStatus.setText("لم نستخدم موقع الهاتف. يمكنك تحديد موقع المزرعة من الخريطة بعد الحفظ.");
                    })
                    .setNeutralButton("إلغاء", null)
                    .show();
        });
        panel.addView(locate);
        locationStatus = text(
                "لم نحدد موقعاً بعد. إذا كنت في صنعاء ومزرعتك في حضرموت، اختر «المزرعة بعيدة» ولا تستخدم GPS.",
                15, COLOR_MUTED, false);
        locationStatus.setPadding(0, dp(10), 0, dp(12));
        panel.addView(locationStatus);
        Button clearLocation = actionButton("سأحدد موقعها لاحقاً", false);
        clearLocation.setOnClickListener(v -> {
            removePendingLocationUpdate();
            resumeLocationOnForeground = false;
            latitude = null;
            longitude = null;
            locationSource = FarmProfile.LOCATION_UNKNOWN;
            locationStatus.setText("لم نستخدم موقع الهاتف. يمكنك تحديد موقع المزرعة من الخريطة بعد الحفظ.");
        });
        panel.addView(clearLocation);
        panel.addView(text(
                "موقع المزرعة نقطة مرجعية فقط، ولا يرسم حدود الأرض. سنطلب منك تحديد الحدود في خطوة مستقلة.",
                14, COLOR_MUTED, false));
        addSpeakButton(panel,
                "إذا كنت واقفاً داخل المزرعة اضغط أنا داخل المزرعة الآن ثم أكد. إذا كانت المزرعة بعيدة، اختر سأحدد موقعها لاحقاً. لن نستخدم موقع هاتفك تلقائياً.");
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
                        + (crop.getNameArabic() == null
                        ? crop.getCode() : crop.getNameArabic()));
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

    private Spinner addChoiceSpinner(
            LinearLayout parent,
            String title,
            String[] labels,
            String[] values,
            List<String> valueStore
    ) {
        parent.addView(text(title, 17, COLOR_TEXT, true));
        Spinner spinner = new Spinner(this);
        spinner.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        spinner.setMinimumHeight(dp(58));
        ArrayAdapter<String> adapter = new ArrayAdapter<>(
                this, android.R.layout.simple_spinner_item, labels);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
        valueStore.clear();
        Collections.addAll(valueStore, values);
        parent.addView(spinner);
        return spinner;
    }

    private void selectSpinnerValue(
            Spinner spinner, List<String> values, String value
    ) {
        if (spinner == null || value == null) return;
        int position = values.indexOf(value);
        if (position >= 0) spinner.setSelection(position);
    }

    private String selectedSpinnerValue(Spinner spinner, List<String> values) {
        int position = spinner == null ? 0 : spinner.getSelectedItemPosition();
        return position < 0 || position >= values.size() ? "" : values.get(position);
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
        speakCurrentStepIfNeeded();
        if (step == 2) maybeStartLocationCapture();
    }

    private void maybeStartLocationCapture() {
        // Location is never requested or read automatically when this step opens.
        // The farmer must explicitly confirm that the handset is physically inside
        // the farm before requestFarmLocation() can ask for permission or capture GPS.
        if (activityDestroyed || locationStatus == null) return;
        if (latitude == null || longitude == null) {
            locationStatus.setText(
                    "لم نحدد موقعاً بعد. اضغط «أنا داخل المزرعة الآن» فقط إذا كنت واقفاً داخلها، وإلا حدد الموقع لاحقاً من الخريطة.");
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
        }
    }

    private void saveFarm() {
        if (saving) return;
        saving = true;
        nextButton.setEnabled(false);
        try {
            String name = requiredText(nameField, "اسم المزرعة");
            double area = requiredNumber(areaField, "المساحة التقريبية");
            if (name.length() > 100) {
                throw new IllegalArgumentException("اسم المزرعة يجب ألا يتجاوز 100 حرف.");
            }
            if (area > 100000.0) {
                throw new IllegalArgumentException("المساحة يجب ألا تتجاوز 100,000 هكتار.");
            }
            String cropCode = selectedCropCode();
            String plantingDate = editingFarm == null || plantingDateChanged
                    ? value(plantingDateField).trim()
                    : editingFarm.getPlantingDateIso();
            Double savedLatitude = latitude;
            Double savedLongitude = longitude;
            String savedLocationSource = locationSource;

            // Preserve legacy scientific metadata on edits. The farmer-facing
            // onboarding no longer asks for laboratory or engineering values.
            String cultivar = editingFarm == null ? "" : editingFarm.getCultivar();
            String soilType = editingFarm == null ? "" : editingFarm.getSoilType();
            Double fieldCapacity = editingFarm == null ? null : editingFarm.getFieldCapacity();
            Double wiltingPoint = editingFarm == null ? null : editingFarm.getWiltingPoint();
            String soilSource = editingFarm == null ? "" : editingFarm.getSoilParameterSource();
            String irrigationMethod = selectedSpinnerValue(
                    irrigationMethodSelector, irrigationMethodValues);
            String waterSource = selectedSpinnerValue(
                    waterSourceSelector, waterSourceValues);
            Double flowRate = editingFarm == null ? null : editingFarm.getFlowRateM3PerHour();
            Double efficiency = editingFarm == null ? null : editingFarm.getApplicationEfficiency();

            final boolean updating = editingFarm != null;
            final FarmProfile farm;
            if (!updating) {
                farm = FarmProfile.create(
                        name, savedLatitude, savedLongitude, area, cropCode,
                        cultivar, plantingDate, soilType,
                        fieldCapacity, wiltingPoint, soilSource,
                        irrigationMethod, waterSource, flowRate, efficiency,
                        savedLocationSource
                );
            } else {
                farm = new FarmProfile(
                        editingFarm.getFarmId(), name, savedLatitude, savedLongitude,
                        area, cropCode, cultivar, plantingDate, soilType,
                        fieldCapacity, wiltingPoint, soilSource,
                        fieldCapacity == null ? "UNKNOWN" : "USER_ENTERED_UNVERIFIED",
                        irrigationMethod, waterSource, flowRate, efficiency,
                        savedLocationSource, editingFarm.getCreatedAtEpochMillis()
                );
            }
            final String savedFarmId = farm.getFarmId();
            nextButton.setText("جارٍ الحفظ...");
            databaseExecutor.execute(() -> {
                try {
                    if (updating) {
                        if (repository.update(farm) != 1) {
                            throw new IllegalStateException("لم يتم تحديث سجل المزرعة.");
                        }
                    } else {
                        repository.insert(farm);
                    }
                    mainHandler.post(() -> {
                        if (activityDestroyed || isFinishing() || isDestroyed()) return;
                        Toast.makeText(this, updating
                                ? "تم تحديث بيانات المزرعة" : "تم حفظ المزرعة على الهاتف",
                                Toast.LENGTH_LONG).show();
                        setResult(RESULT_OK);
                        new android.app.AlertDialog.Builder(this)
                                .setTitle("تحديد حدود القطعة الزراعية")
                                .setMessage("تم حفظ المزرعة. هل تريد الآن تحديد حدود القطعة على الخريطة أو تسجيلها أثناء المشي حولها؟")
                                .setPositiveButton("تحديد الحدود الآن", (dialog, which) -> {
                                    Intent boundaryIntent = new Intent(
                                            this, PlotBoundaryActivity.class);
                                    boundaryIntent.putExtra(
                                            PlotBoundaryActivity.EXTRA_FARM_ID, savedFarmId);
                                    startActivity(boundaryIntent);
                                    finish();
                                })
                                .setNegativeButton("لاحقاً", (dialog, which) -> finish())
                                .setOnCancelListener(dialog -> finish())
                                .show();
                    });
                } catch (Exception exception) {
                    mainHandler.post(() -> {
                        if (activityDestroyed || isFinishing() || isDestroyed()) return;
                        saving = false;
                        nextButton.setEnabled(true);
                        nextButton.setText(updating ? "احفظ التعديلات" : "احفظ المزرعة");
                        errorText.setText("تعذر حفظ المزرعة. تحقق من البيانات وحاول مرة أخرى.");
                    });
                }
            });
        } catch (IllegalArgumentException exception) {
            saving = false;
            nextButton.setEnabled(true);
            errorText.setText(exception.getMessage());
        } catch (Exception exception) {
            saving = false;
            nextButton.setEnabled(true);
            nextButton.setText(editingFarm == null ? "احفظ المزرعة" : "احفظ التعديلات");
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

    @Override
    protected void onResume() {
        super.onResume();
        if (pendingLocationSettingsReturn) {
            pendingLocationSettingsReturn = false;
            if (locationStatus != null && latitude == null) {
                locationStatus.setText(
                        "لم نستخدم موقع الهاتف. اضغط «أنا داخل المزرعة الآن» إذا كنت داخلها، أو حدد الموقع لاحقاً.");
            }
        }
        if (resumeLocationOnForeground) {
            resumeLocationOnForeground = false;
            if (step == 2 && hasAnyLocationPermission()) {
                // Resume only a GPS capture that the farmer explicitly started.
                mainHandler.post(this::acquireFarmLocation);
            }
        }
    }

    private boolean hasAnyLocationPermission() {
        return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED
                || checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
    }

    @Override
    protected void onPause() {
        if (pendingLocationListener != null) {
            resumeLocationOnForeground = true;
            removePendingLocationUpdate();
        }
        super.onPause();
    }

    private void acquireFarmLocation() {
        removePendingLocationUpdate();
        LocationManager manager = (LocationManager) getSystemService(Context.LOCATION_SERVICE);
        if (manager == null) {
            locationStatus.setText("خدمة تحديد الموقع غير متاحة على هذا الجهاز. يمكنك المتابعة دون موقع.");
            return;
        }

        boolean fine = checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
        String[] providers = fine
                ? new String[]{LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER}
                : new String[]{LocationManager.NETWORK_PROVIDER};

        Location bestLastKnown = null;
        List<String> enabledProviders = new ArrayList<>();
        try {
            for (String provider : providers) {
                if (!manager.isProviderEnabled(provider)) continue;
                enabledProviders.add(provider);
                try {
                    Location candidate = manager.getLastKnownLocation(provider);
                    if (isAcceptableLocation(candidate, 120000L)
                            && (bestLastKnown == null
                            || candidate.getAccuracy() < bestLastKnown.getAccuracy())) {
                        bestLastKnown = candidate;
                    }
                } catch (SecurityException ignored) {
                    // A provider may require finer permission than the user granted.
                }
            }
        } catch (SecurityException exception) {
            locationStatus.setText("تحقق من إذن الموقع في إعدادات التطبيق.");
            return;
        }

        if (bestLastKnown != null) {
            acceptLocation(bestLastKnown);
            return;
        }
        if (enabledProviders.isEmpty()) {
            locationStatus.setText("خدمة الموقع في الهاتف مغلقة. فعّل GPS ثم اضغط «حدّد موقعي»، أو تابع دون موقع.");
            return;
        }

        locationStatus.setText("جارٍ البحث عن موقع حديث... أبقِ التطبيق مفتوحاً داخل المزرعة.");
        pendingLocationListener = new LocationListener() {
            @Override
            public void onLocationChanged(Location location) {
                if (isAcceptableLocation(location, 120000L)) {
                    acceptLocation(location);
                    removePendingLocationUpdate();
                } else if (location != null) {
                    locationStatus.setText("وصلت قراءة بدقة " + Math.round(location.getAccuracy())
                            + " متر. ننتظر قراءة أفضل قبل اعتماد موقع المزرعة.");
                }
            }
            @Override public void onProviderDisabled(String name) {
                locationStatus.setText("تم إيقاف مزود الموقع. فعّل خدمة الموقع أو تابع دونها.");
            }
            @Override public void onProviderEnabled(String name) { }
            @Override public void onStatusChanged(String name, int status, Bundle extras) { }
        };

        boolean listening = false;
        for (String provider : enabledProviders) {
            try {
                manager.requestLocationUpdates(provider, 1000L, 0f,
                        pendingLocationListener, Looper.getMainLooper());
                listening = true;
            } catch (SecurityException | IllegalArgumentException ignored) {
                // Continue with another enabled provider (e.g. network when GPS is unavailable).
            }
        }
        if (!listening) {
            removePendingLocationUpdate();
            locationStatus.setText("تعذر بدء قراءة الموقع. تحقق من الأذونات وإعدادات الموقع أو تابع دون GPS.");
            return;
        }

        locationTimeout = () -> {
            removePendingLocationUpdate();
            locationStatus.setText("لم تصل قراءة موقع موثوقة خلال 30 ثانية. انتقل إلى مكان مفتوح وحاول مجدداً، أو أكمل دون موقع.");
        };
        mainHandler.postDelayed(locationTimeout, 30000L);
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

    }

    static boolean isAcceptableLocation(Location location, long maximumAgeMillis) {
        return isAcceptableLocation(location, maximumAgeMillis, Build.VERSION.SDK_INT);
    }

    static boolean isAcceptableLocation(
            Location location, long maximumAgeMillis, int sdkInt
    ) {
        if (location == null || !isFinite(location.getLatitude())
                || !isFinite(location.getLongitude())
                || location.getLatitude() < -90.0 || location.getLatitude() > 90.0
                || location.getLongitude() < -180.0 || location.getLongitude() > 180.0
                || !(sdkInt >= Build.VERSION_CODES.O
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

    static boolean hasLocationPermissionGrantResult(int[] grantResults) {
        if (grantResults == null) return false;
        for (int result : grantResults) {
            if (result == PackageManager.PERMISSION_GRANTED) return true;
        }
        return false;
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_LOCATION) {
            boolean granted = hasAnyLocationPermission()
                    || hasLocationPermissionGrantResult(grantResults);
            if (granted) {
                acquireFarmLocation();
            } else {
                locationStatus.setText("لم تمنح إذن الموقع. يمكنك المتابعة دون تحديده.");
            }
        }
    }

    private void speakCurrentStepIfNeeded() {
        if (!speechEnabled || !speechReady || textToSpeech == null
                || lastSpokenStep == step || isFinishing() || isDestroyed()) {
            return;
        }
        String prompt;
        if (step == 0) {
            prompt = "الخطوة الأولى. اكتب اسم المزرعة ومساحتها التقريبية.";
        } else if (step == 1) {
            prompt = "الخطوة الثانية. اختر المحصول ومصدر المياه وطريقة الري.";
        } else {
            prompt = "الخطوة الثالثة. حدد موقع المزرعة أو تخط هذه الخطوة.";
        }
        lastSpokenStep = step;
        textToSpeech.speak(prompt, TextToSpeech.QUEUE_FLUSH, null,
                "rootpulse-step-" + step);
    }

    private void updateSpeechToggle() {
        if (speechToggle != null) {
            speechToggle.setText(speechEnabled
                    ? "🔊 الشرح الصوتي التلقائي: يعمل"
                    : "🔇 الشرح الصوتي التلقائي: متوقف");
            speechToggle.setContentDescription(speechToggle.getText());
        }
    }

    private void speak(String message) {
        if (message == null || message.trim().isEmpty()) return;
        if (speechReady && textToSpeech != null) {
            textToSpeech.speak(message, TextToSpeech.QUEUE_FLUSH, null, "rootpulse-guide");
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
