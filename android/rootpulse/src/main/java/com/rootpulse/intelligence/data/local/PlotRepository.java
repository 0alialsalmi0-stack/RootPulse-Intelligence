package com.rootpulse.intelligence.data.local;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.rootpulse.intelligence.models.PlotProfile;
import com.rootpulse.intelligence.data.remote.StandaloneSyncScheduler;

import java.util.ArrayList;
import java.util.List;

/** Offline-first CRUD repository for farm field polygons. */
public final class PlotRepository implements AutoCloseable {
    private final FarmDatabaseHelper helper;
    private final Context applicationContext;

    public PlotRepository(Context context) {
        if (context == null) throw new IllegalArgumentException("Context is required.");
        applicationContext = context.getApplicationContext();
        helper = new FarmDatabaseHelper(applicationContext);
    }

    public String insert(PlotProfile plot) {
        requireParent(plot);
        SQLiteDatabase db = helper.getWritableDatabase();
        db.beginTransaction();
        try {
            db.insertOrThrow(FarmDatabaseHelper.TABLE_PLOTS, null, values(plot));
            String ownerScope = StandaloneSyncOutbox.currentOwnerScope(applicationContext);
            if (ownerScope != null) StandaloneSyncOutbox.enqueuePlot(db, ownerScope, plot);
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        if (StandaloneSyncOutbox.currentOwnerScope(applicationContext) != null) {
            StandaloneSyncScheduler.syncNow(applicationContext);
        }
        return plot.getPlotId();
    }

    public int update(PlotProfile plot) {
        requireParent(plot);
        SQLiteDatabase db = helper.getWritableDatabase();
        int changed;
        String ownerScope = StandaloneSyncOutbox.currentOwnerScope(applicationContext);
        db.beginTransaction();
        try {
            changed = db.update(
                    FarmDatabaseHelper.TABLE_PLOTS,
                    values(plot),
                    FarmDatabaseHelper.COL_PLOT_ID + " = ?",
                    new String[]{plot.getPlotId()}
            );
            if (changed == 1 && ownerScope != null) {
                StandaloneSyncOutbox.enqueuePlot(db, ownerScope, plot);
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        if (changed == 1 && ownerScope != null) StandaloneSyncScheduler.syncNow(applicationContext);
        return changed;
    }

    public PlotProfile getById(String plotId) {
        if (plotId == null || plotId.trim().isEmpty()) {
            throw new IllegalArgumentException("Plot ID is required.");
        }
        try (Cursor cursor = helper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_PLOTS, null,
                FarmDatabaseHelper.COL_PLOT_ID + " = ?",
                new String[]{plotId.trim()}, null, null, null, "1"
        )) {
            return cursor.moveToFirst() ? fromCursor(cursor) : null;
        }
    }

    public List<PlotProfile> getByFarmId(String farmId) {
        if (farmId == null || farmId.trim().isEmpty()) {
            throw new IllegalArgumentException("Farm ID is required.");
        }
        return query(FarmDatabaseHelper.COL_FARM_ID + " = ?", new String[]{farmId.trim()});
    }

    public List<PlotProfile> getAll() {
        return query(null, null);
    }

    public int delete(String plotId) {
        if (plotId == null || plotId.trim().isEmpty()) {
            throw new IllegalArgumentException("Plot ID is required.");
        }
        SQLiteDatabase db = helper.getWritableDatabase();
        int deleted;
        db.beginTransaction();
        try {
            String farmId = null;
            try (Cursor cursor = db.query(FarmDatabaseHelper.TABLE_PLOTS,
                    new String[]{FarmDatabaseHelper.COL_FARM_ID},
                    FarmDatabaseHelper.COL_PLOT_ID + " = ?",
                    new String[]{plotId.trim()}, null, null, null, "1")) {
                if (cursor.moveToFirst()) farmId = cursor.getString(0);
            }
            if (farmId == null) {
                db.setTransactionSuccessful();
                return 0;
            }
            StandaloneSyncOutbox.enqueuePlotArchive(
                    db, applicationContext, farmId, plotId.trim());
            deleted = db.delete(
                    FarmDatabaseHelper.TABLE_PLOTS,
                    FarmDatabaseHelper.COL_PLOT_ID + " = ?",
                    new String[]{plotId.trim()}
            );
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        if (deleted == 1) StandaloneSyncScheduler.syncNow(applicationContext);
        return deleted;
    }

    private void requireParent(PlotProfile plot) {
        if (plot == null) throw new IllegalArgumentException("Plot profile is required.");
        try (Cursor cursor = helper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_FARMS,
                new String[]{FarmDatabaseHelper.COL_FARM_ID},
                FarmDatabaseHelper.COL_FARM_ID + " = ?",
                new String[]{plot.getFarmId()}, null, null, null, "1"
        )) {
            if (!cursor.moveToFirst()) {
                throw new IllegalArgumentException("Parent farm does not exist.");
            }
        }
    }

    private List<PlotProfile> query(String selection, String[] args) {
        List<PlotProfile> result = new ArrayList<>();
        try (Cursor cursor = helper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_PLOTS, null, selection, args,
                null, null, FarmDatabaseHelper.COL_UPDATED_AT + " DESC"
        )) {
            while (cursor.moveToNext()) result.add(fromCursor(cursor));
        }
        return result;
    }

    static ContentValues values(PlotProfile p) {
        ContentValues v = new ContentValues();
        v.put(FarmDatabaseHelper.COL_PLOT_ID, p.getPlotId());
        v.put(FarmDatabaseHelper.COL_FARM_ID, p.getFarmId());
        v.put(FarmDatabaseHelper.COL_PLOT_NAME, p.getName());
        v.put(FarmDatabaseHelper.COL_GEOMETRY_GEOJSON, p.getGeometryGeoJson());
        v.put(FarmDatabaseHelper.COL_PLOT_AREA_HA, p.getAreaHectares());
        v.put(FarmDatabaseHelper.COL_PLOT_CROP_CODE, p.getCropCode());
        v.put(FarmDatabaseHelper.COL_PLOT_CULTIVAR, p.getCultivar());
        v.put(FarmDatabaseHelper.COL_PLOT_PLANTING_DATE, p.getPlantingDateIso());
        v.put(FarmDatabaseHelper.COL_CROP_STAGE_CODE, p.getCropStageCode());
        v.put(FarmDatabaseHelper.COL_PLOT_SOIL_TYPE, p.getSoilType());
        putNullable(v, FarmDatabaseHelper.COL_PLOT_FC, p.getFieldCapacity());
        putNullable(v, FarmDatabaseHelper.COL_PLOT_WP, p.getWiltingPoint());
        v.put(FarmDatabaseHelper.COL_PLOT_SOIL_SOURCE, p.getSoilParameterSource());
        v.put(FarmDatabaseHelper.COL_PLOT_SOIL_QUALITY, p.getSoilParameterQuality());
        v.put(FarmDatabaseHelper.COL_PLOT_IRRIGATION_METHOD, p.getIrrigationMethod());
        putNullable(v, FarmDatabaseHelper.COL_PLOT_FLOW_RATE, p.getFlowRateM3PerHour());
        putNullable(v, FarmDatabaseHelper.COL_PLOT_EFFICIENCY, p.getApplicationEfficiency());
        v.put(FarmDatabaseHelper.COL_PLOT_CREATED_AT, p.getCreatedAtEpochMillis());
        v.put(FarmDatabaseHelper.COL_UPDATED_AT, p.getUpdatedAtEpochMillis());
        return v;
    }

    private static void putNullable(ContentValues v, String key, Double value) {
        if (value == null) v.putNull(key); else v.put(key, value);
    }

    private static PlotProfile fromCursor(Cursor c) {
        return new PlotProfile(
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_ID)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_FARM_ID)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_NAME)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_GEOMETRY_GEOJSON)),
                c.getDouble(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_AREA_HA)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_CROP_CODE)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_CULTIVAR)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_PLANTING_DATE)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_CROP_STAGE_CODE)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_SOIL_TYPE)),
                nullableDouble(c, FarmDatabaseHelper.COL_PLOT_FC),
                nullableDouble(c, FarmDatabaseHelper.COL_PLOT_WP),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_SOIL_SOURCE)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_SOIL_QUALITY)),
                c.getString(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_IRRIGATION_METHOD)),
                nullableDouble(c, FarmDatabaseHelper.COL_PLOT_FLOW_RATE),
                nullableDouble(c, FarmDatabaseHelper.COL_PLOT_EFFICIENCY),
                c.getLong(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_PLOT_CREATED_AT)),
                c.getLong(c.getColumnIndexOrThrow(FarmDatabaseHelper.COL_UPDATED_AT))
        );
    }

    private static Double nullableDouble(Cursor c, String column) {
        int index = c.getColumnIndexOrThrow(column);
        return c.isNull(index) ? null : c.getDouble(index);
    }

    @Override public void close() { helper.close(); }
}
