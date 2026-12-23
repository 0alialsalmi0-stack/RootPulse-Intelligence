package com.rootpulse.intelligence;

import android.content.Context;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.TextView;

import androidx.test.core.app.ActivityScenario;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;
import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.FarmOperation;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class MainActivityWeatherRefreshTest {
    private Context context;

    @Before
    public void isolateFarmDatabase() {
        context = ApplicationProvider.getApplicationContext();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @After
    public void clearFarmDatabase() {
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @Test
    public void ignoresStaleFarmDashboardResultsAndDestroyedActivities() {
        assertTrue(MainActivity.shouldApplyFarmListResult(7L, 7L, false, false));
        assertFalse(MainActivity.shouldApplyFarmListResult(6L, 7L, false, false));
        assertFalse(MainActivity.shouldApplyFarmListResult(7L, 7L, true, false));
        assertFalse(MainActivity.shouldApplyFarmListResult(7L, 7L, false, true));
    }

    @Test
    public void dashboardLoadsFarmAndRecentOperationSummary() throws Exception {
        FarmRepository seed = new FarmRepository(context);
        FarmProfile farm = FarmProfile.create(
                "Async dashboard test", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        seed.insert(farm);
        seed.insertOperation(FarmOperation.create(
                farm.getFarmId(),
                FarmOperation.Type.FIELD_OBSERVATION,
                System.currentTimeMillis(),
                null,
                FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                "",
                "اختبار تحميل لوحة المزرعة"
        ));
        seed.close();

        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
            AtomicBoolean summaryVisible = new AtomicBoolean(false);
            long deadline = System.currentTimeMillis() + 7000L;
            while (!summaryVisible.get() && System.currentTimeMillis() < deadline) {
                scenario.onActivity(activity -> summaryVisible.set(
                        findText(activity.getWindow().getDecorView(),
                                "آخر العمليات المسجلة: 1") != null));
                if (!summaryVisible.get()) Thread.sleep(50L);
            }
            assertTrue("Farm dashboard did not render its recent-operation summary",
                    summaryVisible.get());
        }
    }

    @Test
    public void automaticallyRefreshesEachFarmOncePerThirtyMinutes() {
        Map<String, Long> attempts = new HashMap<>();
        assertTrue(MainActivity.shouldAutomaticallyRefreshWeather(attempts, "farm-1", 1_000L));
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "farm-1", 1_000L + 29L * 60L * 1000L));
        assertTrue(MainActivity.shouldAutomaticallyRefreshWeather(
                attempts, "farm-1", 1_000L + 30L * 60L * 1000L));
    }

    @Test
    public void keepsRefreshSchedulesIndependentBetweenFarms() {
        Map<String, Long> attempts = new HashMap<>();
        assertTrue(MainActivity.shouldAutomaticallyRefreshWeather(attempts, "farm-1", 10_000L));
        assertTrue(MainActivity.shouldAutomaticallyRefreshWeather(attempts, "farm-2", 10_001L));
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(attempts, "farm-1", 10_002L));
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
    public void everyFarmCardShowsWeatherIconEvenBeforeLocationIsKnown() throws Exception {
        FarmRepository seed = new FarmRepository(context);
        FarmProfile farm = FarmProfile.create(
                "Weather icon test", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        seed.insert(farm);
        seed.close();

        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
            AtomicBoolean visible = new AtomicBoolean(false);
            long deadline = System.currentTimeMillis() + 5000L;
            while (!visible.get() && System.currentTimeMillis() < deadline) {
                scenario.onActivity(activity -> visible.set(
                        findViewWithDescription(activity.getWindow().getDecorView(),
                                "أيقونة الطقس المحلي للمزرعة") != null));
                if (!visible.get()) Thread.sleep(50L);
            }
            assertTrue("Farm card did not load from SQLite within 5 seconds", visible.get());

            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                View icon = findViewWithDescription(root, "أيقونة الطقس المحلي للمزرعة");
                assertNotNull(icon);
                assertEquals(View.VISIBLE, icon.getVisibility());
                assertNotNull(findText(root, "الطقس المحلي للمزرعة"));
                Button weatherButton = findButton(root, "تحديث الطقس");
                assertNotNull(weatherButton);
                assertFalse(weatherButton.isEnabled());
                assertNotNull(findButton(root, "فحص حالة هذه المزرعة"));
            });
        }
    }

    @Test
    public void rejectsInvalidRefreshKeysWithoutMutatingSchedule() {
        Map<String, Long> attempts = new HashMap<>();
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(attempts, null, 10_000L));
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(attempts, "  ", 10_000L));
        assertFalse(MainActivity.shouldAutomaticallyRefreshWeather(null, "farm-1", 10_000L));
        assertTrue(attempts.isEmpty());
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
        if (root instanceof TextView && value.contentEquals(((TextView) root).getText())) {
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
        if (root instanceof Button && value.contentEquals(((Button) root).getText())) {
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
}
