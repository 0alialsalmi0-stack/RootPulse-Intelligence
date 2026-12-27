package com.rootpulse.intelligence.data.local;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.rootpulse.integration.GatewaySyncOutbox;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;
import com.rootpulse.intelligence.geo.GeoPoint;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class PlotRepositoryTest {
    private Context context;
    private FarmRepository farms;
    private PlotRepository plots;
    private FarmPlotBoundaryRepository boundaries;
    private FarmProfile parent;

    private static final String POLYGON =
            "{\"type\":\"Polygon\",\"coordinates\":[[[49.1,15.2],[49.11,15.2],[49.11,15.21],[49.1,15.21],[49.1,15.2]]]}";

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
        farms = new FarmRepository(context);
        plots = new PlotRepository(context);
        boundaries = new FarmPlotBoundaryRepository(context);
        parent = FarmProfile.create(
                "Parent farm", 15.2, 49.1, 2.0, "DATE_PALM",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_MANUAL
        );
        farms.insert(parent);
    }

    @After
    public void tearDown() {
        boundaries.close();
        plots.close();
        farms.close();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @Test
    public void storesListsUpdatesAndDeletesPlotOffline() {
        PlotProfile plot = PlotProfile.create(
                parent.getFarmId(), "North plot", POLYGON, 0.75,
                "TOMATO", "Local cultivar", "2026-10-01", "MID_SEASON",
                "SANDY_LOAM", 0.24, 0.11, "User soil report; not verified",
                "DRIP", 1.5, 0.85
        );
        plots.insert(plot);
        PlotProfile loaded = plots.getById(plot.getPlotId());
        assertNotNull(loaded);
        assertEquals(parent.getFarmId(), loaded.getFarmId());
        assertEquals("TOMATO", loaded.getCropCode());
        assertEquals(0.75, loaded.getAreaHectares(), 0.000001);
        assertEquals("USER_ENTERED_UNVERIFIED", loaded.getSoilParameterQuality());
        assertEquals(1, plots.getByFarmId(parent.getFarmId()).size());

        PlotProfile changed = new PlotProfile(
                loaded.getPlotId(), loaded.getFarmId(), "North plot edited",
                loaded.getGeometryGeoJson(), loaded.getAreaHectares(),
                loaded.getCropCode(), loaded.getCultivar(),
                loaded.getPlantingDateIso(), "LATE_SEASON",
                loaded.getSoilType(), loaded.getFieldCapacity(),
                loaded.getWiltingPoint(), loaded.getSoilParameterSource(),
                loaded.getSoilParameterQuality(), loaded.getIrrigationMethod(),
                loaded.getFlowRateM3PerHour(), loaded.getApplicationEfficiency(),
                loaded.getCreatedAtEpochMillis(),
                loaded.getUpdatedAtEpochMillis() + 1
        );
        assertEquals(1, plots.update(changed));
        assertEquals("North plot edited", plots.getById(plot.getPlotId()).getName());
        assertEquals("LATE_SEASON", plots.getById(plot.getPlotId()).getCropStageCode());
        assertEquals(1, plots.delete(plot.getPlotId()));
        assertNull(plots.getById(plot.getPlotId()));
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsPlotWithUnknownParentFarm() {
        PlotProfile plot = PlotProfile.create(
                "missing-farm", "Plot", POLYGON, 1.0, "TOMATO",
                "", "", "", "", null, null, "", "", null, null
        );
        plots.insert(plot);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsUnclosedPolygonRing() {
        PlotProfile.create(
                parent.getFarmId(), "Bad geometry",
                "{\"type\":\"Polygon\",\"coordinates\":[[[49.1,15.2],[49.11,15.2],[49.11,15.21],[49.1,15.21]]]}",
                1.0, "TOMATO", "", "", "", "", null, null, "", "", null, null
        );
    }

    @Test
    public void savesPlotAndMissingWeatherAnchorAtomically() {
        FarmProfile unlocated = FarmProfile.create(
                "Unlocated farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        farms.insert(unlocated);
        PlotProfile plot = PlotProfile.create(
                unlocated.getFarmId(), "Boundary plot", POLYGON, 0.75,
                "TOMATO", "", "", "", "", null, null, "", "", null, null);

        boolean anchorCreated = boundaries.save(
                plot, false, new GeoPoint(15.205, 49.105));

        assertTrue(anchorCreated);
        assertNotNull(plots.getById(plot.getPlotId()));
        FarmProfile savedFarm = farms.getById(unlocated.getFarmId());
        assertEquals(Double.valueOf(15.205), savedFarm.getLatitude());
        assertEquals(Double.valueOf(49.105), savedFarm.getLongitude());
        assertEquals(FarmProfile.LOCATION_BOUNDARY_CENTROID,
                savedFarm.getLocationSource());
        assertEquals(unlocated.getFarmId(), savedFarm.getFarmId());
        assertEquals(unlocated.getCreatedAtEpochMillis(),
                savedFarm.getCreatedAtEpochMillis());
    }

    @Test
    public void boundaryDerivedFarmCenterIsQueuedForTheAuthenticatedOwner() {
        FarmProfile unlocated = FarmProfile.create(
                "Unlocated synced farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        farms.insert(unlocated);
        PlotProfile plot = PlotProfile.create(
                unlocated.getFarmId(), "Synced boundary", POLYGON, 0.75,
                "TOMATO", "", "", "", "", null, null, "", "", null, null);

        try (FarmPlotBoundaryRepository ownerBoundaries =
                     new FarmPlotBoundaryRepository(context, "owner-test-001")) {
            assertTrue(ownerBoundaries.save(
                    plot, false, new GeoPoint(15.205, 49.105)));
        }

        FarmDatabaseHelper helper = new FarmDatabaseHelper(context);
        try {
            SQLiteDatabase db = helper.getReadableDatabase();
            try (Cursor cursor = db.query(
                    GatewaySyncOutbox.TABLE,
                    new String[]{"owner_scope", "entity_type", "entity_id",
                            "event_type", "payload_json"},
                    "owner_scope = ? AND entity_type = ? AND entity_id = ?",
                    new String[]{"owner-test-001", "FARM", unlocated.getFarmId()},
                    null, null, "created_at_ms DESC", "1")) {
                assertTrue("Farm-location update must enter the authenticated owner's outbox.",
                        cursor.moveToFirst());
                assertEquals("FARM_UPSERT", cursor.getString(3));
                JsonObject payload = JsonParser.parseString(cursor.getString(4)).getAsJsonObject();
                assertEquals(15.205, payload.get("latitude").getAsDouble(), 0.000001);
                assertEquals(49.105, payload.get("longitude").getAsDouble(), 0.000001);
            }
            try (Cursor cursor = db.query(
                    GatewaySyncOutbox.TABLE,
                    new String[]{"owner_scope", "entity_type", "entity_id",
                            "event_type", "payload_json"},
                    "owner_scope = ? AND entity_type = ? AND entity_id = ?",
                    new String[]{"owner-test-001", "PLOT", plot.getPlotId()},
                    null, null, "created_at_ms DESC", "1")) {
                assertTrue("The saved plot geometry must enter the authenticated owner's outbox.",
                        cursor.moveToFirst());
                assertEquals("PLOT_UPSERT", cursor.getString(3));
                JsonObject payload = JsonParser.parseString(cursor.getString(4)).getAsJsonObject();
                assertEquals("TOMATO", payload.get("crop_code").getAsString());
                assertEquals(7500.0, payload.get("area_m2").getAsDouble(), 0.000001);
                assertEquals("Polygon",
                        payload.getAsJsonObject("geometry_geojson").get("type").getAsString());
            }
        } finally {
            helper.close();
        }
    }

    @Test
    public void boundarySaveNeverOverwritesExistingFarmGpsCoordinate() {
        PlotProfile plot = PlotProfile.create(
                parent.getFarmId(), "Boundary plot", POLYGON, 0.75,
                "TOMATO", "", "", "", "", null, null, "", "", null, null);

        boolean anchorCreated = boundaries.save(
                plot, false, new GeoPoint(15.205, 49.105));

        assertFalse(anchorCreated);
        FarmProfile savedFarm = farms.getById(parent.getFarmId());
        assertEquals(parent.getLatitude(), savedFarm.getLatitude());
        assertEquals(parent.getLongitude(), savedFarm.getLongitude());
        assertEquals(FarmProfile.LOCATION_MANUAL, savedFarm.getLocationSource());
    }

    @Test
    public void databaseRejectsPartiallyMissingFarmCoordinatePair() {
        FarmDatabaseHelper databaseHelper = new FarmDatabaseHelper(context);
        try {
            android.database.sqlite.SQLiteDatabase database =
                    databaseHelper.getWritableDatabase();
            android.content.ContentValues partial = new android.content.ContentValues();
            partial.putNull(FarmDatabaseHelper.COL_LONGITUDE);
            try {
                database.update(
                        FarmDatabaseHelper.TABLE_FARMS,
                        partial,
                        FarmDatabaseHelper.COL_FARM_ID + " = ?",
                        new String[]{parent.getFarmId()});
                fail("Farm schema must reject a partial WGS84 coordinate pair.");
            } catch (android.database.sqlite.SQLiteConstraintException expected) {
                // The table-level CHECK constraint preserves coordinate-pair integrity.
            }
        } finally {
            databaseHelper.close();
        }

        FarmProfile unchanged = farms.getById(parent.getFarmId());
        assertEquals(parent.getLatitude(), unchanged.getLatitude());
        assertEquals(parent.getLongitude(), unchanged.getLongitude());
        assertEquals(FarmProfile.LOCATION_MANUAL, unchanged.getLocationSource());
    }

    @Test
    public void failedWeatherAnchorUpdateRollsBackPreviouslyInsertedPlot() {
        FarmProfile unlocated = FarmProfile.create(
                "Invalid anchor farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        farms.insert(unlocated);
        PlotProfile plot = PlotProfile.create(
                unlocated.getFarmId(), "Must rollback", POLYGON, 0.75,
                "TOMATO", "", "", "", "", null, null, "", "", null, null);

        try {
            boundaries.save(plot, false, new GeoPoint(91.0, 49.1));
            fail("Expected SQLite WGS84 constraint to reject invalid weather anchor.");
        } catch (RuntimeException expected) {
            assertNull(plots.getById(plot.getPlotId()));
            FarmProfile unchanged = farms.getById(unlocated.getFarmId());
            assertNull(unchanged.getLatitude());
            assertNull(unchanged.getLongitude());
            assertEquals(FarmProfile.LOCATION_UNKNOWN, unchanged.getLocationSource());
        }
    }

    @Test
    public void failedBoundarySaveRollsBackPlotInsertion() {
        PlotProfile plot = PlotProfile.create(
                "missing-farm", "Orphan plot", POLYGON, 0.75,
                "TOMATO", "", "", "", "", null, null, "", "", null, null);
        try {
            boundaries.save(plot, false, new GeoPoint(15.205, 49.105));
            fail("Expected missing parent farm to reject boundary save.");
        } catch (IllegalArgumentException expected) {
            assertNull(plots.getById(plot.getPlotId()));
        }
    }

    @Test
    public void farmDeleteCascadesToItsPlots() {
        PlotProfile plot = PlotProfile.create(
                parent.getFarmId(), "North plot", POLYGON, 0.75,
                "TOMATO", "", "", "", "", null, null, "", "", null, null
        );
        plots.insert(plot);
        assertEquals(1, farms.delete(parent.getFarmId()));
        assertNull(plots.getById(plot.getPlotId()));
    }
}
