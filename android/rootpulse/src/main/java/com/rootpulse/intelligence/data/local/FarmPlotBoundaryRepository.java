package com.rootpulse.intelligence.data.local;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.rootpulse.intelligence.geo.GeoPoint;
import com.rootpulse.intelligence.models.PlotProfile;
import com.rootpulse.intelligence.models.FarmProfile;

/**
 * Atomically persists a farmer-confirmed plot and, only when missing or
 * incomplete, the farm weather anchor derived from that polygon's centroid.
 */
public final class FarmPlotBoundaryRepository implements AutoCloseable {
    private final FarmDatabaseHelper helper;

    public FarmPlotBoundaryRepository(Context context) {
        if (context == null) throw new IllegalArgumentException("Context is required.");
        helper = new FarmDatabaseHelper(context);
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
            }

            db.setTransactionSuccessful();
            return anchorCreated;
        } finally {
            db.endTransaction();
        }
    }

    @Override
    public void close() {
        helper.close();
    }
}
