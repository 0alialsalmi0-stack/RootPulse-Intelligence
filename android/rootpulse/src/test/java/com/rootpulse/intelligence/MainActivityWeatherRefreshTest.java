package com.rootpulse.intelligence;

import org.junit.Test;
import org.junit.Before;
import org.junit.After;
import org.junit.runner.RunWith;

import android.content.Context;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.TextView;

import androidx.work.testing.WorkManagerTestInitHelper;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.models.FarmProfile;

import org.robolectric.Robolectric;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import java.util.HashMap;
import java.util.Map;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class MainActivityWeatherRefreshTest {

    @Before
    public void isolateFarmDatabase() {
        Context context = RuntimeEnvironment.getApplication();
        WorkManagerTestInitHelper.initializeTestWorkManager(context);
        context.deleteDatabase(com.rootpulse.intelligence.data.local.FarmDatabaseHelper.DATABASE_NAME);
    }

    @After
    public void clearFarmDatabase() {
        Context context = RuntimeEnvironment.getApplication();
        context.deleteDatabase(com.rootpulse.intelligence.data.local.FarmDatabaseHelper.DATABASE_NAME);
    }

    @Test
    public void automaticallyRefreshesEachFarmOncePerThirtyMinutes() {
        Map<String, Long> attempts = new HashMap<>();

        assertTrue(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "farm-1", 1_000L));
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "farm-1", 1_000L + 29L * 60L * 1000L));
        assertTrue(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "farm-1", 1_000L + 30L * 60L * 1000L));
    }

    @Test
    public void keepsRefreshSchedulesIndependentBetweenFarms() {
        Map<String, Long> attempts = new HashMap<>();

        assertTrue(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "farm-1", 10_000L));
        assertTrue(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "farm-2", 10_001L));
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "farm-1", 10_002L));
    }

    @Test
    public void weatherSummaryIncludesProviderAndCcByAttributionLinks() {
        String result = MainActivity.withOpenMeteoAttribution("ملخص الطقس");

        assertTrue(result.contains("Open-Meteo"));
        assertTrue(result.contains("https://open-meteo.com/"));
        assertTrue(result.contains("CC BY 4.0"));
        assertTrue(result.contains("https://creativecommons.org/licenses/by/4.0/"));
        assertTrue(result.contains("تم تنسيق القيم"));
        assertTrue(result.contains("ليست قياسات ميدانية"));
    }

    @Test
    public void everyFarmCardShowsWeatherIconEvenBeforeLocationIsKnown() {
        FarmRepository seed = new FarmRepository(RuntimeEnvironment.getApplication());
        FarmProfile farm = FarmProfile.create(
                "Weather icon test", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        seed.insert(farm);
        seed.close();

        MainActivity activity = Robolectric.buildActivity(MainActivity.class)
                .setup()
                .get();

        View icon = findViewWithDescription(
                activity.getWindow().getDecorView(),
                "أيقونة الطقس المحلي للمزرعة");
        assertTrue(icon != null);
        assertTrue(icon.getVisibility() == View.VISIBLE);
        assertTrue(findText(activity.getWindow().getDecorView(),
                "الطقس المحلي للمزرعة") != null);
        Button weatherButton = findButton(activity.getWindow().getDecorView(),
                "تحديث الطقس");
        assertTrue(weatherButton != null);
        assertFalse(weatherButton.isEnabled());
    }

    private static View findViewWithDescription(View root, String description) {
        if (description.equals(root.getContentDescription())) return root;
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                View found = findViewWithDescription(group.getChildAt(i), description);
                if (found != null) return found;
            }
        }
        return null;
    }

    private static TextView findText(View root, String value) {
        if (root instanceof TextView
                && value.contentEquals(((TextView) root).getText())) {
            return (TextView) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView found = findText(group.getChildAt(i), value);
                if (found != null) return found;
            }
        }
        return null;
    }

    private static Button findButton(View root, String value) {
        if (root instanceof Button
                && value.contentEquals(((Button) root).getText())) {
            return (Button) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Button found = findButton(group.getChildAt(i), value);
                if (found != null) return found;
            }
        }
        return null;
    }

    @Test
    public void rejectsInvalidRefreshKeysWithoutMutatingSchedule() {
        Map<String, Long> attempts = new HashMap<>();

        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, null, 10_000L));
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "  ", 10_000L));
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(
                null, "farm-1", 10_000L));
        assertTrue(attempts.isEmpty());
    }
}
