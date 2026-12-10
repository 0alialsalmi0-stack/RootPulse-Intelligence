package com.rootpulse.intelligence.data.local;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.rootpulse.intelligence.models.FarmProfile;

import java.util.ArrayList;
import java.util.List;

/**
 * SQLite repository for offline-first farm profile persistence.
 */
public final class FarmRepository implements AutoCloseable {

    private final FarmDatabaseHelper databaseHelper;

    public FarmRepository(Context context) {
        if (context == null) {
            throw new IllegalArgumentException("Context is required.");
        }
        this.databaseHelper = new FarmDatabaseHelper(context);
    }

    public String insert(FarmProfile farm) {
        if (farm == null) {
            throw new IllegalArgumentException("Farm profile is required.");
        }
        SQLiteDatabase db = databaseHelper.getWritableDatabase();
        db.insertOrThrow(
                FarmDatabaseHelper.TABLE_FARMS,
                null,
                toContentValues(farm)
        );
        return farm.getFarmId();
    }

    public List<FarmProfile> getAll() {
        SQLiteDatabase db = databaseHelper.getReadableDatabase();
        List<FarmProfile> result = new ArrayList<>();

        try (Cursor cursor = db.query(
                FarmDatabaseHelper.TABLE_FARMS,
                null,
                null,
                null,
                null,
                null,
                FarmDatabaseHelper.COL_CREATED_AT + " DESC"
        )) {
            while (cursor.moveToNext()) {
                result.add(fromCursor(cursor));
            }
        }
        return result;
    }

    public FarmProfile getById(String farmId) {
        if (farmId == null || farmId.trim().isEmpty()) {
            throw new IllegalArgumentException("Farm ID is required.");
        }
        SQLiteDatabase db = databaseHelper.getReadableDatabase();

        try (Cursor cursor = db.query(
                FarmDatabaseHelper.TABLE_FARMS,
                null,
                FarmDatabaseHelper.COL_FARM_ID + " = ?",
                new String[]{farmId.trim()},
                null,
                null,
                null,
                "1"
        )) {
            return cursor.moveToFirst() ? fromCursor(cursor) : null;
        }
    }

    public int update(FarmProfile farm) {
        if (farm == null) {
            throw new IllegalArgumentException("Farm profile is required.");
        }
        return databaseHelper.getWritableDatabase().update(
                FarmDatabaseHelper.TABLE_FARMS,
                toContentValues(farm),
                FarmDatabaseHelper.COL_FARM_ID + " = ?",
                new String[]{farm.getFarmId()}
        );
    }

    public int delete(String farmId) {
        if (farmId == null || farmId.trim().isEmpty()) {
            throw new IllegalArgumentException("Farm ID is required.");
        }
        return databaseHelper.getWritableDatabase().delete(
                FarmDatabaseHelper.TABLE_FARMS,
                FarmDatabaseHelper.COL_FARM_ID + " = ?",
                new String[]{farmId.trim()}
        );
    }

    private static ContentValues toContentValues(FarmProfile farm) {
        ContentValues values = new ContentValues();
        values.put(FarmDatabaseHelper.COL_FARM_ID, farm.getFarmId());
        values.put(FarmDatabaseHelper.COL_NAME, farm.getName());
        putNullable(values, FarmDatabaseHelper.COL_LATITUDE, farm.getLatitude());
        putNullable(values, FarmDatabaseHelper.COL_LONGITUDE, farm.getLongitude());
        values.put(FarmDatabaseHelper.COL_AREA_HA, farm.getAreaHectares());
        values.put(FarmDatabaseHelper.COL_CROP_CODE, farm.getCropCode());
        values.put(FarmDatabaseHelper.COL_CULTIVAR, farm.getCultivar());
        values.put(FarmDatabaseHelper.COL_PLANTING_DATE, farm.getPlantingDateIso());
        values.put(FarmDatabaseHelper.COL_SOIL_TYPE, farm.getSoilType());
        putNullable(values, FarmDatabaseHelper.COL_FIELD_CAPACITY, farm.getFieldCapacity());
        putNullable(values, FarmDatabaseHelper.COL_WILTING_POINT, farm.getWiltingPoint());
        values.put(FarmDatabaseHelper.COL_SOIL_PARAMETER_SOURCE, farm.getSoilParameterSource());
        values.put(FarmDatabaseHelper.COL_SOIL_PARAMETER_QUALITY, farm.getSoilParameterQuality());
        values.put(FarmDatabaseHelper.COL_IRRIGATION_METHOD, farm.getIrrigationMethod());
        putNullable(values, FarmDatabaseHelper.COL_FLOW_RATE, farm.getFlowRateM3PerHour());
        putNullable(values, FarmDatabaseHelper.COL_APPLICATION_EFFICIENCY, farm.getApplicationEfficiency());
        values.put(FarmDatabaseHelper.COL_LOCATION_SOURCE, farm.getLocationSource());
        values.put(FarmDatabaseHelper.COL_CREATED_AT, farm.getCreatedAtEpochMillis());
        return values;
    }

    private static void putNullable(
            ContentValues values,
            String key,
            Double value
    ) {
        if (value == null) {
            values.putNull(key);
        } else {
            values.put(key, value);
        }
    }

    private static FarmProfile fromCursor(Cursor cursor) {
        return new FarmProfile(
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_FARM_ID)),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_NAME)),
                nullableDouble(cursor, FarmDatabaseHelper.COL_LATITUDE),
                nullableDouble(cursor, FarmDatabaseHelper.COL_LONGITUDE),
                cursor.getDouble(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_AREA_HA)),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_CROP_CODE)),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_CULTIVAR)),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLANTING_DATE)),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_SOIL_TYPE)),
                nullableDouble(cursor, FarmDatabaseHelper.COL_FIELD_CAPACITY),
                nullableDouble(cursor, FarmDatabaseHelper.COL_WILTING_POINT),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_SOIL_PARAMETER_SOURCE)),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_SOIL_PARAMETER_QUALITY)),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_IRRIGATION_METHOD)),
                nullableDouble(cursor, FarmDatabaseHelper.COL_FLOW_RATE),
                nullableDouble(cursor, FarmDatabaseHelper.COL_APPLICATION_EFFICIENCY),
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_LOCATION_SOURCE)),
                cursor.getLong(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_CREATED_AT))
        );
    }

    private static Double nullableDouble(Cursor cursor, String column) {
        int index = cursor.getColumnIndexOrThrow(column);
        return cursor.isNull(index) ? null : cursor.getDouble(index);
    }

    @Override
    public void close() {
        databaseHelper.close();
    }
}
