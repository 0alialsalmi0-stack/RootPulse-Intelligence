package com.rootpulse.intelligence;

import android.Manifest;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.location.Location;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.Spinner;
import android.widget.TextView;

import androidx.test.core.app.ActivityScenario;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;
import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.models.FarmProfile;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import static org.junit.Assert.*;

import java.util.concurrent.atomic.AtomicBoolean;

@RunWith(AndroidJUnit4.class)
public class GuidedFarmSetupActivityTest {
    private Context context;

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @After
    public void tearDown() {
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @Test
    public void automaticVoiceGuidanceIsOffByDefaultAndCanBeEnabledExplicitly() {
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(GuidedFarmSetupActivity.class)) {
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                Button voice = findButton(root, "🔇 الشرح الصوتي التلقائي: متوقف");
                assertNotNull(voice);
                assertNotNull(findButton(root, "🔊 استمع إلى الشرح"));

                voice.performClick();
                Button enabled = findButton(root, "🔊 الشرح الصوتي التلقائي: يعمل");
                assertNotNull(enabled);
                enabled.performClick();

                assertNotNull(findButton(root, "🔇 الشرح الصوتي التلقائي: متوقف"));
            });
        }
    }

    @Test
    public void rendersArabicFirstOnboardingAndThreeStepProgress() {
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(GuidedFarmSetupActivity.class)) {
            scenario.onActivity(activity -> {
                TextView title = findText(activity.getWindow().getDecorView(), "نبض الجذور");
                assertNotNull(title);
                assertNotNull(findText(activity.getWindow().getDecorView(), "الخطوة 1 من 3"));
                assertEquals(View.LAYOUT_DIRECTION_RTL,
                        ((View) title.getParent()).getLayoutDirection());
            });
        }
    }

    @Test
    public void farmNameIsOptionalAndDoesNotBlockMovingToCropSelection() {
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(GuidedFarmSetupActivity.class)) {
            scenario.onActivity(activity -> {
                Button next = findButton(activity.getWindow().getDecorView(), "التالي");
                assertNotNull(next);
                next.performClick();
                assertNotNull(findText(activity.getWindow().getDecorView(), "الخطوة 2 من 3"));
                assertNull(findTextContaining(activity.getWindow().getDecorView(),
                        "أدخل اسم المزرعة"));
            });
        }
    }

    @Test
    public void createsFarmWithoutNameUsingReadableDefaultAndUnknownArea() throws Exception {
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(GuidedFarmSetupActivity.class)) {
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                findButton(root, "التالي").performClick();
                findSpinnerAt(root, 0).setSelection(1);
                findButton(root, "التالي").performClick();
                findButton(root, "سأحدد موقعها لاحقاً").performClick();
                findButton(root, "احفظ المزرعة").performClick();
            });
        }
        awaitFarmCount(1);
        FarmRepository verifyRepository = new FarmRepository(context);
        try {
            FarmProfile saved = verifyRepository.getAll().get(0);
            assertEquals("مزرعة جديدة", saved.getName());
            assertNull(saved.getAreaHectares());
            assertEquals(FarmProfile.LOCATION_UNKNOWN, saved.getLocationSource());
        } finally {
            verifyRepository.close();
        }
    }

    @Test
    public void editsExistingFarmWithoutCreatingDuplicateAndPreservesIdentity() throws Exception {
        FarmRepository seedRepository = new FarmRepository(context);
        FarmProfile original = FarmProfile.create(
                "Original farm", null, null, 2.0, "TOMATO",
                "Roma", "2026-03-10", "", null, null, "", "",
                "WELL", null, null, FarmProfile.LOCATION_UNKNOWN
        );
        seedRepository.insert(original);
        seedRepository.close();

        Intent intent = new Intent(context, GuidedFarmSetupActivity.class);
        intent.putExtra(GuidedFarmSetupActivity.EXTRA_FARM_ID, original.getFarmId());
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(intent)) {
            awaitText(scenario, "تعديل بيانات المزرعة");
            scenario.onActivity(activity -> {
                assertNotNull(findText(activity.getWindow().getDecorView(),
                        "تعديل بيانات المزرعة"));
                EditText name = findEditTextByHint(activity.getWindow().getDecorView(),
                        "مثال: مزرعة الوادي");
                assertNotNull(name);
                name.setText("Updated farm");
                findButton(activity.getWindow().getDecorView(), "التالي").performClick();
                findButton(activity.getWindow().getDecorView(), "التالي").performClick();
                Button save = findButton(activity.getWindow().getDecorView(), "احفظ التعديلات");
                assertNotNull(save);
                save.performClick();
            });
        }

        awaitFarmName(original.getFarmId(), "Updated farm");
        FarmRepository verifyRepository = new FarmRepository(context);
        try {
            assertEquals(1, verifyRepository.getAll().size());
            FarmProfile updated = verifyRepository.getById(original.getFarmId());
            assertNotNull(updated);
            assertEquals("Updated farm", updated.getName());
            assertEquals(original.getFarmId(), updated.getFarmId());
            assertEquals(original.getCreatedAtEpochMillis(), updated.getCreatedAtEpochMillis());
            assertEquals("2026-03-10", updated.getPlantingDateIso());
            assertEquals("WELL", updated.getWaterSource());
        } finally {
            verifyRepository.close();
        }
    }

    @Test
    public void boundaryCentroidCanBecomeFarmWeatherAnchorWithoutChangingIdentity() {
        FarmProfile farm = FarmProfile.create(
                "Boundary-derived farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        FarmProfile located = farm.withLocation(
                15.25, 48.15, FarmProfile.LOCATION_BOUNDARY_CENTROID);

        assertEquals(farm.getFarmId(), located.getFarmId());
        assertEquals(farm.getCreatedAtEpochMillis(), located.getCreatedAtEpochMillis());
        assertEquals(Double.valueOf(15.25), located.getLatitude());
        assertEquals(Double.valueOf(48.15), located.getLongitude());
        assertEquals(FarmProfile.LOCATION_BOUNDARY_CENTROID, located.getLocationSource());
        assertEquals(farm.getCropCode(), located.getCropCode());
        assertEquals(farm.getAreaHectares(), located.getAreaHectares(), 0.0);
    }

    @Test
    public void acceptsOnlyFreshAccurateAndValidLocationFixes() {
        long now = System.currentTimeMillis();
        Location valid = new Location("network");
        valid.setLatitude(15.3);
        valid.setLongitude(49.1);
        valid.setAccuracy(80f);
        valid.setTime(now);
        assertTrue(GuidedFarmSetupActivity.isAcceptableLocation(valid, 300000L));

        Location inaccurate = new Location(valid);
        inaccurate.setAccuracy(1001f);
        assertFalse(GuidedFarmSetupActivity.isAcceptableLocation(inaccurate, 300000L));

        Location stale = new Location(valid);
        stale.setTime(now - 360000L);
        assertFalse(GuidedFarmSetupActivity.isAcceptableLocation(stale, 300000L));

        Location future = new Location(valid);
        future.setTime(now + 60000L);
        assertFalse(GuidedFarmSetupActivity.isAcceptableLocation(future, 300000L));

        Location invalidLatitude = new Location(valid);
        invalidLatitude.setLatitude(91.0);
        assertFalse(GuidedFarmSetupActivity.isAcceptableLocation(invalidLatitude, 300000L));

        Location withoutAccuracy = new Location("network");
        withoutAccuracy.setLatitude(15.3);
        withoutAccuracy.setLongitude(49.1);
        withoutAccuracy.setTime(now);
        assertFalse(GuidedFarmSetupActivity.isAcceptableLocation(withoutAccuracy, 300000L));
    }

    @Test
    public void validatesLocationFixOnMinimumSupportedAndroidApi() {
        Location valid = new Location("network");
        valid.setLatitude(15.3);
        valid.setLongitude(49.1);
        valid.setAccuracy(100f);
        valid.setTime(System.currentTimeMillis());
        assertTrue(GuidedFarmSetupActivity.isAcceptableLocation(valid, 300000L, 23));
    }

    @Test
    public void normalizesArabicNumeralsAndDecimalSeparatorsForOperationDepth() {
        assertEquals("12.5", MainActivity.normalizeNumericInput("١٢٫٥"));
        assertEquals("12.5", MainActivity.normalizeNumericInput("۱۲,۵"));
        assertEquals("1234", MainActivity.normalizeNumericInput("١٬٢٣٤"));
    }

    @Test
    public void savesSimpleFarmChoicesWithoutScientificInputsOrManualCoordinates() throws Exception {
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(GuidedFarmSetupActivity.class)) {
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                findEditTextByHint(root, "مثال: مزرعة الوادي").setText("Simple farm");
                                findButton(root, "التالي").performClick();

                findSpinnerAt(root, 0).setSelection(1);
                findSpinnerAt(root, 1).setSelection(1);
                findSpinnerAt(root, 2).setSelection(1);
                assertNotNull(findButton(root, "تاريخ الزراعة (اختياري)"));
                findButton(root, "التالي").performClick();

                assertNull(findEditTextByHint(root, "مثال: 1.5"));
                assertNotNull(findButton(root, "📍 أنا داخل المزرعة الآن"));
                assertNotNull(findButton(root, "سأحدد موقعها لاحقاً"));
                assertTrue(findTextContaining(root, "ولا يرسم حدود الأرض") != null);
                assertNull(findTextContaining(root, "FC"));
                assertNull(findTextContaining(root, "WP"));
                assertNull(findEditTextByHint(root, "مثال: 15.3694"));

                // The test is explicitly verifying the no-location path.
                findButton(root, "سأحدد موقعها لاحقاً").performClick();
                findButton(root, "احفظ المزرعة").performClick();
            });
        }

        awaitFarmCount(1);
        FarmRepository verifyRepository = new FarmRepository(context);
        try {
            assertEquals(1, verifyRepository.getAll().size());
            FarmProfile saved = verifyRepository.getAll().get(0);
            assertEquals("Simple farm", saved.getName());
            assertNull("Farm area must remain unknown until a plot polygon is saved.",
                    saved.getAreaHectares());
            assertEquals("", saved.getPlantingDateIso());
            assertEquals(FarmProfile.LOCATION_UNKNOWN, saved.getLocationSource());
            assertEquals("WELL", saved.getWaterSource());
            assertEquals("DRIP", saved.getIrrigationMethod());
            assertEquals("", saved.getSoilParameterSource());
            assertNull(saved.getFieldCapacity());
            assertNull(saved.getWiltingPoint());
        } finally {
            verifyRepository.close();
        }
    }

    @Test
    public void doesNotRequestLocationPermissionUntilFarmerExplicitlyChoosesFarmGps() {
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(GuidedFarmSetupActivity.class)) {
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                findEditTextByHint(root, "مثال: مزرعة الوادي").setText("Remote farm");
                                findButton(root, "التالي").performClick();
                findSpinnerAt(root, 0).setSelection(1);
                findButton(root, "التالي").performClick();

                assertNotNull(findButton(root, "📍 أنا داخل المزرعة الآن"));
                assertNotNull(findButton(root, "سأحدد موقعها لاحقاً"));
                assertEquals(PackageManager.PERMISSION_DENIED,
                        activity.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION));
                assertEquals(PackageManager.PERMISSION_DENIED,
                        activity.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION));

                // Opening the GPS option must show a confirmation first; it must
                // not request Android permission before the farmer confirms.
                findButton(root, "📍 أنا داخل المزرعة الآن").performClick();
                assertEquals(PackageManager.PERMISSION_DENIED,
                        activity.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION));
                assertEquals(PackageManager.PERMISSION_DENIED,
                        activity.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION));
            });
        }
    }

    @Test
    public void canSkipLocationAndStillCreateOfflineFarm() throws Exception {
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(GuidedFarmSetupActivity.class)) {
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                findEditTextByHint(root, "مثال: مزرعة الوادي").setText("No location farm");
                findEditTextByHint(root, "مثال: 1.5").setText("1.0");
                findButton(root, "التالي").performClick();
                findSpinnerAt(root, 0).setSelection(1);
                findButton(root, "التالي").performClick();
                findButton(root, "سأحدد موقعها لاحقاً").performClick();
                findButton(root, "احفظ المزرعة").performClick();
            });
        }

        awaitFarmCount(1);
        FarmRepository verifyRepository = new FarmRepository(context);
        try {
            assertEquals(1, verifyRepository.getAll().size());
            assertEquals(FarmProfile.LOCATION_UNKNOWN,
                    verifyRepository.getAll().get(0).getLocationSource());
            assertNull(verifyRepository.getAll().get(0).getAreaHectares());
        } finally {
            verifyRepository.close();
        }
    }

    @Test
    public void preservesGuidedFormValuesAndSelectionsAcrossActivityRecreation() {
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(GuidedFarmSetupActivity.class)) {
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                findEditTextByHint(root, "مثال: مزرعة الوادي").setText("Lifecycle farm");
                                findButton(root, "التالي").performClick();
                findSpinnerAt(root, 0).setSelection(1);
                findSpinnerAt(root, 1).setSelection(1);
                findSpinnerAt(root, 2).setSelection(1);
                findButton(root, "التالي").performClick();
            });

            scenario.recreate();
            scenario.onActivity(restored -> {
                View root = restored.getWindow().getDecorView();
                assertNotNull(findText(root, "الخطوة 3 من 3"));
                assertEquals("Lifecycle farm",
                        findEditTextByHint(root, "مثال: مزرعة الوادي").getText().toString());
                assertNull(findEditTextByHint(root, "مثال: 1.5"));
                assertEquals(1, findSpinnerAt(root, 1).getSelectedItemPosition());
                assertEquals(1, findSpinnerAt(root, 2).getSelectedItemPosition());
            });
        }
    }

    @Test
    public void locationPermissionRequiresAtLeastOneGrantedPermission() {
        assertTrue(GuidedFarmSetupActivity.hasLocationPermissionGrantResult(
                new int[]{PackageManager.PERMISSION_GRANTED, PackageManager.PERMISSION_DENIED}));
        assertFalse(GuidedFarmSetupActivity.hasLocationPermissionGrantResult(
                new int[]{PackageManager.PERMISSION_DENIED, PackageManager.PERMISSION_DENIED}));
        assertFalse(GuidedFarmSetupActivity.hasLocationPermissionGrantResult(new int[0]));
        assertFalse(GuidedFarmSetupActivity.hasLocationPermissionGrantResult(null));
    }

    @Test
    public void preservesLegacyCropCodeWhenItIsMissingFromCurrentCatalog() throws Exception {
        FarmRepository seedRepository = new FarmRepository(context);
        FarmProfile original = FarmProfile.create(
                "Legacy crop farm", null, null, 1.0, "LEGACY_UNLISTED_CROP",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        seedRepository.insert(original);
        seedRepository.close();

        Intent intent = new Intent(context, GuidedFarmSetupActivity.class);
        intent.putExtra(GuidedFarmSetupActivity.EXTRA_FARM_ID, original.getFarmId());
        try (ActivityScenario<GuidedFarmSetupActivity> scenario =
                     ActivityScenario.launch(intent)) {
            awaitText(scenario, "تعديل بيانات المزرعة");
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                assertTrue(findSpinner(root).getSelectedItem().toString()
                        .contains("LEGACY_UNLISTED_CROP"));
                findEditTextByHint(root, "مثال: مزرعة الوادي")
                        .setText("Legacy crop farm updated");
                findButton(root, "التالي").performClick();
                findButton(root, "التالي").performClick();
                findButton(root, "احفظ التعديلات").performClick();
            });
        }

        awaitFarmName(original.getFarmId(), "Legacy crop farm updated");
        FarmRepository verifyRepository = new FarmRepository(context);
        try {
            FarmProfile saved = verifyRepository.getById(original.getFarmId());
            assertNotNull(saved);
            assertEquals("LEGACY_UNLISTED_CROP", saved.getCropCode());
            assertEquals("Legacy crop farm updated", saved.getName());
        } finally {
            verifyRepository.close();
        }
    }

    private void awaitText(
            ActivityScenario<GuidedFarmSetupActivity> scenario,
            String expected
    ) throws Exception {
        AtomicBoolean visible = new AtomicBoolean(false);
        long deadline = System.currentTimeMillis() + 7000L;
        while (!visible.get() && System.currentTimeMillis() < deadline) {
            scenario.onActivity(activity -> visible.set(
                    findText(activity.getWindow().getDecorView(), expected) != null));
            if (!visible.get()) Thread.sleep(40L);
        }
        assertTrue("Timed out waiting for screen text: " + expected, visible.get());
    }

    private void awaitFarmCount(int expected) throws Exception {
        long deadline = System.currentTimeMillis() + 7000L;
        while (System.currentTimeMillis() < deadline) {
            FarmRepository repository = new FarmRepository(context);
            int actual;
            try {
                actual = repository.getAll().size();
            } finally {
                repository.close();
            }
            if (actual == expected) return;
            Thread.sleep(40L);
        }
        fail("Timed out waiting for farm count " + expected);
    }

    private void awaitFarmName(String farmId, String expectedName) throws Exception {
        long deadline = System.currentTimeMillis() + 7000L;
        while (System.currentTimeMillis() < deadline) {
            FarmRepository repository = new FarmRepository(context);
            FarmProfile actual;
            try {
                actual = repository.getById(farmId);
            } finally {
                repository.close();
            }
            if (actual != null && expectedName.equals(actual.getName())) return;
            Thread.sleep(40L);
        }
        fail("Timed out waiting for farm name: " + expectedName);
    }

    private static Button findButton(View root, String label) {
        if (root instanceof Button && label.contentEquals(((Button) root).getText())) {
            return (Button) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Button result = findButton(group.getChildAt(i), label);
                if (result != null) return result;
            }
        }
        return null;
    }

    private static TextView findText(View root, String label) {
        if (root instanceof TextView && label.contentEquals(((TextView) root).getText())) {
            return (TextView) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView result = findText(group.getChildAt(i), label);
                if (result != null) return result;
            }
        }
        return null;
    }

    private static TextView findTextContaining(View root, String fragment) {
        if (root instanceof TextView
                && ((TextView) root).getText().toString().contains(fragment)) {
            return (TextView) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView result = findTextContaining(group.getChildAt(i), fragment);
                if (result != null) return result;
            }
        }
        return null;
    }

    private static EditText findEditTextByHint(View root, String hint) {
        if (root instanceof EditText) {
            CharSequence actualHint = ((EditText) root).getHint();
            if (actualHint != null && hint.contentEquals(actualHint)) {
                return (EditText) root;
            }
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                EditText result = findEditTextByHint(group.getChildAt(i), hint);
                if (result != null) return result;
            }
        }
        return null;
    }

    private static Spinner findSpinner(View root) {
        if (root instanceof Spinner) return (Spinner) root;
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Spinner result = findSpinner(group.getChildAt(i));
                if (result != null) return result;
            }
        }
        return null;
    }

    private static Spinner findSpinnerAt(View root, int targetIndex) {
        java.util.List<Spinner> spinners = new java.util.ArrayList<>();
        collectSpinners(root, spinners);
        return targetIndex >= 0 && targetIndex < spinners.size()
                ? spinners.get(targetIndex) : null;
    }

    private static void collectSpinners(View root, java.util.List<Spinner> out) {
        if (root instanceof Spinner) out.add((Spinner) root);
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                collectSpinners(group.getChildAt(i), out);
            }
        }
    }
}
