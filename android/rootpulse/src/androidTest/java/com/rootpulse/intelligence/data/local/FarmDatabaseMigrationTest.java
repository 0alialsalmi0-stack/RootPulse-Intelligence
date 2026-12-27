package com.rootpulse.intelligence.data.local;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.content.ContentValues;

import com.rootpulse.intelligence.models.FarmProfile;

import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

/** Non-destructive migration coverage for intermediate local database versions. */
@RunWith(AndroidJUnit4.class)
public class FarmDatabaseMigrationTest {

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
    public void upgradesVersionTwoAndPreservesFarmWhileCreatingPlotAndOperationTables() {
        SQLiteDatabase legacy = openLegacyDatabase();
        createMinimalFarmTable(legacy);
        legacy.execSQL("INSERT INTO farm_profiles (farm_id, name) VALUES ('FARM-2', 'Version two farm')");
        legacy.setVersion(2);
        legacy.close();

        FarmDatabaseHelper helper = new FarmDatabaseHelper(context);
        SQLiteDatabase upgraded = helper.getWritableDatabase();
        try {
            assertEquals(FarmDatabaseHelper.DATABASE_VERSION, upgraded.getVersion());
            assertEquals(1, countRows(upgraded, FarmDatabaseHelper.TABLE_FARMS));
            assertTrue(tableExists(upgraded, FarmDatabaseHelper.TABLE_PLOTS));
            assertTrue(tableExists(upgraded, FarmDatabaseHelper.TABLE_OPERATIONS));
            assertTrue(tableExists(
                    upgraded, FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES
            ));
        } finally {
            helper.close();
        }
    }

    @Test
    public void upgradesVersionThreeAndPreservesExistingFarmAndPlotRows() {
        SQLiteDatabase legacy = openLegacyDatabase();
        createMinimalFarmTable(legacy);
        legacy.execSQL(
                "CREATE TABLE farm_plots ("
                        + "plot_id TEXT PRIMARY KEY NOT NULL, "
                        + "farm_id TEXT NOT NULL, "
                        + "FOREIGN KEY (farm_id) REFERENCES farm_profiles(farm_id) "
                        + "ON DELETE CASCADE)"
        );
        legacy.execSQL("INSERT INTO farm_profiles (farm_id, name) VALUES ('FARM-3', 'Version three farm')");
        legacy.execSQL("INSERT INTO farm_plots (plot_id, farm_id) VALUES ('PLOT-3', 'FARM-3')");
        legacy.setVersion(3);
        legacy.close();

        FarmDatabaseHelper helper = new FarmDatabaseHelper(context);
        SQLiteDatabase upgraded = helper.getWritableDatabase();
        try {
            assertEquals(FarmDatabaseHelper.DATABASE_VERSION, upgraded.getVersion());
            assertEquals(1, countRows(upgraded, FarmDatabaseHelper.TABLE_FARMS));
            assertEquals(1, countRows(upgraded, FarmDatabaseHelper.TABLE_PLOTS));
            assertTrue(tableExists(upgraded, FarmDatabaseHelper.TABLE_OPERATIONS));
            assertTrue(tableExists(
                    upgraded, FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES
            ));
        } finally {
            helper.close();
        }
    }

