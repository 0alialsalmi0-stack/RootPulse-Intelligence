package com.rootpulse.intelligence;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.location.Location;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.Spinner;
import android.widget.TextView;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.android.controller.ActivityController;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.models.FarmProfile;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.assertFalse;

/**
 * UI smoke tests for the farmer-facing onboarding entry step.
 */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class GuidedFarmSetupActivityTest {

    @Test
    public void automaticVoiceGuidanceCanBeMutedAndReenabled() {
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class)
                        .setup()
                        .get();

        Button voice = findButton(activity.getWindow().getDecorView(),
                "🔊 الشرح الصوتي التلقائي: يعمل");
        assertNotNull(voice);
        voice.performClick();
        assertNotNull(findButton(activity.getWindow().getDecorView(),
                "🔇 الشرح الصوتي التلقائي: متوقف"));
        findButton(activity.getWindow().getDecorView(),
                "🔇 الشرح الصوتي التلقائي: متوقف").performClick();
        assertNotNull(findButton(activity.getWindow().getDecorView(),
                "🔊 الشرح الصوتي التلقائي: يعمل"));
    }

    @Test
    public void rendersArabicFirstOnboardingAndThreeStepProgress() {
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class)
                        .setup()
                        .get();

        TextView title = findText(activity.getWindow().getDecorView(), "نبض الجذور");
        assertNotNull(title);
        assertNotNull(findText(activity.getWindow().getDecorView(), "الخطوة 1 من 3"));
        assertEquals(
                View.LAYOUT_DIRECTION_RTL,
                ((View) title.getParent()).getLayoutDirection()
        );
    }

    @Test
    public void preventsMovingForwardWithoutFarmNameAndArea() {
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class)
                        .setup()
                        .get();

        Button next = findButton(activity.getWindow().getDecorView(), "التالي");
        assertNotNull(next);
        next.performClick();

        TextView error = findTextContaining(
                activity.getWindow().getDecorView(),
                "أدخل اسم المزرعة"
        );
        assertNotNull(error);
        assertTrue(error.getText().toString().contains("من فضلك"));
        assertNotNull(findText(activity.getWindow().getDecorView(), "الخطوة 1 من 3"));
    }

    private static Button findButton(View root, String label) {
        if (root instanceof Button
                && label.contentEquals(((Button) root).getText())) {
            return (Button) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Button result = findButton(group.getChildAt(i), label);
                if (result != null) {
                    return result;
                }
            }
        }
        return null;
    }

    private static TextView findText(View root, String label) {
        if (root instanceof TextView
                && label.contentEquals(((TextView) root).getText())) {
            return (TextView) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView result = findText(group.getChildAt(i), label);
                if (result != null) {
                    return result;
                }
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
                if (result != null) {
                    return result;
                }
            }
        }
        return null;
    }
 
    @Test
    public void editsExistingFarmWithoutCreatingDuplicateAndPreservesIdentity() {
        FarmRepository seedRepository = new FarmRepository(RuntimeEnvironment.getApplication());
        FarmProfile original = FarmProfile.create(
                "Original farm", null, null, 2.0, "TOMATO",
                "Roma", "2026-03-10", "", null, null, "", "",
                "WELL", null, null, FarmProfile.LOCATION_UNKNOWN
        );
        seedRepository.insert(original);
        seedRepository.close();

        Intent intent = new Intent(RuntimeEnvironment.getApplication(),
                GuidedFarmSetupActivity.class);
        intent.putExtra(GuidedFarmSetupActivity.EXTRA_FARM_ID, original.getFarmId());
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class, intent)
                        .setup()
                        .get();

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

        FarmRepository verifyRepository =
                new FarmRepository(RuntimeEnvironment.getApplication());
        try {
            assertEquals(1, verifyRepository.getAll().size());
            FarmProfile updated = verifyRepository.getById(original.getFarmId());
            assertNotNull(updated);
            assertEquals("Updated farm", updated.getName());
            assertEquals(original.getFarmId(), updated.getFarmId());
            assertEquals(original.getCreatedAtEpochMillis(),
                    updated.getCreatedAtEpochMillis());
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

    private static EditText findEditTextByHint(View root, String hint) {
        if (root instanceof EditText
                && hint.contentEquals(((EditText) root).getHint())) {
            return (EditText) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                EditText result = findEditTextByHint(group.getChildAt(i), hint);
                if (result != null) {
                    return result;
                }
            }
        }
        return null;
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
    @Config(sdk = 23)
    public void validatesLocationFixOnMinimumSupportedAndroidApi() {
        Location valid = new Location("network");
        valid.setLatitude(15.3);
        valid.setLongitude(49.1);
        valid.setAccuracy(100f);
        valid.setTime(System.currentTimeMillis());
        assertTrue(GuidedFarmSetupActivity.isAcceptableLocation(valid, 300000L));
    }

    @Test
    public void normalizesArabicNumeralsAndDecimalSeparatorsForOperationDepth() {
        assertEquals("12.5", MainActivity.normalizeNumericInput("١٢٫٥"));
        assertEquals("12.5", MainActivity.normalizeNumericInput("۱۲,۵"));
        assertEquals("1234", MainActivity.normalizeNumericInput("١٬٢٣٤"));
    }

    @Test
    public void savesSimpleFarmChoicesWithoutScientificInputsOrManualCoordinates() {
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class)
                        .setup()
                        .get();

        findEditTextByHint(activity.getWindow().getDecorView(),
                "مثال: مزرعة الوادي").setText("Simple farm");
        findEditTextByHint(activity.getWindow().getDecorView(),
                "مثال: 1.5").setText("1.25");
        findButton(activity.getWindow().getDecorView(), "التالي").performClick();

        findSpinnerAt(activity.getWindow().getDecorView(), 0).setSelection(1);
        findSpinnerAt(activity.getWindow().getDecorView(), 1).setSelection(1);
        findSpinnerAt(activity.getWindow().getDecorView(), 2).setSelection(1);
        findButton(activity.getWindow().getDecorView(), "التالي").performClick();

        assertNotNull(findButton(activity.getWindow().getDecorView(),
                "📍 حدّد موقعي داخل المزرعة"));
        assertNotNull(findButton(activity.getWindow().getDecorView(),
                "تخطي / مسح الموقع"));
        assertTrue(findTextContaining(activity.getWindow().getDecorView(),
                "لا يرسم حدود الحقل") != null);
        assertTrue(findTextContaining(activity.getWindow().getDecorView(),
                "FC") == null);
        assertTrue(findTextContaining(activity.getWindow().getDecorView(),
                "WP") == null);
        assertTrue(findEditTextByHint(activity.getWindow().getDecorView(),
                "مثال: 15.3694") == null);

        findButton(activity.getWindow().getDecorView(), "احفظ المزرعة").performClick();

        FarmRepository verifyRepository =
                new FarmRepository(RuntimeEnvironment.getApplication());
        try {
            assertEquals(1, verifyRepository.getAll().size());
            FarmProfile saved = verifyRepository.getAll().get(0);
            assertEquals("Simple farm", saved.getName());
            assertEquals(FarmProfile.LOCATION_UNKNOWN, saved.getLocationSource());
            assertEquals("WELL", saved.getWaterSource());
            assertEquals("DRIP", saved.getIrrigationMethod());
            assertEquals("", saved.getSoilParameterSource());
            assertEquals(null, saved.getFieldCapacity());
            assertEquals(null, saved.getWiltingPoint());
        } finally {
            verifyRepository.close();
        }
    }

    private static Spinner findSpinner(View root) {
        if (root instanceof Spinner) {
            return (Spinner) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Spinner result = findSpinner(group.getChildAt(i));
                if (result != null) {
                    return result;
                }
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

    @Test
    public void canSkipLocationAndStillCreateOfflineFarm() {
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class)
                        .setup()
                        .get();

        findEditTextByHint(activity.getWindow().getDecorView(),
                "مثال: مزرعة الوادي").setText("No location farm");
        findEditTextByHint(activity.getWindow().getDecorView(),
                "مثال: 1.5").setText("1.0");
        findButton(activity.getWindow().getDecorView(), "التالي").performClick();
        findSpinnerAt(activity.getWindow().getDecorView(), 0).setSelection(1);
        findButton(activity.getWindow().getDecorView(), "التالي").performClick();
        findButton(activity.getWindow().getDecorView(), "تخطي / مسح الموقع").performClick();
        findButton(activity.getWindow().getDecorView(), "احفظ المزرعة").performClick();

        FarmRepository verifyRepository =
                new FarmRepository(RuntimeEnvironment.getApplication());
        try {
            assertEquals(1, verifyRepository.getAll().size());
            assertEquals(FarmProfile.LOCATION_UNKNOWN,
                    verifyRepository.getAll().get(0).getLocationSource());
        } finally {
            verifyRepository.close();
        }
    }

    @Test
    public void preservesGuidedFormValuesAndSelectionsAcrossActivityRecreation() {
        ActivityController<GuidedFarmSetupActivity> controller =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class).setup();
        GuidedFarmSetupActivity activity = controller.get();

        findEditTextByHint(activity.getWindow().getDecorView(),
                "مثال: مزرعة الوادي").setText("Lifecycle farm");
        findEditTextByHint(activity.getWindow().getDecorView(),
                "مثال: 1.5").setText("1.5");
        findButton(activity.getWindow().getDecorView(), "التالي").performClick();
        findSpinnerAt(activity.getWindow().getDecorView(), 0).setSelection(1);
        findSpinnerAt(activity.getWindow().getDecorView(), 1).setSelection(1);
        findSpinnerAt(activity.getWindow().getDecorView(), 2).setSelection(1);
        findButton(activity.getWindow().getDecorView(), "التالي").performClick();

        controller.recreate();
        GuidedFarmSetupActivity restored = controller.get();

        assertNotNull(findText(restored.getWindow().getDecorView(), "الخطوة 3 من 3"));
        assertEquals("Lifecycle farm",
                findEditTextByHint(restored.getWindow().getDecorView(),
                        "مثال: مزرعة الوادي").getText().toString());
        assertEquals(1, findSpinnerAt(restored.getWindow().getDecorView(), 1)
                .getSelectedItemPosition());
        assertEquals(1, findSpinnerAt(restored.getWindow().getDecorView(), 2)
                .getSelectedItemPosition());
    }

    @Test
    public void permissionDenialLeavesManualAndNoLocationPathsAvailable() {
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class)
                        .setup()
                        .get();

        activity.onRequestPermissionsResult(
                741,
                new String[]{
                        Manifest.permission.ACCESS_FINE_LOCATION,
                        Manifest.permission.ACCESS_COARSE_LOCATION
                },
                new int[]{
                        PackageManager.PERMISSION_DENIED,
                        PackageManager.PERMISSION_DENIED
                }
        );

        assertNotNull(findTextContaining(activity.getWindow().getDecorView(),
                "لم تمنح إذن الموقع. يمكنك المتابعة دون تحديده."));
        assertNotNull(findButton(activity.getWindow().getDecorView(),
                "تخطي / مسح الموقع"));
        assertTrue(findEditTextByHint(activity.getWindow().getDecorView(),
                "مثال: 15.3694") == null);
    }

    @Test
    public void preservesLegacyCropCodeWhenItIsMissingFromCurrentCatalog() {
        FarmRepository seedRepository =
                new FarmRepository(RuntimeEnvironment.getApplication());
        FarmProfile original = FarmProfile.create(
                "Legacy crop farm", null, null, 1.0, "LEGACY_UNLISTED_CROP",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        seedRepository.insert(original);
        seedRepository.close();

        Intent intent = new Intent(RuntimeEnvironment.getApplication(),
                GuidedFarmSetupActivity.class);
        intent.putExtra(GuidedFarmSetupActivity.EXTRA_FARM_ID, original.getFarmId());
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class, intent)
                        .setup()
                        .get();

        assertTrue(findSpinner(activity.getWindow().getDecorView())
                .getSelectedItem().toString().contains("LEGACY_UNLISTED_CROP"));
        findButton(activity.getWindow().getDecorView(), "التالي").performClick();
        findButton(activity.getWindow().getDecorView(), "التالي").performClick();
        findButton(activity.getWindow().getDecorView(), "احفظ التعديلات").performClick();

        FarmRepository verifyRepository =
                new FarmRepository(RuntimeEnvironment.getApplication());
        try {
            FarmProfile saved = verifyRepository.getById(original.getFarmId());
            assertNotNull(saved);
            assertEquals("LEGACY_UNLISTED_CROP", saved.getCropCode());
        } finally {
            verifyRepository.close();
        }
    }
}
