package com.rootpulse.intelligence.data.local;

import android.content.Context;

import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.FarmOperation;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.List;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class FarmRepositoryTest {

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
    public void groupsRecentOperationCountsAndCapsThemAtDisplayLimit() {
        FarmProfile farm = FarmProfile.create(
                "Counted farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        FarmProfile emptyFarm = FarmProfile.create(
                "Empty farm", null, null, 1.0, "MAIZE",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        repository.insert(farm);
        repository.insert(emptyFarm);
        for (int i = 0; i < 5; i++) {
            repository.insertOperation(FarmOperation.create(
                    farm.getFarmId(),
                    FarmOperation.Type.FIELD_OBSERVATION,
                    1765000000000L + i,
                    null,
                    FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                    "",
                    "Observation " + i
            ));
        }

        java.util.Map<String, Integer> counts =
                repository.getRecentOperationCounts(3);

        assertEquals(Integer.valueOf(3), counts.get(farm.getFarmId()));
        assertFalse(counts.containsKey(emptyFarm.getFarmId()));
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
                "WELL",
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
        assertEquals("WELL", loaded.getWaterSource());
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
    public void savesAndReadsFarmWithUnknownAreaAsNull() {
        FarmProfile farm = FarmProfile.create(
                "Area not yet known", null, null, null, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        repository.insert(farm);
        FarmProfile loaded = repository.getById(farm.getFarmId());
        assertNotNull(loaded);
        assertNull(loaded.getAreaHectares());
    }

    @Test
    public void migratesVersionOneDatabaseWithSoilProvenanceColumns() {
        android.database.sqlite.SQLiteDatabase legacy =
                android.database.sqlite.SQLiteDatabase.openOrCreateDatabase(
                        context.getDatabasePath(FarmDatabaseHelper.DATABASE_NAME),
                        null
                );
        // Version-one layout before soil provenance and water_source were added.
        legacy.execSQL(
                "CREATE TABLE " + FarmDatabaseHelper.TABLE_FARMS + " ("
                        + FarmDatabaseHelper.COL_FARM_ID + " TEXT PRIMARY KEY NOT NULL, "
                        + FarmDatabaseHelper.COL_NAME + " TEXT NOT NULL, "
                        + FarmDatabaseHelper.COL_LATITUDE + " REAL NULL, "
                        + FarmDatabaseHelper.COL_LONGITUDE + " REAL NULL, "
                        + FarmDatabaseHelper.COL_AREA_HA + " REAL NOT NULL, "
                        + FarmDatabaseHelper.COL_CROP_CODE + " TEXT NOT NULL, "
                        + FarmDatabaseHelper.COL_CULTIVAR + " TEXT NULL, "
                        + FarmDatabaseHelper.COL_PLANTING_DATE + " TEXT NULL, "
                        + FarmDatabaseHelper.COL_SOIL_TYPE + " TEXT NULL, "
                        + FarmDatabaseHelper.COL_FIELD_CAPACITY + " REAL NULL, "
                        + FarmDatabaseHelper.COL_WILTING_POINT + " REAL NULL, "
                        + FarmDatabaseHelper.COL_IRRIGATION_METHOD + " TEXT NULL, "
                        + FarmDatabaseHelper.COL_FLOW_RATE + " REAL NULL, "
                        + FarmDatabaseHelper.COL_APPLICATION_EFFICIENCY + " REAL NULL, "
                        + FarmDatabaseHelper.COL_LOCATION_SOURCE + " TEXT NOT NULL, "
                        + FarmDatabaseHelper.COL_CREATED_AT + " INTEGER NOT NULL)"
        );
        legacy.execSQL(
                "INSERT INTO " + FarmDatabaseHelper.TABLE_FARMS
                        + " (farm_id, name, area_hectares, crop_code, "
                        + FarmDatabaseHelper.COL_FIELD_CAPACITY + ", "
                        + FarmDatabaseHelper.COL_WILTING_POINT + ", "
                        + FarmDatabaseHelper.COL_LOCATION_SOURCE + ", "
                        + FarmDatabaseHelper.COL_CREATED_AT + ") "
                        + "VALUES ('LEGACY-1', 'Legacy farm', 1.0, 'TOMATO', "
                        + "0.30, 0.15, 'UNKNOWN', 1790000000000)"
        );
        legacy.setVersion(1);
        legacy.close();

        FarmDatabaseHelper upgraded = new FarmDatabaseHelper(context);
        android.database.sqlite.SQLiteDatabase database =
                upgraded.getWritableDatabase();

        boolean hasSource = false;
        boolean hasQuality = false;
        boolean hasWaterSource = false;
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
                hasWaterSource |= FarmDatabaseHelper.COL_WATER_SOURCE.equals(column);
            }
        }
        assertTrue(hasSource);
        assertTrue(hasQuality);
        assertTrue(hasWaterSource);
        try (android.database.Cursor areaColumn = database.rawQuery(
                "PRAGMA table_info(" + FarmDatabaseHelper.TABLE_FARMS + ")", null)) {
            boolean nullable = false;
            while (areaColumn.moveToNext()) {
                if (FarmDatabaseHelper.COL_AREA_HA.equals(
                        areaColumn.getString(areaColumn.getColumnIndexOrThrow("name")))) {
                    nullable = areaColumn.getInt(
                            areaColumn.getColumnIndexOrThrow("notnull")) == 0;
                }
            }
            assertTrue("Legacy version-one farms must upgrade to nullable area.", nullable);
        }

        try (android.database.Cursor operationsTable = database.rawQuery(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
                new String[]{FarmDatabaseHelper.TABLE_OPERATIONS}
        )) {
            assertTrue("Version 4 migration must create the operation log table.",
                    operationsTable.moveToFirst());
        }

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
    public void storesAndListsFarmOperationsWithEvidenceProvenance() {
        FarmProfile farm = FarmProfile.create(
                "Operation log farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        repository.insert(farm);

        FarmOperation irrigation = FarmOperation.create(
                farm.getFarmId(), FarmOperation.Type.IRRIGATION,
                1765000000000L, 8.0,
                FarmOperation.QuantityBasis.MEASURED,
                "Flow meter", "Irrigation event"
        );
        FarmOperation rainfall = FarmOperation.create(
                farm.getFarmId(), FarmOperation.Type.OBSERVED_RAINFALL,
                1765001000000L, 3.5,
                FarmOperation.QuantityBasis.ESTIMATED,
                "Farmer field estimate", "Observed rainfall"
        );
        FarmOperation observation = FarmOperation.create(
                farm.getFarmId(), FarmOperation.Type.FIELD_OBSERVATION,
                1765002000000L, null,
                FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                "", "Leaves inspected after irrigation"
        );

        repository.insertOperation(irrigation);
        repository.insertOperation(rainfall);
        repository.insertOperation(observation);

        List<FarmOperation> operations =
                repository.getRecentOperationsForFarm(farm.getFarmId(), 10);

        assertEquals(3, operations.size());
        assertEquals(observation.getOperationId(),
                operations.get(0).getOperationId());
        assertEquals(FarmOperation.Type.FIELD_OBSERVATION,
                operations.get(0).getType());
        assertEquals(rainfall.getOperationId(),
                operations.get(1).getOperationId());
        assertEquals(FarmOperation.QuantityBasis.ESTIMATED,
                operations.get(1).getQuantityBasis());
        assertEquals(8.0, operations.get(2).getWaterDepthMm(), 0.000001);
        assertEquals("Flow meter", operations.get(2).getSourceDescription());

        assertEquals(1, repository.deleteOperation(rainfall.getOperationId()));
        assertEquals(2,
                repository.getRecentOperationsForFarm(farm.getFarmId(), 10).size());
    }

    @Test
    public void deletingFarmCascadesToItsOperationHistory() {
        FarmProfile farm = FarmProfile.create(
                "Cascade farm", null, null, 1.0, "WHEAT_SPRING",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        repository.insert(farm);
        repository.insertOperation(FarmOperation.create(
                farm.getFarmId(), FarmOperation.Type.FIELD_OBSERVATION,
                1765000000000L, null,
                FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                "", "Observed crop condition"
        ));

        assertEquals(1, repository.delete(farm.getFarmId()));
        assertTrue(repository.getRecentOperationsForFarm(
                farm.getFarmId(), 10).isEmpty());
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

    @Test
    public void updatesExistingFarmWithoutChangingItsIdentityOrCreationTime() {
        FarmProfile original = FarmProfile.create(
                "Before update", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        repository.insert(original);
        FarmProfile updated = new FarmProfile(
                original.getFarmId(), "After update", null, null, 2.5, "TOMATO",
                "Roma", "2026-04-15", "", null, null, "", "UNKNOWN",
                "DRIP", 3.0, 0.8, FarmProfile.LOCATION_UNKNOWN,
                original.getCreatedAtEpochMillis()
        );

        assertEquals(1, repository.update(updated));
        FarmProfile loaded = repository.getById(original.getFarmId());
        assertNotNull(loaded);
        assertEquals("After update", loaded.getName());
        assertEquals(2.5, loaded.getAreaHectares(), 0.000001);
        assertEquals(original.getFarmId(), loaded.getFarmId());
        assertEquals(original.getCreatedAtEpochMillis(),
                loaded.getCreatedAtEpochMillis());
        assertEquals("Roma", loaded.getCultivar());
    }
}
