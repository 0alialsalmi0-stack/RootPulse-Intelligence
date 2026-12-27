package com.rootpulse.intelligence;

import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.Manifest;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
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

import java.util.concurrent.atomic.AtomicBoolean;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class PlotBoundaryActivityTest {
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
    public void loadsFarmBeforeCreatingBoundaryEditorAndSaveControl() throws Exception {
        FarmProfile farm = FarmProfile.create(
                "Boundary loading farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        FarmRepository seed = new FarmRepository(context);
        try {
            seed.insert(farm);
        } finally {
            seed.close();
        }

        Intent intent = new Intent(context, PlotBoundaryActivity.class);
        intent.putExtra(PlotBoundaryActivity.EXTRA_FARM_ID, farm.getFarmId());
        try (ActivityScenario<PlotBoundaryActivity> scenario =
                     ActivityScenario.launch(intent)) {
            awaitText(scenario, "حدود القطعة الزراعية");
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                assertNotNull(findText(root, "حدود القطعة الزراعية"));
                assertNotNull(findButton(root, "حفظ حدود القطعة"));
                Spinner crop = findSpinner(root, "المحصول الخاص بهذه القطعة");
                assertNotNull("Each plot must have its own crop selector.", crop);
                assertTrue("The selector must contain catalog crops.",
                        crop.getAdapter().getCount() > 1);
                assertTrue("The farm crop is the safe initial default.",
                        crop.getSelectedItemPosition() > 0);
                assertEquals(PackageManager.PERMISSION_DENIED,
                        activity.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION));
                assertEquals(PackageManager.PERMISSION_DENIED,
                        activity.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION));
            });
        }
    }

    @Test
    public void resolvesTheSelectedCropForEachPlotInsteadOfForcingFarmCrop() {
        java.util.List<String> cropCodes = java.util.Arrays.asList(
                "", "TOMATO", "MAIZE", "DATE_PALM");
        assertEquals("MAIZE",
                PlotBoundaryActivity.resolveSelectedPlotCropCode(cropCodes, 2));
        try {
            PlotBoundaryActivity.resolveSelectedPlotCropCode(cropCodes, 0);
            fail("The placeholder option must not be accepted as a crop.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("محصول هذه القطعة"));
        }
    }

    @Test
    public void eachPlotCanSelectACropIndependentFromItsParentFarm() throws Exception {
        FarmProfile farm = FarmProfile.create(
                "Mixed crop farm", null, null, null, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        FarmRepository seed = new FarmRepository(context);
        try {
            seed.insert(farm);
        } finally {
            seed.close();
        }

        Intent intent = new Intent(context, PlotBoundaryActivity.class);
        intent.putExtra(PlotBoundaryActivity.EXTRA_FARM_ID, farm.getFarmId());
        try (ActivityScenario<PlotBoundaryActivity> scenario =
                     ActivityScenario.launch(intent)) {
            awaitText(scenario, "حدود القطعة الزراعية");
            scenario.onActivity(activity -> {
                Spinner crop = findSpinner(
                        activity.getWindow().getDecorView(),
                        "المحصول الخاص بهذه القطعة");
                assertNotNull(crop);
                assertTrue(crop.getAdapter().getCount() > 2);
                int parentDefault = crop.getSelectedItemPosition();
                assertTrue(parentDefault > 0);

                int differentCropPosition = parentDefault == 1 ? 2 : 1;
                crop.setSelection(differentCropPosition);
                assertEquals(differentCropPosition, crop.getSelectedItemPosition());

                java.util.List<String> codes = java.util.Arrays.asList(
                        "", "TOMATO", "MAIZE", "DATE_PALM");
                assertEquals("MAIZE",
                        PlotBoundaryActivity.resolveSelectedPlotCropCode(codes, 2));
                try {
                    PlotBoundaryActivity.resolveSelectedPlotCropCode(codes, 0);
                    fail("The prompt option cannot be saved as a crop.");
                } catch (IllegalArgumentException expected) {
                    assertTrue(expected.getMessage().contains("محصول هذه القطعة"));
                }
            });
        }
    }

    private void awaitText(
            ActivityScenario<PlotBoundaryActivity> scenario,
            String expected
    ) throws Exception {
        AtomicBoolean visible = new AtomicBoolean(false);
        long deadline = System.currentTimeMillis() + 10000L;
        while (!visible.get() && System.currentTimeMillis() < deadline) {
            scenario.onActivity(activity -> visible.set(
                    findText(activity.getWindow().getDecorView(), expected) != null));
            if (!visible.get()) Thread.sleep(40L);
        }
        assertTrue("Timed out waiting for boundary editor: " + expected, visible.get());
    }

    private static Spinner findSpinner(View root, String contentDescription) {
        if (root instanceof Spinner
                && contentDescription.contentEquals(root.getContentDescription())) {
            return (Spinner) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Spinner found = findSpinner(group.getChildAt(i), contentDescription);
                if (found != null) return found;
            }
        }
        return null;
    }

    private static TextView findText(View root, String expected) {
        if (root instanceof TextView
                && expected.contentEquals(((TextView) root).getText())) {
            return (TextView) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView found = findText(group.getChildAt(i), expected);
                if (found != null) return found;
            }
        }
        return null;
    }

    private static Button findButton(View root, String expected) {
        if (root instanceof Button
                && expected.contentEquals(((Button) root).getText())) {
            return (Button) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Button found = findButton(group.getChildAt(i), expected);
                if (found != null) return found;
            }
        }
        return null;
    }
}