    @Test
    public void upgradesVersionSevenFarmAreaToNullableAndPreservesChildRows() {
        SQLiteDatabase legacy = openLegacyDatabase();
        legacy.setForeignKeyConstraintsEnabled(true);
        // Reproduce the v7 ALTER TABLE order: water_source and plot_id were
        // appended to their tables by historical migrations, not inserted in
        // the middle as they appear in the current create-table definitions.
        legacy.execSQL("CREATE TABLE " + FarmDatabaseHelper.TABLE_FARMS + " ("
                + "farm_id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, "
                + "latitude REAL NULL, longitude REAL NULL, "
                + "area_hectares REAL NOT NULL CHECK (area_hectares > 0), "
                + "crop_code TEXT NOT NULL, cultivar TEXT NULL, planting_date_iso TEXT NULL, "
                + "soil_type TEXT NULL, field_capacity REAL NULL, wilting_point REAL NULL, "
                + "soil_parameter_source TEXT NOT NULL DEFAULT '', "
                + "soil_parameter_quality TEXT NOT NULL DEFAULT 'UNKNOWN', "
                + "irrigation_method TEXT NULL, flow_rate_m3_per_hour REAL NULL, "
                + "application_efficiency REAL NULL, location_source TEXT NOT NULL, "
                + "created_at_epoch_ms INTEGER NOT NULL, "
                + "water_source TEXT NOT NULL DEFAULT '')");
        FarmDatabaseHelper.createPlotsTable(legacy);
        legacy.execSQL("CREATE TABLE " + FarmDatabaseHelper.TABLE_OPERATIONS + " ("
                + "operation_id TEXT PRIMARY KEY NOT NULL, farm_id TEXT NOT NULL, "
                + "operation_type TEXT NOT NULL, occurred_at_epoch_ms INTEGER NOT NULL, "
                + "water_depth_mm REAL NULL, quantity_basis TEXT NOT NULL, "
                + "source_description TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', "
                + "created_at_epoch_ms INTEGER NOT NULL, plot_id TEXT NULL, "
                + "FOREIGN KEY (farm_id) REFERENCES farm_profiles(farm_id) ON DELETE CASCADE, "
                + "FOREIGN KEY (plot_id) REFERENCES farm_plots(plot_id) ON DELETE CASCADE)");
        FarmDatabaseHelper.createPlotWaterBalanceStatesTable(legacy);

        ContentValues farm = new ContentValues();
        farm.put(FarmDatabaseHelper.COL_FARM_ID, "farm-v7");
        farm.put(FarmDatabaseHelper.COL_NAME, "Legacy version seven farm");
        farm.putNull(FarmDatabaseHelper.COL_LATITUDE);
        farm.putNull(FarmDatabaseHelper.COL_LONGITUDE);
        farm.put(FarmDatabaseHelper.COL_AREA_HA, 1.25);
        farm.put(FarmDatabaseHelper.COL_CROP_CODE, "TOMATO");
        farm.put(FarmDatabaseHelper.COL_CULTIVAR, "");
        farm.put(FarmDatabaseHelper.COL_PLANTING_DATE, "");
        farm.put(FarmDatabaseHelper.COL_SOIL_TYPE, "");
        farm.putNull(FarmDatabaseHelper.COL_FIELD_CAPACITY);
        farm.putNull(FarmDatabaseHelper.COL_WILTING_POINT);
        farm.put(FarmDatabaseHelper.COL_SOIL_PARAMETER_SOURCE, "");
        farm.put(FarmDatabaseHelper.COL_SOIL_PARAMETER_QUALITY, "UNKNOWN");
        farm.put(FarmDatabaseHelper.COL_IRRIGATION_METHOD, "");
        farm.put(FarmDatabaseHelper.COL_WATER_SOURCE, "");
        farm.putNull(FarmDatabaseHelper.COL_FLOW_RATE);
        farm.putNull(FarmDatabaseHelper.COL_APPLICATION_EFFICIENCY);
        farm.put(FarmDatabaseHelper.COL_LOCATION_SOURCE, FarmProfile.LOCATION_UNKNOWN);
        farm.put(FarmDatabaseHelper.COL_CREATED_AT, 1_800_000_000_000L);
        legacy.insertOrThrow(FarmDatabaseHelper.TABLE_FARMS, null, farm);

        ContentValues plot = new ContentValues();
        plot.put(FarmDatabaseHelper.COL_PLOT_ID, "plot-v7");
        plot.put(FarmDatabaseHelper.COL_FARM_ID, "farm-v7");
        plot.put(FarmDatabaseHelper.COL_PLOT_NAME, "Legacy plot");
        plot.put(FarmDatabaseHelper.COL_GEOMETRY_GEOJSON,
                "{\"type\":\"Polygon\",\"coordinates\":[[[49.1,15.2],[49.11,15.2],[49.11,15.21],[49.1,15.21],[49.1,15.2]]]}");
        plot.put(FarmDatabaseHelper.COL_PLOT_AREA_HA, 0.5);
        plot.put(FarmDatabaseHelper.COL_PLOT_CROP_CODE, "TOMATO");
        plot.put(FarmDatabaseHelper.COL_PLOT_CULTIVAR, "");
        plot.put(FarmDatabaseHelper.COL_PLOT_PLANTING_DATE, "");
        plot.put(FarmDatabaseHelper.COL_CROP_STAGE_CODE, "");
        plot.put(FarmDatabaseHelper.COL_PLOT_SOIL_TYPE, "");
        plot.putNull(FarmDatabaseHelper.COL_PLOT_FC);
        plot.putNull(FarmDatabaseHelper.COL_PLOT_WP);
        plot.put(FarmDatabaseHelper.COL_PLOT_SOIL_SOURCE, "");
        plot.put(FarmDatabaseHelper.COL_PLOT_SOIL_QUALITY, "UNKNOWN");
        plot.put(FarmDatabaseHelper.COL_PLOT_IRRIGATION_METHOD, "");
        plot.putNull(FarmDatabaseHelper.COL_PLOT_FLOW_RATE);
        plot.putNull(FarmDatabaseHelper.COL_PLOT_EFFICIENCY);
        plot.put(FarmDatabaseHelper.COL_PLOT_CREATED_AT, 1_800_000_000_000L);
        plot.put(FarmDatabaseHelper.COL_UPDATED_AT, 1_800_000_000_000L);
        legacy.insertOrThrow(FarmDatabaseHelper.TABLE_PLOTS, null, plot);

        ContentValues operation = new ContentValues();
        operation.put(FarmDatabaseHelper.COL_OPERATION_ID, "operation-v7");
        operation.put(FarmDatabaseHelper.COL_OPERATION_FARM_ID, "farm-v7");
        operation.put(FarmDatabaseHelper.COL_OPERATION_PLOT_ID, "plot-v7");
        operation.put(FarmDatabaseHelper.COL_OPERATION_TYPE, "FIELD_OBSERVATION");
        operation.put(FarmDatabaseHelper.COL_OPERATION_OCCURRED_AT, 1_800_000_000_000L);
        operation.putNull(FarmDatabaseHelper.COL_OPERATION_WATER_DEPTH_MM);
        operation.put(FarmDatabaseHelper.COL_OPERATION_QUANTITY_BASIS, "NOT_QUANTIFIED");
        operation.put(FarmDatabaseHelper.COL_OPERATION_SOURCE, "");
        operation.put(FarmDatabaseHelper.COL_OPERATION_NOTES, "Legacy field note");
        operation.put(FarmDatabaseHelper.COL_OPERATION_CREATED_AT, 1_800_000_000_000L);
        legacy.insertOrThrow(FarmDatabaseHelper.TABLE_OPERATIONS, null, operation);

        legacy.setVersion(7);
        legacy.close();

        FarmDatabaseHelper helper = new FarmDatabaseHelper(context);
        SQLiteDatabase upgraded = helper.getWritableDatabase();
        try {
            assertEquals(8, upgraded.getVersion());
            boolean areaNullable = false;
            try (Cursor columns = upgraded.rawQuery(
                    "PRAGMA table_info(" + FarmDatabaseHelper.TABLE_FARMS + ")", null)) {
                while (columns.moveToNext()) {
                    if (FarmDatabaseHelper.COL_AREA_HA.equals(
                            columns.getString(columns.getColumnIndexOrThrow("name")))) {
                        areaNullable = columns.getInt(
                                columns.getColumnIndexOrThrow("notnull")) == 0;
                    }
                }
            }
            assertTrue("Farm-level area must be nullable after migration.", areaNullable);
            assertEquals(1, countRows(upgraded, FarmDatabaseHelper.TABLE_FARMS));
            assertEquals(1, countRows(upgraded, FarmDatabaseHelper.TABLE_PLOTS));
            assertEquals(1, countRows(upgraded, FarmDatabaseHelper.TABLE_OPERATIONS));
            try (Cursor cursor = upgraded.query(
                    FarmDatabaseHelper.TABLE_OPERATIONS,
                    new String[]{FarmDatabaseHelper.COL_OPERATION_TYPE,
                            FarmDatabaseHelper.COL_OPERATION_PLOT_ID},
                    FarmDatabaseHelper.COL_OPERATION_ID + " = ?",
                    new String[]{"operation-v7"}, null, null, null)) {
                assertTrue(cursor.moveToFirst());
                assertEquals("FIELD_OBSERVATION", cursor.getString(0));
                assertEquals("plot-v7", cursor.getString(1));
            }
            try (Cursor cursor = upgraded.query(
                    FarmDatabaseHelper.TABLE_FARMS,
                    new String[]{FarmDatabaseHelper.COL_AREA_HA},
                    FarmDatabaseHelper.COL_FARM_ID + " = ?",
                    new String[]{"farm-v7"}, null, null, null)) {
                assertTrue(cursor.moveToFirst());
                assertEquals(1.25, cursor.getDouble(0), 0.000001);
            }
        } finally {
            helper.close();
        }

        FarmRepository repository = new FarmRepository(context);
        try {
            FarmProfile farmWithoutKnownArea = FarmProfile.create(
                    "No measured farm area", null, null, null, "TOMATO",
                    "", "", "", null, null, "", "", null, null,
                    FarmProfile.LOCATION_UNKNOWN);
            repository.insert(farmWithoutKnownArea);
            assertNull(repository.getById(farmWithoutKnownArea.getFarmId()).getAreaHectares());
        } finally {
            repository.close();
        }
    }

    private SQLiteDatabase openLegacyDatabase() {
        return context.openOrCreateDatabase(
                FarmDatabaseHelper.DATABASE_NAME,
                Context.MODE_PRIVATE,
                null
        );
    }

    private static void createMinimalFarmTable(SQLiteDatabase database) {
        database.execSQL(
                "CREATE TABLE farm_profiles ("
                        + "farm_id TEXT PRIMARY KEY NOT NULL, "
                        + "name TEXT NOT NULL)"
        );
    }

    private static int countRows(SQLiteDatabase database, String table) {
        try (Cursor cursor = database.rawQuery(
                "SELECT COUNT(*) FROM " + table, null)) {
            return cursor.moveToFirst() ? cursor.getInt(0) : 0;
        }
    }

    private static boolean tableExists(SQLiteDatabase database, String table) {
        try (Cursor cursor = database.rawQuery(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
                new String[]{table})) {
            return cursor.moveToFirst();
        }
    }
}
