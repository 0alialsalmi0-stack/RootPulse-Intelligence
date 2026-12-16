package com.rootpulse.intelligence;

import org.junit.Test;
import org.junit.runner.RunWith;

import android.widget.Spinner;
import android.os.Looper;

import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class AgriculturalCalendarActivityTest {

    @Test
    public void requiresEcologicalZoneAndLoadsBothSourcedCalendars() {
        AgriculturalCalendarActivity activity = Robolectric
                .buildActivity(AgriculturalCalendarActivity.class)
                .setup()
                .get();

        Spinner zone = findSpinner(activity.getWindow().getDecorView(), 0);
        Spinner crop = findSpinner(activity.getWindow().getDecorView(), 1);
        Spinner month = findSpinner(activity.getWindow().getDecorView(), 2);

        assertEquals(3, zone.getCount());
        assertFalse(crop.isEnabled());
        assertEquals(12, month.getCount());

        zone.setSelection(1);
        org.robolectric.Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertTrue(crop.isEnabled());
        assertTrue("Inland Hadhramaut calendar should load", crop.getCount() >= 20);

        zone.setSelection(2);
        org.robolectric.Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertTrue(crop.isEnabled());
        assertTrue("Coastal Hadhramaut calendar should load", crop.getCount() >= 20);
    }

    private static Spinner findSpinner(android.view.View root, int index) {
        java.util.List<Spinner> found = new java.util.ArrayList<>();
        collect(root, found);
        if (found.size() <= index) throw new AssertionError("Missing calendar selector " + index);
        return found.get(index);
    }

    private static void collect(android.view.View root, java.util.List<Spinner> found) {
        if (root instanceof Spinner) found.add((Spinner) root);
        if (root instanceof android.view.ViewGroup) {
            android.view.ViewGroup group = (android.view.ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) collect(group.getChildAt(i), found);
        }
    }
}
