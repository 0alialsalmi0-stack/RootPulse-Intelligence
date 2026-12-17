package com.rootpulse.intelligence;

import android.widget.Spinner;
import android.view.View;
import android.view.ViewGroup;

import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.Test;
import org.junit.runner.RunWith;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class AgriculturalCalendarActivityTest {

    @Test
    public void requiresEcologicalZoneAndLoadsBothSourcedCalendars() {
        try (ActivityScenario<AgriculturalCalendarActivity> scenario =
                     ActivityScenario.launch(AgriculturalCalendarActivity.class)) {
            scenario.onActivity(activity -> {
                Spinner zone = findSpinner(activity.getWindow().getDecorView(), 0);
                Spinner crop = findSpinner(activity.getWindow().getDecorView(), 1);
                Spinner month = findSpinner(activity.getWindow().getDecorView(), 2);

                assertEquals(3, zone.getCount());
                assertFalse(crop.isEnabled());
                assertEquals(12, month.getCount());
                zone.setSelection(1);
            });

            InstrumentationRegistry.getInstrumentation().waitForIdleSync();
            scenario.onActivity(activity -> {
                Spinner crop = findSpinner(activity.getWindow().getDecorView(), 1);
                assertTrue("Inland Hadhramaut crop selector should be enabled", crop.isEnabled());
                assertTrue("Inland Hadhramaut calendar should load", crop.getCount() >= 20);
                findSpinner(activity.getWindow().getDecorView(), 0).setSelection(2);
            });

            InstrumentationRegistry.getInstrumentation().waitForIdleSync();
            scenario.onActivity(activity -> {
                Spinner crop = findSpinner(activity.getWindow().getDecorView(), 1);
                assertTrue("Coastal Hadhramaut crop selector should be enabled", crop.isEnabled());
                assertTrue("Coastal Hadhramaut calendar should load", crop.getCount() >= 20);
            });
        }
    }

    private static Spinner findSpinner(View root, int index) {
        java.util.List<Spinner> found = new java.util.ArrayList<>();
        collect(root, found);
        if (found.size() <= index) {
            throw new AssertionError("Missing calendar selector " + index);
        }
        return found.get(index);
    }

    private static void collect(View root, java.util.List<Spinner> found) {
        if (root instanceof Spinner) found.add((Spinner) root);
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                collect(group.getChildAt(i), found);
            }
        }
    }
}
