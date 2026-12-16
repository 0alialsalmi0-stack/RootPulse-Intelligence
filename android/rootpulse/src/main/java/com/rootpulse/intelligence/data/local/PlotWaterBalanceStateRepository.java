package com.rootpulse.intelligence.data.local;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.rootpulse.intelligence.models.PlotWaterBalanceState;

import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;

/**
 * Append-only repository for daily bounded root-zone states.
 *
 * A propagated state can only follow the immediately preceding usable day.
 * Gaps and conflicted/incomplete states require an explicit reinitialization
 * with a recorded reason; no implicit carry-forward is allowed.
 */
public final class PlotWaterBalanceStateRepository implements AutoCloseable {
    private final FarmDatabaseHelper helper;

    public PlotWaterBalanceStateRepository(Context context) {
        if (context == null) {
            throw new IllegalArgumentException("Context is required.");
        }
        helper = new FarmDatabaseHelper(context);
    }

    public long insertInitialState(PlotWaterBalanceState state) {
        requireState(state);
        if (!state.isInitialState()) {
            throw new IllegalArgumentException("Initial-state insertion requires an initialization mode.");
        }
        SQLiteDatabase db = helper.getWritableDatabase();
        db.beginTransaction();
        try {
            requirePlotExists(db, state.getPlotId());
            if (getLatestInternal(db, state.getPlotId()) != null) {
                throw new IllegalStateException(
                        "A state already exists for this plot; use explicit reinitialization after a gap."
                );
            }
            long rowId = db.insertOrThrow(
                    FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES,
                    null,
                    values(state)
            );
            db.setTransactionSuccessful();
            return rowId;
        } finally {
            db.endTransaction();
        }
    }

    public long appendNextDayState(PlotWaterBalanceState state) {
        requireState(state);
        if (state.isInitialState()) {
            throw new IllegalArgumentException("A propagated daily state is required.");
        }
        SQLiteDatabase db = helper.getWritableDatabase();
        db.beginTransaction();
        try {
            requirePlotExists(db, state.getPlotId());
            PlotWaterBalanceState latest = getLatestInternal(db, state.getPlotId());
            if (latest == null) {
                throw new IllegalStateException("The plot has no initialized water state.");
            }
            if (!latest.isUsableForNextDay()) {
                throw new IllegalStateException(
                        "The latest water state is incomplete or conflicted; daily progression is blocked."
                );
            }
            String expectedDate = nextDateIso(latest.getStateDateIso());
            if (!expectedDate.equals(state.getStateDateIso())) {
                throw new IllegalArgumentException(
                        "Daily state must be consecutive. Expected " + expectedDate + "."
                );
            }
            long rowId = db.insertOrThrow(
                    FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES,
                    null,
                    values(state)
            );
            db.setTransactionSuccessful();
            return rowId;
        } finally {
            db.endTransaction();
        }
    }

    /**
     * Starts a new conservative state after a missing/conflicted interval.
     * The supplied initial state must contain the same explicit reason.
     */
    public long reinitializeAfterGap(
            PlotWaterBalanceState state,
            String reason
    ) {
        requireState(state);
        if (!state.isInitialState()) {
            throw new IllegalArgumentException("Reinitialization requires an initial-state mode.");
        }
        if (reason == null || reason.trim().isEmpty()) {
            throw new IllegalArgumentException("A reinitialization reason is required.");
        }
        if (!reason.trim().equals(state.getInitializationReason())) {
            throw new IllegalArgumentException(
                    "The state initialization reason must match the reinitialization reason."
            );
        }

        SQLiteDatabase db = helper.getWritableDatabase();
        db.beginTransaction();
        try {
            requirePlotExists(db, state.getPlotId());
            PlotWaterBalanceState latest = getLatestInternal(db, state.getPlotId());
            if (latest == null) {
                throw new IllegalStateException(
                        "Use insertInitialState when the plot has no prior state."
                );
            }
            if (latest.isUsableForNextDay()) {
                throw new IllegalStateException(
                        "Explicit reinitialization is allowed only after an unusable or conflicted state."
                );
            }
            if (state.getStateDateIso().compareTo(latest.getStateDateIso()) <= 0) {
                throw new IllegalArgumentException(
                        "Reinitialized state date must be later than the previous state."
                );
            }
            long rowId = db.insertOrThrow(
                    FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES,
                    null,
                    values(state)
            );
            db.setTransactionSuccessful();
            return rowId;
        } finally {
            db.endTransaction();
        }
    }

