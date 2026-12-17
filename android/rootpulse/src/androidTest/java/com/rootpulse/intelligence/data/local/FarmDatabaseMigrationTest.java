package com.rootpulse.intelligence.data.local;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import static org.junit.Assert.assertEquals;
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
