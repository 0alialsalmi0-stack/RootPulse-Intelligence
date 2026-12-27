package com.rootpulse.intelligence.data.local;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.rootpulse.intelligence.geo.GeoPoint;
import com.rootpulse.intelligence.models.PlotProfile;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.data.remote.StandaloneSyncScheduler;

/**
 * Atomically persists a farmer-confirmed plot and, only when missing or
 * incomplete, the farm weather anchor derived from that polygon's centroid.
 */
public final class FarmPlotBoundaryRepository implements AutoCloseable {
    private final FarmDatabaseHelper helper;
    private final Context applicationContext;
    private final String ownerScopeOverride;

    public FarmPlotBoundaryRepository(Context context) {
        this(context, null);
    }

    FarmPlotBoundaryRepository(Context context, String ownerScopeOverride) {
        if (context == null) throw new IllegalArgumentException("Context is required.");
        applicationContext = context.getApplicationContext();
        this.ownerScopeOverride = ownerScopeOverride;
        helper = new FarmDatabaseHelper(applicationContext);
    }

    /**
     * Saves the plot and optional weather anchor in one SQLite transaction.
     *
     * @return true only when a missing or incomplete farm coordinate pair was repaired.
     */
    public boolean save(
            PlotProfile plot,
            boolean updateExisting,
            GeoPoint weatherAnchorIfMissing
    ) {
        if (plot == null) throw new IllegalArgumentException("Plot profile is required.");
        SQLiteDatabase db = helper.getWritableDatabase();
        String ownerScope = ownerScopeOverride != null
                ? ownerScopeOverride
                : StandaloneSyncOutbox.currentOwnerScope(applicationContext);
        db.beginTransaction();
        boolean anchorCreated = false;
        try {
            boolean coordinatesIncomplete;
            try (Cursor cursor = db.query(
                    FarmDatabaseHelper.TABLE_FARMS,
                    new String[]{FarmDatabaseHelper.COL_LATITUDE,
                            FarmDatabaseHelper.COL_LONGITUDE},
                    FarmDatabaseHelper.COL_FARM_ID + " = ?",
                    new String[]{plot.getFarmId()},
                    null, null, null, "1")) {
                if (!cursor.moveToFirst()) {
                    throw new IllegalArgumentException("Parent farm does not exist.");
                }
                int latIndex = cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_LATITUDE);
                int lonIndex = cursor.getColumnIndexOrThrow(FarmDatabaseHelper.COL_LONGITUDE);
                // A coordinate pair is atomic: one missing component makes the
                // location unusable, so repair both from the confirmed polygon.
                coordinatesIncomplete = cursor.isNull(latIndex) || cursor.isNull(lonIndex);
            }

            if (updateExisting) {
                int updated = db.update(
                        FarmDatabaseHelper.TABLE_PLOTS,
                        PlotRepository.values(plot),
                        FarmDatabaseHelper.COL_PLOT_ID + " = ? AND "
                                + FarmDatabaseHelper.COL_FARM_ID + " = ?",
                        new String[]{plot.getPlotId(), plot.getFarmId()});
                if (updated != 1) {
                    throw new IllegalStateException("لم يتم العثور على القطعة لتحديثها.");
                }
            } else {
                db.insertOrThrow(FarmDatabaseHelper.TABLE_PLOTS, null,
                        PlotRepository.values(plot));
            }

            if (coordinatesIncomplete && weatherAnchorIfMissing != null) {
                ContentValues location = new ContentValues();
                location.put(FarmDatabaseHelper.COL_LATITUDE,
                        weatherAnchorIfMissing.getLatitude());
                location.put(FarmDatabaseHelper.COL_LONGITUDE,
                        weatherAnchorIfMissing.getLongitude());
                location.put(FarmDatabaseHelper.COL_LOCATION_SOURCE,
                        FarmProfile.LOCATION_BOUNDARY_CENTROID);
                int updatedFarm = db.update(
                        FarmDatabaseHelper.TABLE_FARMS,
                        location,
                        FarmDatabaseHelper.COL_FARM_ID + " = ? AND ("
                                + FarmDatabaseHelper.COL_LATITUDE + " IS NULL OR "
                                + FarmDatabaseHelper.COL_LONGITUDE + " IS NULL)",
                        new String[]{plot.getFarmId()});
                if (updatedFarm != 1) {
                    throw new IllegalStateException(
                            "تعذر حفظ مركز حدود القطعة كموقع للمزرعة.");
                }
                anchorCreated = true;
                if (ownerScope != null) {
                    try (Cursor farmCursor = db.query(
                            FarmDatabaseHelper.TABLE_FARMS,
                            null,
                            FarmDatabaseHelper.COL_FARM_ID + " = ?",
                            new String[]{plot.getFarmId()},
                            null, null, null, "1")) {
                        if (!farmCursor.moveToFirst()) {
                            throw new IllegalStateException(
                                    "تعذر تحميل المزرعة لتسجيل تحديث الموقع في المزامنة.");
                        }
                        StandaloneSyncOutbox.enqueueFarm(
                                db, ownerScope, FarmRepository.fromCursor(farmCursor));
                    }
                }
            }

            // This repository writes plots directly so the plot and an optional
            // derived farm centre remain atomic. Mirror both mutations to the
            // account-scoped outbox in the same transaction.
            if (ownerScope != null) {
                StandaloneSyncOutbox.enqueuePlot(db, ownerScope, plot);
            }

            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        if (ownerScope != null && ownerScopeOverride == null) {
            StandaloneSyncScheduler.syncNow(applicationContext);
        }
        return anchorCreated;
    }

    @Override
    public void close() {
        helper.close();
    }
}
