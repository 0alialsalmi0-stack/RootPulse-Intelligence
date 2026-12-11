package com.rootpulse.intelligence;

import org.junit.Test;

import java.util.HashMap;
import java.util.Map;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class MainActivityWeatherRefreshTest {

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
