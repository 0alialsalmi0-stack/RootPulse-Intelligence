package com.rootpulse.intelligence.data.local;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.FarmOperation;
import com.rootpulse.intelligence.data.remote.StandaloneSyncScheduler;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * SQLite repository for offline-first farm profile persistence.
 */
public final class FarmRepository implements AutoCloseable {

    private final FarmDatabaseHelper databaseHelper;
    private final Context applicationContext;

    public FarmRepository(Context context) {
        if (context == null) {
            throw new IllegalArgumentException("Context is required.");
        }
        this.applicationContext = context.getApplicationContext();
        this.databaseHelper = new FarmDatabaseHelper(applicationContext);
    }

    public String insert(FarmProfile farm) {
        if (farm == null) {
            throw new IllegalArgumentException("Farm profile is required.");
        }
        SQLiteDatabase db = databaseHelper.getWritableDatabase();
        db.beginTransaction();
        try {
            db.insertOrThrow(
                    FarmDatabaseHelper.TABLE_FARMS,
                    null,
                    toContentValues(farm)
            );
            String ownerScope = StandaloneSyncOutbox.currentOwnerScope(applicationContext);
            if (ownerScope != null) StandaloneSyncOutbox.enqueueFarm(db, ownerScope, farm);
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        if (StandaloneSyncOutbox.currentOwnerScope(applicationContext) != null) {
            StandaloneSyncScheduler.syncNow(applicationContext);
        }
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

    /**
     * Returns the recent-operation count per farm, capped at the requested
     * display limit. A single grouped query replaces one query per dashboard
     * card while preserving the previous UI's capped count semantics.
     */
    public Map<String, Integer> getRecentOperationCounts(int displayLimit) {
        if (displayLimit <= 0 || displayLimit > 100) {
            throw new IllegalArgumentException("Operation display limit must be from 1 to 100.");
        }
        String cappedCount = "CASE WHEN COUNT(*) > " + displayLimit
                + " THEN " + displayLimit + " ELSE COUNT(*) END AS recent_count";
        Map<String, Integer> result = new HashMap<>();
        try (Cursor cursor = databaseHelper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_OPERATIONS,
                new String[]{
                        FarmDatabaseHelper.COL_OPERATION_FARM_ID,
                        cappedCount
                },
                null,
                null,
                FarmDatabaseHelper.COL_OPERATION_FARM_ID,
                null,
                null
        )) {
            int farmIdIndex = cursor.getColumnIndexOrThrow(
                    FarmDatabaseHelper.COL_OPERATION_FARM_ID);
            int countIndex = cursor.getColumnIndexOrThrow("recent_count");
            while (cursor.moveToNext()) {
                result.put(cursor.getString(farmIdIndex), cursor.getInt(countIndex));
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
        SQLiteDatabase db = databaseHelper.getWritableDatabase();
        int changed;
        String ownerScope = StandaloneSyncOutbox.currentOwnerScope(applicationContext);
        db.beginTransaction();
        try {
            changed = db.update(
                    FarmDatabaseHelper.TABLE_FARMS,
                    toContentValues(farm),
                    FarmDatabaseHelper.COL_FARM_ID + " = ?",
                    new String[]{farm.getFarmId()}
            );
            if (changed == 1 && ownerScope != null) {
                StandaloneSyncOutbox.enqueueFarm(db, ownerScope, farm);
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        if (changed == 1 && ownerScope != null) StandaloneSyncScheduler.syncNow(applicationContext);
        return changed;
    }

    public int delete(String farmId) {
        if (farmId == null || farmId.trim().isEmpty()) {
            throw new IllegalArgumentException("Farm ID is required.");
        }
        SQLiteDatabase db = databaseHelper.getWritableDatabase();
        int deleted;
        db.beginTransaction();
        try {
            boolean exists;
            try (Cursor cursor = db.query(FarmDatabaseHelper.TABLE_FARMS,
                    new String[]{FarmDatabaseHelper.COL_FARM_ID},
                    FarmDatabaseHelper.COL_FARM_ID + " = ?",
                    new String[]{farmId.trim()}, null, null, null, "1")) {
                exists = cursor.moveToFirst();
            }
            if (exists) {
                StandaloneSyncOutbox.enqueueFarmArchive(db, applicationContext, farmId.trim());
            }
            deleted = db.delete(
                    FarmDatabaseHelper.TABLE_FARMS,
                    FarmDatabaseHelper.COL_FARM_ID + " = ?",
                    new String[]{farmId.trim()}
            );
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        if (deleted == 1) StandaloneSyncScheduler.syncNow(applicationContext);
        return deleted;
    }

    public String insertOperation(FarmOperation operation) {
        if (operation == null) {
            throw new IllegalArgumentException("Farm operation is required.");
        }
        if (operation.getPlotId() != null) {
            requirePlotBelongsToFarm(operation.getPlotId(), operation.getFarmId());
        }
        SQLiteDatabase db = databaseHelper.getWritableDatabase();
        db.beginTransaction();
        try {
            db.insertOrThrow(
                    FarmDatabaseHelper.TABLE_OPERATIONS,
                    null,
                    toOperationContentValues(operation)
            );
            String ownerScope = StandaloneSyncOutbox.currentOwnerScope(applicationContext);
            if (ownerScope != null) {
                StandaloneSyncOutbox.enqueueOperation(db, ownerScope, operation);
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        if (StandaloneSyncOutbox.currentOwnerScope(applicationContext) != null) {
            StandaloneSyncScheduler.syncNow(applicationContext);
        }
        return operation.getOperationId();
    }

    /** Returns all locally saved operations in stable creation order for first-login sync. */
    public List<FarmOperation> getAllOperations() {
        List<FarmOperation> result = new ArrayList<>();
        try (Cursor cursor = databaseHelper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_OPERATIONS, null, null, null,
                null, null, FarmDatabaseHelper.COL_OPERATION_CREATED_AT + " ASC"
        )) {
            while (cursor.moveToNext()) result.add(operationFromCursor(cursor));
        }
        return result;
    }

    public List<FarmOperation> getRecentOperationsForFarm(
            String farmId,
            int limit
    ) {
        if (farmId == null || farmId.trim().isEmpty()) {
            throw new IllegalArgumentException("Farm ID is required.");
        }
        if (limit <= 0 || limit > 100) {
            throw new IllegalArgumentException("Operation limit must be from 1 to 100.");
        }

        List<FarmOperation> result = new ArrayList<>();
        try (Cursor cursor = databaseHelper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_OPERATIONS,
                null,
                FarmDatabaseHelper.COL_OPERATION_FARM_ID + " = ?",
                new String[]{farmId.trim()},
                null,
                null,
                FarmDatabaseHelper.COL_OPERATION_OCCURRED_AT + " DESC, "
                        + FarmDatabaseHelper.COL_OPERATION_CREATED_AT + " DESC",
                String.valueOf(limit)
        )) {
            while (cursor.moveToNext()) {
                result.add(operationFromCursor(cursor));
            }
        }
        return result;
    }

    public List<FarmOperation> getRecentOperationsForPlot(
            String plotId,
            int limit
    ) {
        if (plotId == null || plotId.trim().isEmpty()) {
            throw new IllegalArgumentException("Plot ID is required.");
        }
        if (limit <= 0 || limit > 100) {
            throw new IllegalArgumentException("Operation limit must be from 1 to 100.");
        }

        List<FarmOperation> result = new ArrayList<>();
        try (Cursor cursor = databaseHelper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_OPERATIONS,
                null,
                FarmDatabaseHelper.COL_OPERATION_PLOT_ID + " = ?",
                new String[]{plotId.trim()},
                null,
                null,
                FarmDatabaseHelper.COL_OPERATION_OCCURRED_AT + " DESC, "
                        + FarmDatabaseHelper.COL_OPERATION_CREATED_AT + " DESC",
                String.valueOf(limit)
        )) {
            while (cursor.moveToNext()) {
                result.add(operationFromCursor(cursor));
            }
        }
        return result;
    }

    public int deleteOperation(String operationId) {
        if (operationId == null || operationId.trim().isEmpty()) {
            throw new IllegalArgumentException("Operation ID is required.");
        }
        return databaseHelper.getWritableDatabase().delete(
                FarmDatabaseHelper.TABLE_OPERATIONS,
                FarmDatabaseHelper.COL_OPERATION_ID + " = ?",
                new String[]{operationId.trim()}
        );
    }

    private void requirePlotBelongsToFarm(String plotId, String farmId) {
        try (Cursor cursor = databaseHelper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_PLOTS,
                new String[]{FarmDatabaseHelper.COL_PLOT_ID},
                FarmDatabaseHelper.COL_PLOT_ID + " = ? AND "
                        + FarmDatabaseHelper.COL_FARM_ID + " = ?",
                new String[]{plotId.trim(), farmId.trim()},
                null,
                null,
                null,
                "1"
        )) {
            if (!cursor.moveToFirst()) {
                throw new IllegalArgumentException(
                        "The selected plot does not belong to the supplied farm."
                );
            }
        }
    }

    private static ContentValues toOperationContentValues(
            FarmOperation operation
    ) {
        ContentValues values = new ContentValues();
        values.put(FarmDatabaseHelper.COL_OPERATION_ID, operation.getOperationId());
        values.put(FarmDatabaseHelper.COL_OPERATION_FARM_ID, operation.getFarmId());
        if (operation.getPlotId() == null) {
            values.putNull(FarmDatabaseHelper.COL_OPERATION_PLOT_ID);
        } else {
            values.put(FarmDatabaseHelper.COL_OPERATION_PLOT_ID, operation.getPlotId());
        }
        values.put(FarmDatabaseHelper.COL_OPERATION_TYPE, operation.getType().name());
        values.put(FarmDatabaseHelper.COL_OPERATION_OCCURRED_AT,
                operation.getOccurredAtEpochMillis());
        putNullable(values, FarmDatabaseHelper.COL_OPERATION_WATER_DEPTH_MM,
                operation.getWaterDepthMm());
        values.put(FarmDatabaseHelper.COL_OPERATION_QUANTITY_BASIS,
                operation.getQuantityBasis().name());
        values.put(FarmDatabaseHelper.COL_OPERATION_SOURCE,
                operation.getSourceDescription());
        values.put(FarmDatabaseHelper.COL_OPERATION_NOTES, operation.getNotes());
        values.put(FarmDatabaseHelper.COL_OPERATION_CREATED_AT,
                operation.getCreatedAtEpochMillis());
        return values;
    }

    private static FarmOperation operationFromCursor(Cursor cursor) {
        int depthIndex = cursor.getColumnIndexOrThrow(
                FarmDatabaseHelper.COL_OPERATION_WATER_DEPTH_MM
        );
        Double depth = cursor.isNull(depthIndex)
                ? null : cursor.getDouble(depthIndex);
        String plotId = cursor.getString(cursor.getColumnIndexOrThrow(
                FarmDatabaseHelper.COL_OPERATION_PLOT_ID));
        if (plotId != null) {
            return FarmOperation.restoreForPlot(
                    cursor.getString(cursor.getColumnIndexOrThrow(
                            FarmDatabaseHelper.COL_OPERATION_ID)),
                    cursor.getString(cursor.getColumnIndexOrThrow(
                            FarmDatabaseHelper.COL_OPERATION_FARM_ID)),
                    plotId,
                    FarmOperation.Type.valueOf(cursor.getString(
                            cursor.getColumnIndexOrThrow(
                                    FarmDatabaseHelper.COL_OPERATION_TYPE))),
                    cursor.getLong(cursor.getColumnIndexOrThrow(
                            FarmDatabaseHelper.COL_OPERATION_OCCURRED_AT)),
                    depth,
                    FarmOperation.QuantityBasis.valueOf(cursor.getString(
                            cursor.getColumnIndexOrThrow(
                                    FarmDatabaseHelper.COL_OPERATION_QUANTITY_BASIS))),
                    cursor.getString(cursor.getColumnIndexOrThrow(
                            FarmDatabaseHelper.COL_OPERATION_SOURCE)),
                    cursor.getString(cursor.getColumnIndexOrThrow(
                            FarmDatabaseHelper.COL_OPERATION_NOTES)),
                    cursor.getLong(cursor.getColumnIndexOrThrow(
                            FarmDatabaseHelper.COL_OPERATION_CREATED_AT))
            );
        }
        return FarmOperation.restore(
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_OPERATION_ID)),
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_OPERATION_FARM_ID)),
                FarmOperation.Type.valueOf(cursor.getString(
                        cursor.getColumnIndexOrThrow(
                                FarmDatabaseHelper.COL_OPERATION_TYPE))),
                cursor.getLong(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_OPERATION_OCCURRED_AT)),
                depth,
                FarmOperation.QuantityBasis.valueOf(cursor.getString(
                        cursor.getColumnIndexOrThrow(
                                FarmDatabaseHelper.COL_OPERATION_QUANTITY_BASIS))),
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_OPERATION_SOURCE)),
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_OPERATION_NOTES)),
                cursor.getLong(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_OPERATION_CREATED_AT))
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
        values.put(FarmDatabaseHelper.COL_WATER_SOURCE, farm.getWaterSource());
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
                cursor.getString(cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_WATER_SOURCE)),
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
