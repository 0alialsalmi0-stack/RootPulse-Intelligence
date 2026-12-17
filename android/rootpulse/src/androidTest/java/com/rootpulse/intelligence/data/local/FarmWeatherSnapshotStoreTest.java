package com.rootpulse.intelligence.data.local;

import android.content.Context;

import androidx.test.core.app.ApplicationProvider;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.fail;

@RunWith(AndroidJUnit4.class)
public final class FarmWeatherSnapshotStoreTest {
    private Context context;

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        context.getSharedPreferences(
                "rootpulse_weather_snapshots_v1", Context.MODE_PRIVATE)
                .edit().clear().commit();
    }

    @Test
    public void saveAndLoadPreservesForecastValuesAndProvenance() {
        FarmWeatherSnapshotStore.Snapshot original =
                new FarmWeatherSnapshotStore.Snapshot(
                        "farm-1", 15.3, 49.1, "2026-12-17",
                        "Asia/Aden", 1797500000000L, 5.2, 1.4,
                        19.0, 31.0, "OPEN_METEO_FORECAST");

        FarmWeatherSnapshotStore.save(context, "farm-1", original);
        FarmWeatherSnapshotStore.Snapshot loaded =
                FarmWeatherSnapshotStore.get(context, "farm-1");

        assertNotNull(loaded);
        assertEquals("farm-1", loaded.getFarmId());
        assertEquals("2026-12-17", loaded.getDate());
        assertEquals("Asia/Aden", loaded.getTimezone());
        assertEquals(1797500000000L, loaded.getRetrievedAtMillis());
        assertEquals(5.2, loaded.getEt0MmPerDay(), 0.000001);
        assertEquals(1.4, loaded.getRawPrecipitationMm(), 0.000001);
        assertEquals(19.0, loaded.getTemperatureMinC(), 0.000001);
        assertEquals(31.0, loaded.getTemperatureMaxC(), 0.000001);
        assertEquals("OPEN_METEO_FORECAST", loaded.getSourceId());
    }

    @Test
    public void nullableWeatherValuesRemainMissingRatherThanBecomingZero() {
        FarmWeatherSnapshotStore.Snapshot original =
                new FarmWeatherSnapshotStore.Snapshot(
                        "farm-2", 15.3, 49.1, "2026-12-17",
                        "Asia/Aden", 1797500000000L, 4.8, null,
                        null, null, "OPEN_METEO_FORECAST");

        FarmWeatherSnapshotStore.save(context, "farm-2", original);
        FarmWeatherSnapshotStore.Snapshot loaded =
                FarmWeatherSnapshotStore.get(context, "farm-2");

        assertNotNull(loaded);
        assertNull(loaded.getRawPrecipitationMm());
        assertNull(loaded.getTemperatureMinC());
        assertNull(loaded.getTemperatureMaxC());
    }

    @Test
    public void snapshotIsRejectedForDifferentFarmCoordinates() {
        FarmWeatherSnapshotStore.Snapshot snapshot =
                new FarmWeatherSnapshotStore.Snapshot(
                        "farm-4", 15.3, 49.1, "2026-12-17",
                        "Asia/Aden", 1797500000000L, 4.8, 0.0,
                        19.0, 31.0, "OPEN_METEO_FORECAST");

        assertEquals(true, snapshot.matchesCoordinates(15.3, 49.1));
        assertEquals(false, snapshot.matchesCoordinates(15.4, 49.1));
        assertEquals(false, snapshot.matchesCoordinates(null, 49.1));
    }

    @Test
    public void corruptCacheEntryIsIgnored() {
        context.getSharedPreferences(
                "rootpulse_weather_snapshots_v1", Context.MODE_PRIVATE)
                .edit().putString("farm:broken", "{not-json").commit();

        assertNull(FarmWeatherSnapshotStore.get(context, "broken"));
    }

    @Test
    public void invalidCoordinatesAndNegativeEt0AreRejected() {
        try {
            new FarmWeatherSnapshotStore.Snapshot(
                    "farm-3", 91.0, 49.1, "2026-12-17",
                    "Asia/Aden", 1797500000000L, 4.8, 0.0,
                    19.0, 31.0, "OPEN_METEO_FORECAST");
            fail("Invalid latitude must be rejected.");
        } catch (IllegalArgumentException expected) {
            // Expected.
        }

        try {
            new FarmWeatherSnapshotStore.Snapshot(
                    "farm-3", 15.3, 49.1, "2026-12-17",
                    "Asia/Aden", 1797500000000L, -0.1, 0.0,
                    19.0, 31.0, "OPEN_METEO_FORECAST");
            fail("Negative ET0 must be rejected.");
        } catch (IllegalArgumentException expected) {
            // Expected.
        }
    }
}
