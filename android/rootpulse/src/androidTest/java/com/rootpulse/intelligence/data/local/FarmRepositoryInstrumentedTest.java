package com.rootpulse.intelligence.data.local;

import android.content.Context;

import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import com.rootpulse.intelligence.models.FarmProfile;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.List;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class FarmRepositoryInstrumentedTest {

    private Context context;
    private FarmRepository repository;

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
        repository = new FarmRepository(context);
    }

    @After
    public void tearDown() {
        if (repository != null) {
            repository.close();
        }
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @Test
    public void savesAndReadsFarmProfileWithoutNetwork() {
        FarmProfile farm = FarmProfile.create(
                "Offline farm",
                15.3694,
                49.1659,
                1.25,
                "DATE_PALM",
                "Barhi",
                "2025-08-01",
                "Sandy loam",
                0.30,
                0.15,
                "Soil report SOIL-001; user-entered and not independently verified",
                "DRIP",
                2.5,
                0.85,
                FarmProfile.LOCATION_MANUAL
        );

        String farmId = repository.insert(farm);
        FarmProfile loaded = repository.getById(farmId);

        assertNotNull(loaded);
        assertEquals(farm.getFarmId(), loaded.getFarmId());
        assertEquals("Offline farm", loaded.getName());
        assertEquals("DATE_PALM", loaded.getCropCode());
        assertEquals(1.25, loaded.getAreaHectares(), 0.000001);
        assertEquals(15.3694, loaded.getLatitude(), 0.000001);
        assertEquals(0.30, loaded.getFieldCapacity(), 0.000001);
        assertEquals(0.15, loaded.getWiltingPoint(), 0.000001);
        assertEquals(
                "USER_ENTERED_UNVERIFIED",
                loaded.getSoilParameterQuality()
        );
        assertEquals(
                "Soil report SOIL-001; user-entered and not independently verified",
                loaded.getSoilParameterSource()
        );
        assertEquals(2.5, loaded.getFlowRateM3PerHour(), 0.000001);
    }

    @Test
    public void preservesUnknownOptionalParametersAsNull() {
        FarmProfile farm = FarmProfile.create(
                "Unknown soil farm",
                null,
                null,
                0.75,
                "TOMATO",
                "",
                "",
                "",
                null,
                null,
                "",
                "",
                null,
                null,
                FarmProfile.LOCATION_UNKNOWN
        );

        repository.insert(farm);
        FarmProfile loaded = repository.getById(farm.getFarmId());

        assertNotNull(loaded);
        assertNull(loaded.getLatitude());
        assertNull(loaded.getLongitude());
        assertNull(loaded.getFieldCapacity());
        assertNull(loaded.getWiltingPoint());
        assertNull(loaded.getFlowRateM3PerHour());
        assertNull(loaded.getApplicationEfficiency());
    }

    @Test
    public void migratesVersionOneDatabaseWithSoilProvenanceColumns() {
        android.database.sqlite.SQLiteDatabase legacy =
                android.database.sqlite.SQLiteDatabase.openOrCreateDatabase(
                        context.getDatabasePath(FarmDatabaseHelper.DATABASE_NAME),
                        null
                );
        legacy.execSQL(
                "CREATE TABLE " + FarmDatabaseHelper.TABLE_FARMS
                        + " (farm_id TEXT PRIMARY KEY NOT NULL, "
                        + FarmDatabaseHelper.COL_FIELD_CAPACITY + " REAL NULL, "
                        + FarmDatabaseHelper.COL_WILTING_POINT + " REAL NULL)"
        );
        legacy.execSQL(
                "INSERT INTO " + FarmDatabaseHelper.TABLE_FARMS
                        + " (farm_id, " + FarmDatabaseHelper.COL_FIELD_CAPACITY
                        + ", " + FarmDatabaseHelper.COL_WILTING_POINT + ") "
                        + "VALUES ('LEGACY-1', 0.30, 0.15)"
        );
        legacy.setVersion(1);
        legacy.close();

        FarmDatabaseHelper upgraded = new FarmDatabaseHelper(context);
        android.database.sqlite.SQLiteDatabase database =
                upgraded.getWritableDatabase();

        boolean hasSource = false;
        boolean hasQuality = false;
        try (android.database.Cursor cursor =
                     database.rawQuery(
                             "PRAGMA table_info(" + FarmDatabaseHelper.TABLE_FARMS + ")",
                             null
                     )) {
            int nameIndex = cursor.getColumnIndexOrThrow("name");
            while (cursor.moveToNext()) {
                String column = cursor.getString(nameIndex);
                hasSource |= FarmDatabaseHelper.COL_SOIL_PARAMETER_SOURCE.equals(column);
                hasQuality |= FarmDatabaseHelper.COL_SOIL_PARAMETER_QUALITY.equals(column);
            }
        }
        assertTrue(hasSource);
        assertTrue(hasQuality);

        try (android.database.Cursor migrated =
                     database.query(
                             FarmDatabaseHelper.TABLE_FARMS,
                             new String[]{
                                     FarmDatabaseHelper.COL_SOIL_PARAMETER_SOURCE,
                                     FarmDatabaseHelper.COL_SOIL_PARAMETER_QUALITY
                             },
                             FarmDatabaseHelper.COL_FARM_ID + " = ?",
                             new String[]{"LEGACY-1"},
                             null,
                             null,
                             null
                     )) {
            assertTrue(migrated.moveToFirst());
            assertEquals(
                    "Legacy version 1 record; original source not captured",
                    migrated.getString(0)
            );
            assertEquals(
                    "USER_ENTERED_UNVERIFIED",
                    migrated.getString(1)
            );
        }
        upgraded.close();
    }

    @Test
    public void listsAndDeletesFarmProfiles() {
        FarmProfile first = FarmProfile.create(
                "First", null, null, 1.0, "MAIZE",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        FarmProfile second = FarmProfile.create(
                "Second", null, null, 2.0, "WHEAT_SPRING",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );

        repository.insert(first);
        repository.insert(second);

        List<FarmProfile> all = repository.getAll();
        assertEquals(2, all.size());

        assertEquals(1, repository.delete(first.getFarmId()));
        assertNull(repository.getById(first.getFarmId()));
        assertEquals(1, repository.getAll().size());
    }
}
