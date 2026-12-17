package com.rootpulse.intelligence;

import android.widget.Spinner;
import android.view.View;
import android.view.ViewGroup;

import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.concurrent.atomic.AtomicBoolean;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class AgriculturalCalendarActivityTest {

    @Test
    public void requiresEcologicalZoneAndLoadsBothSourcedCalendars() throws InterruptedException {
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

            waitForCropCalendar(scenario, "Inland Hadhramaut calendar did not load");
            scenario.onActivity(activity ->
                    findSpinner(activity.getWindow().getDecorView(), 0).setSelection(2));
            waitForCropCalendar(scenario, "Coastal Hadhramaut calendar did not load");
        }
    }

    private static void waitForCropCalendar(
            ActivityScenario<AgriculturalCalendarActivity> scenario,
            String failureMessage
    ) throws InterruptedException {
        long deadline = System.currentTimeMillis() + 5000L;
        while (System.currentTimeMillis() < deadline) {
            AtomicBoolean ready = new AtomicBoolean(false);
            scenario.onActivity(activity -> {
                Spinner crop = findSpinner(activity.getWindow().getDecorView(), 1);
                ready.set(crop.isEnabled() && crop.getCount() >= 20);
            });
            if (ready.get()) return;
            Thread.sleep(50L);
        }
        fail(failureMessage);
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