    public PlotWaterBalanceState getLatest(String plotId) {
        requirePlotId(plotId);
        return getLatestInternal(helper.getReadableDatabase(), plotId.trim());
    }

    public PlotWaterBalanceState getLatestUsableForNextDay(String plotId) {
        PlotWaterBalanceState latest = getLatest(plotId);
        return latest != null && latest.isUsableForNextDay() ? latest : null;
    }

    public PlotWaterBalanceState getByDate(String plotId, String stateDateIso) {
        requirePlotId(plotId);
        validateDate(stateDateIso);
        try (Cursor cursor = helper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES,
                null,
                FarmDatabaseHelper.COL_STATE_PLOT_ID + " = ? AND "
                        + FarmDatabaseHelper.COL_STATE_DATE + " = ?",
                new String[]{plotId.trim(), stateDateIso},
                null,
                null,
                null,
                "1"
        )) {
            return cursor.moveToFirst() ? fromCursor(cursor) : null;
        }
    }

    public List<PlotWaterBalanceState> getHistory(String plotId, int limit) {
        requirePlotId(plotId);
        if (limit <= 0 || limit > 365) {
            throw new IllegalArgumentException("State history limit must be from 1 to 365.");
        }
        List<PlotWaterBalanceState> result = new ArrayList<>();
        try (Cursor cursor = helper.getReadableDatabase().query(
                FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES,
                null,
                FarmDatabaseHelper.COL_STATE_PLOT_ID + " = ?",
                new String[]{plotId.trim()},
                null,
                null,
                FarmDatabaseHelper.COL_STATE_DATE + " DESC",
                String.valueOf(limit)
        )) {
            while (cursor.moveToNext()) {
                result.add(fromCursor(cursor));
            }
        }
        return result;
    }

    private static void requireState(PlotWaterBalanceState state) {
        if (state == null) {
            throw new IllegalArgumentException("Plot water-balance state is required.");
        }
    }

    private static void requirePlotId(String plotId) {
        if (plotId == null || plotId.trim().isEmpty()) {
            throw new IllegalArgumentException("Plot ID is required.");
        }
    }

    private static void requirePlotExists(SQLiteDatabase db, String plotId) {
        try (Cursor cursor = db.query(
                FarmDatabaseHelper.TABLE_PLOTS,
                new String[]{FarmDatabaseHelper.COL_PLOT_ID},
                FarmDatabaseHelper.COL_PLOT_ID + " = ?",
                new String[]{plotId},
                null,
                null,
                null,
                "1"
        )) {
            if (!cursor.moveToFirst()) {
                throw new IllegalArgumentException("Plot does not exist.");
            }
        }
    }

    private static PlotWaterBalanceState getLatestInternal(
            SQLiteDatabase db,
            String plotId
    ) {
        try (Cursor cursor = db.query(
                FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES,
                null,
                FarmDatabaseHelper.COL_STATE_PLOT_ID + " = ?",
                new String[]{plotId},
                null,
                null,
                FarmDatabaseHelper.COL_STATE_DATE + " DESC",
                "1"
        )) {
            return cursor.moveToFirst() ? fromCursor(cursor) : null;
        }
    }

    private static ContentValues values(PlotWaterBalanceState state) {
        ContentValues values = new ContentValues();
        values.put(FarmDatabaseHelper.COL_STATE_PLOT_ID, state.getPlotId());
        values.put(FarmDatabaseHelper.COL_STATE_DATE, state.getStateDateIso());
        putNullable(values, FarmDatabaseHelper.COL_STATE_DEPLETION_MIN,
                state.getDepletionMinMm());
        putNullable(values, FarmDatabaseHelper.COL_STATE_DEPLETION_MAX,
                state.getDepletionMaxMm());
        putNullable(values, FarmDatabaseHelper.COL_STATE_TAW_MIN,
                state.getTawMinMm());
        putNullable(values, FarmDatabaseHelper.COL_STATE_TAW_MAX,
                state.getTawMaxMm());
        putNullable(values, FarmDatabaseHelper.COL_STATE_RAW_MIN,
                state.getRawMinMm());
        putNullable(values, FarmDatabaseHelper.COL_STATE_RAW_MAX,
                state.getRawMaxMm());
        values.put(FarmDatabaseHelper.COL_STATE_STATUS, state.getStatus().name());
        values.put(FarmDatabaseHelper.COL_STATE_SCENARIO_COUNT, state.getScenarioCount());
        values.put(FarmDatabaseHelper.COL_STATE_VALID_SCENARIO_COUNT,
                state.getValidScenarioCount());
        values.put(FarmDatabaseHelper.COL_STATE_MODEL_VERSION, state.getModelVersion());
        values.put(FarmDatabaseHelper.COL_STATE_PROVENANCE_JSON, state.getProvenanceJson());
        values.put(FarmDatabaseHelper.COL_STATE_INITIALIZATION_MODE,
                state.getInitializationMode().name());
        values.put(FarmDatabaseHelper.COL_STATE_INITIALIZATION_REASON,
                state.getInitializationReason());
        values.put(FarmDatabaseHelper.COL_STATE_SEMANTICS,
                PlotWaterBalanceState.STATE_SEMANTICS);
        values.put(FarmDatabaseHelper.COL_STATE_CREATED_AT, state.getCreatedAtEpochMillis());
        return values;
    }

    private static PlotWaterBalanceState fromCursor(Cursor cursor) {
        String semantics = cursor.getString(cursor.getColumnIndexOrThrow(
                FarmDatabaseHelper.COL_STATE_SEMANTICS
        ));
        if (!PlotWaterBalanceState.STATE_SEMANTICS.equals(semantics)) {
            throw new IllegalStateException(
                    "Stored water-state semantics are unsupported; progression is blocked."
            );
        }
        return PlotWaterBalanceState.restore(
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_STATE_PLOT_ID)),
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_STATE_DATE)),
                nullableDouble(cursor, FarmDatabaseHelper.COL_STATE_DEPLETION_MIN),
                nullableDouble(cursor, FarmDatabaseHelper.COL_STATE_DEPLETION_MAX),
                nullableDouble(cursor, FarmDatabaseHelper.COL_STATE_TAW_MIN),
                nullableDouble(cursor, FarmDatabaseHelper.COL_STATE_TAW_MAX),
                nullableDouble(cursor, FarmDatabaseHelper.COL_STATE_RAW_MIN),
                nullableDouble(cursor, FarmDatabaseHelper.COL_STATE_RAW_MAX),
                PlotWaterBalanceState.Status.valueOf(cursor.getString(
                        cursor.getColumnIndexOrThrow(
                                FarmDatabaseHelper.COL_STATE_STATUS))),
                cursor.getInt(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_STATE_SCENARIO_COUNT)),
                cursor.getInt(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_STATE_VALID_SCENARIO_COUNT)),
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_STATE_MODEL_VERSION)),
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_STATE_PROVENANCE_JSON)),
                PlotWaterBalanceState.InitializationMode.valueOf(cursor.getString(
                        cursor.getColumnIndexOrThrow(
                                FarmDatabaseHelper.COL_STATE_INITIALIZATION_MODE))),
                cursor.getString(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_STATE_INITIALIZATION_REASON)),
                cursor.getLong(cursor.getColumnIndexOrThrow(
                        FarmDatabaseHelper.COL_STATE_CREATED_AT))
        );
    }

    private static void putNullable(ContentValues values, String key, Double value) {
        if (value == null) values.putNull(key); else values.put(key, value);
    }

    private static Double nullableDouble(Cursor cursor, String column) {
        int index = cursor.getColumnIndexOrThrow(column);
        return cursor.isNull(index) ? null : cursor.getDouble(index);
    }

    private static String nextDateIso(String dateIso) {
        validateDate(dateIso);
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        format.setLenient(false);
        format.setTimeZone(TimeZone.getTimeZone("UTC"));
        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(dateIso, position);
        if (parsed == null || position.getIndex() != dateIso.length()) {
            throw new IllegalArgumentException("State date must use yyyy-MM-dd.");
        }
        Calendar calendar = Calendar.getInstance(TimeZone.getTimeZone("UTC"), Locale.ROOT);
        calendar.setTime(parsed);
        calendar.add(Calendar.DAY_OF_MONTH, 1);
        return format.format(calendar.getTime());
    }

    private static void validateDate(String value) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException("State date is required.");
        }
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        format.setLenient(false);
        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(value, position);
        if (parsed == null || position.getIndex() != value.length()) {
            throw new IllegalArgumentException("State date must use yyyy-MM-dd.");
        }
    }

    @Override
    public void close() {
        helper.close();
    }
}
