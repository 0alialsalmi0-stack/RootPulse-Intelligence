package com.rootpulse.intelligence.data.local;

import android.content.Context;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import com.rootpulse.integration.GatewayRemoteIdMap;
import com.rootpulse.integration.GatewaySyncOutbox;

/** Offline-first local database with explicit, non-destructive migrations. */
public final class FarmDatabaseHelper extends SQLiteOpenHelper {
    public static final String DATABASE_NAME = "rootpulse_local.db";
    public static final int DATABASE_VERSION = 8;

    public static final String TABLE_FARMS = "farm_profiles";
    public static final String COL_FARM_ID = "farm_id";
    public static final String COL_NAME = "name";
    public static final String COL_LATITUDE = "latitude";
    public static final String COL_LONGITUDE = "longitude";
    public static final String COL_AREA_HA = "area_hectares";
    public static final String COL_CROP_CODE = "crop_code";
    public static final String COL_CULTIVAR = "cultivar";
    public static final String COL_PLANTING_DATE = "planting_date_iso";
    public static final String COL_SOIL_TYPE = "soil_type";
    public static final String COL_FIELD_CAPACITY = "field_capacity";
    public static final String COL_WILTING_POINT = "wilting_point";
    public static final String COL_SOIL_PARAMETER_SOURCE = "soil_parameter_source";
    public static final String COL_SOIL_PARAMETER_QUALITY = "soil_parameter_quality";
    public static final String COL_IRRIGATION_METHOD = "irrigation_method";
    public static final String COL_WATER_SOURCE = "water_source";
    public static final String COL_FLOW_RATE = "flow_rate_m3_per_hour";
    public static final String COL_APPLICATION_EFFICIENCY = "application_efficiency";
    public static final String COL_LOCATION_SOURCE = "location_source";
    public static final String COL_CREATED_AT = "created_at_epoch_ms";

    public static final String TABLE_PLOTS = "farm_plots";
    public static final String COL_PLOT_ID = "plot_id";
    public static final String COL_PLOT_NAME = "plot_name";
    public static final String COL_GEOMETRY_GEOJSON = "geometry_geojson";
    public static final String COL_PLOT_AREA_HA = "plot_area_hectares";
    public static final String COL_PLOT_CROP_CODE = "plot_crop_code";
    public static final String COL_PLOT_CULTIVAR = "plot_cultivar";
    public static final String COL_PLOT_PLANTING_DATE = "plot_planting_date_iso";
    public static final String COL_CROP_STAGE_CODE = "crop_stage_code";
    public static final String COL_PLOT_SOIL_TYPE = "plot_soil_type";
    public static final String COL_PLOT_FC = "plot_field_capacity";
    public static final String COL_PLOT_WP = "plot_wilting_point";
    public static final String COL_PLOT_SOIL_SOURCE = "plot_soil_parameter_source";
    public static final String COL_PLOT_SOIL_QUALITY = "plot_soil_parameter_quality";
    public static final String COL_PLOT_IRRIGATION_METHOD = "plot_irrigation_method";
    public static final String COL_PLOT_FLOW_RATE = "plot_flow_rate_m3_per_hour";
    public static final String COL_PLOT_EFFICIENCY = "plot_application_efficiency";
    public static final String COL_PLOT_CREATED_AT = "plot_created_at_epoch_ms";
    public static final String COL_UPDATED_AT = "updated_at_epoch_ms";

    public static final String TABLE_OPERATIONS = "farm_operations";
    public static final String COL_OPERATION_ID = "operation_id";
    public static final String COL_OPERATION_FARM_ID = "farm_id";
    public static final String COL_OPERATION_TYPE = "operation_type";
    public static final String COL_OPERATION_OCCURRED_AT = "occurred_at_epoch_ms";
    public static final String COL_OPERATION_WATER_DEPTH_MM = "water_depth_mm";
    public static final String COL_OPERATION_QUANTITY_BASIS = "quantity_basis";
    public static final String COL_OPERATION_SOURCE = "source_description";
    public static final String COL_OPERATION_NOTES = "notes";
    public static final String COL_OPERATION_CREATED_AT = "created_at_epoch_ms";

    public static final String COL_OPERATION_PLOT_ID = "plot_id";

    public static final String TABLE_PLOT_WATER_BALANCE_STATES = "plot_water_balance_states";
    public static final String COL_STATE_PLOT_ID = "plot_id";
    public static final String COL_STATE_DATE = "state_date_iso";
    public static final String COL_STATE_DEPLETION_MIN = "depletion_min_mm";
    public static final String COL_STATE_DEPLETION_MAX = "depletion_max_mm";
    public static final String COL_STATE_TAW_MIN = "taw_min_mm";
    public static final String COL_STATE_TAW_MAX = "taw_max_mm";
    public static final String COL_STATE_RAW_MIN = "raw_min_mm";
    public static final String COL_STATE_RAW_MAX = "raw_max_mm";
    public static final String COL_STATE_STATUS = "state_status";
    public static final String COL_STATE_SCENARIO_COUNT = "scenario_count";
    public static final String COL_STATE_VALID_SCENARIO_COUNT = "valid_scenario_count";
    public static final String COL_STATE_MODEL_VERSION = "model_version";
    public static final String COL_STATE_PROVENANCE_JSON = "provenance_json";
    public static final String COL_STATE_INITIALIZATION_MODE = "initialization_mode";
    public static final String COL_STATE_INITIALIZATION_REASON = "initialization_reason";
    public static final String COL_STATE_SEMANTICS = "state_semantics";
    public static final String COL_STATE_CREATED_AT = "created_at_epoch_ms";

    public FarmDatabaseHelper(Context context) {
        super(context.getApplicationContext(), DATABASE_NAME, null, DATABASE_VERSION);
    }

    @Override
    public void onConfigure(SQLiteDatabase db) {
        super.onConfigure(db);
        db.setForeignKeyConstraintsEnabled(true);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        createFarmProfilesTable(db, false);
        createPlotsTable(db);
        createOperationsTable(db);
        createPlotWaterBalanceStatesTable(db);
        GatewaySyncOutbox.installSchema(db);
        GatewayRemoteIdMap.installSchema(db);
    }

    static void createFarmProfilesTable(SQLiteDatabase db, boolean requireArea) {
        db.execSQL(
                "CREATE TABLE " + TABLE_FARMS + " ("
                        + COL_FARM_ID + " TEXT PRIMARY KEY NOT NULL, "
                        + COL_NAME + " TEXT NOT NULL, "
                        + COL_LATITUDE + " REAL NULL, "
                        + COL_LONGITUDE + " REAL NULL, "
                        + COL_AREA_HA + (requireArea ? " REAL NOT NULL CHECK (" + COL_AREA_HA
                        + " > 0), " : " REAL NULL CHECK (" + COL_AREA_HA
                        + " IS NULL OR " + COL_AREA_HA + " > 0), ")
                        + COL_CROP_CODE + " TEXT NOT NULL, "
                        + COL_CULTIVAR + " TEXT NULL, "
                        + COL_PLANTING_DATE + " TEXT NULL, "
                        + COL_SOIL_TYPE + " TEXT NULL, "
                        + COL_FIELD_CAPACITY + " REAL NULL, "
                        + COL_WILTING_POINT + " REAL NULL, "
                        + COL_SOIL_PARAMETER_SOURCE + " TEXT NOT NULL DEFAULT '', "
                        + COL_SOIL_PARAMETER_QUALITY + " TEXT NOT NULL DEFAULT 'UNKNOWN', "
                        + COL_IRRIGATION_METHOD + " TEXT NULL, "
                        + COL_WATER_SOURCE + " TEXT NOT NULL DEFAULT '', "
                        + COL_FLOW_RATE + " REAL NULL, "
                        + COL_APPLICATION_EFFICIENCY + " REAL NULL, "
                        + COL_LOCATION_SOURCE + " TEXT NOT NULL, "
                        + COL_CREATED_AT + " INTEGER NOT NULL, "
                        + "CHECK ((" + COL_LATITUDE + " IS NULL AND " + COL_LONGITUDE
                        + " IS NULL) OR (" + COL_LATITUDE + " IS NOT NULL AND "
                        + COL_LONGITUDE + " IS NOT NULL AND " + COL_LATITUDE
                        + " BETWEEN -90 AND 90 AND " + COL_LONGITUDE
                        + " BETWEEN -180 AND 180)), "
                        + "CHECK ((" + COL_FIELD_CAPACITY + " IS NULL AND "
                        + COL_WILTING_POINT + " IS NULL) OR (" + COL_FIELD_CAPACITY
                        + " IS NOT NULL AND " + COL_WILTING_POINT + " IS NOT NULL AND "
                        + COL_FIELD_CAPACITY + " > " + COL_WILTING_POINT + " AND "
                        + COL_FIELD_CAPACITY + " <= 1 AND " + COL_WILTING_POINT + " >= 0)), "
                        + "CHECK (" + COL_APPLICATION_EFFICIENCY + " IS NULL OR ("
                        + COL_APPLICATION_EFFICIENCY + " > 0 AND "
                        + COL_APPLICATION_EFFICIENCY + " <= 1)), "
                        + "CHECK (" + COL_FLOW_RATE + " IS NULL OR ("
                        + COL_FLOW_RATE + " > 0 AND " + COL_FLOW_RATE + " <= 1000000.0))"
                        + ")"
        );
        db.execSQL("CREATE INDEX idx_farm_profiles_crop ON "
                + TABLE_FARMS + "(" + COL_CROP_CODE + ")");
    }

    static void createOperationsTable(SQLiteDatabase db) {
        db.execSQL(
                "CREATE TABLE IF NOT EXISTS " + TABLE_OPERATIONS + " ("
                        + COL_OPERATION_ID + " TEXT PRIMARY KEY NOT NULL, "
                        + COL_OPERATION_FARM_ID + " TEXT NOT NULL, "
                        + COL_OPERATION_PLOT_ID + " TEXT NULL, "
                        + COL_OPERATION_TYPE + " TEXT NOT NULL, "
                        + COL_OPERATION_OCCURRED_AT + " INTEGER NOT NULL, "
                        + COL_OPERATION_WATER_DEPTH_MM + " REAL NULL, "
                        + COL_OPERATION_QUANTITY_BASIS + " TEXT NOT NULL, "
                        + COL_OPERATION_SOURCE + " TEXT NOT NULL DEFAULT '', "
                        + COL_OPERATION_NOTES + " TEXT NOT NULL DEFAULT '', "
                        + COL_OPERATION_CREATED_AT + " INTEGER NOT NULL, "
                        + "CHECK (" + COL_OPERATION_TYPE
                        + " IN ('IRRIGATION', 'OBSERVED_RAINFALL', 'FIELD_OBSERVATION')), "
                        + "CHECK (" + COL_OPERATION_WATER_DEPTH_MM
                        + " IS NULL OR (" + COL_OPERATION_WATER_DEPTH_MM
                        + " > 0 AND " + COL_OPERATION_WATER_DEPTH_MM + " <= 10000)), "
                        + "CHECK (" + COL_OPERATION_QUANTITY_BASIS
                        + " IN ('MEASURED', 'ESTIMATED', 'NOT_QUANTIFIED')), "
                        + "CHECK (" + COL_OPERATION_TYPE + " != 'FIELD_OBSERVATION' OR ("
                        + COL_OPERATION_WATER_DEPTH_MM + " IS NULL AND "
                        + COL_OPERATION_QUANTITY_BASIS + " = 'NOT_QUANTIFIED' AND "
                        + "length(trim(" + COL_OPERATION_NOTES + ")) > 0)), "
                        + "CHECK (" + COL_OPERATION_TYPE + " != 'OBSERVED_RAINFALL' OR ("
                        + COL_OPERATION_WATER_DEPTH_MM + " IS NOT NULL AND "
                        + COL_OPERATION_QUANTITY_BASIS
                        + " IN ('MEASURED', 'ESTIMATED') AND "
                        + "length(trim(" + COL_OPERATION_SOURCE + ")) > 0)), "
                        + "CHECK (" + COL_OPERATION_TYPE + " != 'IRRIGATION' OR (("
                        + COL_OPERATION_WATER_DEPTH_MM + " IS NULL AND "
                        + COL_OPERATION_QUANTITY_BASIS + " = 'NOT_QUANTIFIED') OR ("
                        + COL_OPERATION_WATER_DEPTH_MM + " IS NOT NULL AND "
                        + COL_OPERATION_QUANTITY_BASIS
                        + " IN ('MEASURED', 'ESTIMATED') AND "
                        + "length(trim(" + COL_OPERATION_SOURCE + ")) > 0))), "
                        + "FOREIGN KEY (" + COL_OPERATION_FARM_ID + ") REFERENCES "
                        + TABLE_FARMS + "(" + COL_FARM_ID + ") ON DELETE CASCADE, "
                        + "FOREIGN KEY (" + COL_OPERATION_PLOT_ID + ") REFERENCES "
                        + TABLE_PLOTS + "(" + COL_PLOT_ID + ") ON DELETE CASCADE"
                        + ")"
        );
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_farm_operations_parent_date ON "
                + TABLE_OPERATIONS + "(" + COL_OPERATION_FARM_ID + ", "
                + COL_OPERATION_OCCURRED_AT + " DESC)");
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_farm_operations_plot_date ON "
                + TABLE_OPERATIONS + "(" + COL_OPERATION_PLOT_ID + ", "
                + COL_OPERATION_OCCURRED_AT + " DESC)");
    }

    static void createPlotsTable(SQLiteDatabase db) {
        db.execSQL(
                "CREATE TABLE IF NOT EXISTS " + TABLE_PLOTS + " ("
                        + COL_PLOT_ID + " TEXT PRIMARY KEY NOT NULL, "
                        + COL_FARM_ID + " TEXT NOT NULL, "
                        + COL_PLOT_NAME + " TEXT NOT NULL, "
                        + COL_GEOMETRY_GEOJSON + " TEXT NOT NULL, "
                        + COL_PLOT_AREA_HA + " REAL NOT NULL CHECK (" + COL_PLOT_AREA_HA + " > 0), "
                        + COL_PLOT_CROP_CODE + " TEXT NOT NULL, "
                        + COL_PLOT_CULTIVAR + " TEXT NOT NULL DEFAULT '', "
                        + COL_PLOT_PLANTING_DATE + " TEXT NOT NULL DEFAULT '', "
                        + COL_CROP_STAGE_CODE + " TEXT NOT NULL DEFAULT '', "
                        + COL_PLOT_SOIL_TYPE + " TEXT NOT NULL DEFAULT '', "
                        + COL_PLOT_FC + " REAL NULL, "
                        + COL_PLOT_WP + " REAL NULL, "
                        + COL_PLOT_SOIL_SOURCE + " TEXT NOT NULL DEFAULT '', "
                        + COL_PLOT_SOIL_QUALITY + " TEXT NOT NULL DEFAULT 'UNKNOWN', "
                        + COL_PLOT_IRRIGATION_METHOD + " TEXT NOT NULL DEFAULT '', "
                        + COL_PLOT_FLOW_RATE + " REAL NULL, "
                        + COL_PLOT_EFFICIENCY + " REAL NULL, "
                        + COL_PLOT_CREATED_AT + " INTEGER NOT NULL, "
                        + COL_UPDATED_AT + " INTEGER NOT NULL, "
                        + "CHECK ((" + COL_PLOT_FC + " IS NULL AND " + COL_PLOT_WP
                        + " IS NULL) OR (" + COL_PLOT_FC + " IS NOT NULL AND "
                        + COL_PLOT_WP + " IS NOT NULL AND " + COL_PLOT_FC + " > "
                        + COL_PLOT_WP + " AND " + COL_PLOT_FC + " <= 1 AND "
                        + COL_PLOT_WP + " >= 0)), "
                        + "CHECK (" + COL_PLOT_EFFICIENCY + " IS NULL OR ("
                        + COL_PLOT_EFFICIENCY + " > 0 AND " + COL_PLOT_EFFICIENCY + " <= 1)), "
                        + "CHECK (" + COL_PLOT_FLOW_RATE + " IS NULL OR ("
                        + COL_PLOT_FLOW_RATE + " > 0 AND " + COL_PLOT_FLOW_RATE + " <= 1000000.0)), "
                        + "FOREIGN KEY (" + COL_FARM_ID + ") REFERENCES "
                        + TABLE_FARMS + "(" + COL_FARM_ID + ") ON DELETE CASCADE"
                        + ")"
        );
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_farm_plots_parent "
                + "ON " + TABLE_PLOTS + "(" + COL_FARM_ID + ")");
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_farm_plots_crop "
                + "ON " + TABLE_PLOTS + "(" + COL_PLOT_CROP_CODE + ")");
    }

    static void createPlotWaterBalanceStatesTable(SQLiteDatabase db) {
        db.execSQL(
                "CREATE TABLE IF NOT EXISTS " + TABLE_PLOT_WATER_BALANCE_STATES + " ("
                        + COL_STATE_PLOT_ID + " TEXT NOT NULL, "
                        + COL_STATE_DATE + " TEXT NOT NULL, "
                        + COL_STATE_DEPLETION_MIN + " REAL NULL, "
                        + COL_STATE_DEPLETION_MAX + " REAL NULL, "
                        + COL_STATE_TAW_MIN + " REAL NULL, "
                        + COL_STATE_TAW_MAX + " REAL NULL, "
                        + COL_STATE_RAW_MIN + " REAL NULL, "
                        + COL_STATE_RAW_MAX + " REAL NULL, "
                        + COL_STATE_STATUS + " TEXT NOT NULL, "
                        + COL_STATE_SCENARIO_COUNT + " INTEGER NOT NULL CHECK ("
                        + COL_STATE_SCENARIO_COUNT + " >= 0), "
                        + COL_STATE_VALID_SCENARIO_COUNT + " INTEGER NOT NULL CHECK ("
                        + COL_STATE_VALID_SCENARIO_COUNT + " >= 0 AND "
                        + COL_STATE_VALID_SCENARIO_COUNT + " <= "
                        + COL_STATE_SCENARIO_COUNT + "), "
                        + COL_STATE_MODEL_VERSION + " TEXT NOT NULL, "
                        + COL_STATE_PROVENANCE_JSON + " TEXT NOT NULL CHECK (length(trim("
                        + COL_STATE_PROVENANCE_JSON + ")) > 0), "
                        + COL_STATE_INITIALIZATION_MODE + " TEXT NOT NULL CHECK ("
                        + COL_STATE_INITIALIZATION_MODE
                        + " IN ('MEASURED_SENSOR', 'LOCALLY_VALIDATED', "
                        + "'PHYSICAL_ENVELOPE', 'MODEL_SPINUP', 'PROPAGATED')), "
                        + COL_STATE_INITIALIZATION_REASON + " TEXT NOT NULL DEFAULT '', "
                        + COL_STATE_SEMANTICS + " TEXT NOT NULL DEFAULT "
                        + "'END_OF_DAY_AFTER_ACTUAL_INPUTS_BEFORE_RECOMMENDED_REFILL', "
                        + COL_STATE_CREATED_AT + " INTEGER NOT NULL CHECK ("
                        + COL_STATE_CREATED_AT + " > 0), "
                        + "CHECK (length(trim(" + COL_STATE_DATE + ")) = 10), "
                        + "CHECK ((" + COL_STATE_DEPLETION_MIN + " IS NULL AND "
                        + COL_STATE_DEPLETION_MAX + " IS NULL) OR ("
                        + COL_STATE_DEPLETION_MIN + " IS NOT NULL AND "
                        + COL_STATE_DEPLETION_MAX + " IS NOT NULL AND "
                        + COL_STATE_DEPLETION_MIN + " >= 0 AND "
                        + COL_STATE_DEPLETION_MAX + " >= "
                        + COL_STATE_DEPLETION_MIN + ")), "
                        + "CHECK ((" + COL_STATE_TAW_MIN + " IS NULL AND "
                        + COL_STATE_TAW_MAX + " IS NULL) OR ("
                        + COL_STATE_TAW_MIN + " IS NOT NULL AND "
                        + COL_STATE_TAW_MAX + " IS NOT NULL AND "
                        + COL_STATE_TAW_MIN + " > 0 AND "
                        + COL_STATE_TAW_MAX + " >= " + COL_STATE_TAW_MIN + ")), "
                        + "CHECK ((" + COL_STATE_RAW_MIN + " IS NULL AND "
                        + COL_STATE_RAW_MAX + " IS NULL) OR ("
                        + COL_STATE_RAW_MIN + " IS NOT NULL AND "
                        + COL_STATE_RAW_MAX + " IS NOT NULL AND "
                        + COL_STATE_RAW_MIN + " >= 0 AND "
                        + COL_STATE_RAW_MAX + " >= " + COL_STATE_RAW_MIN + ")), "
                        + "CHECK (" + COL_STATE_STATUS
                        + " IN ('IRRIGATION_TRIGGERED_ACROSS_GRID', "
                        + "'NO_IRRIGATION_TRIGGER_ACROSS_GRID', "
                        + "'UNCERTAIN_OR_INCOMPLETE_RANGE', 'INCOMPLETE', 'CONFLICTED')), "
                        + "CHECK (" + COL_STATE_DEPLETION_MAX + " IS NULL OR "
                        + COL_STATE_TAW_MAX + " IS NULL OR "
                        + COL_STATE_DEPLETION_MAX + " <= " + COL_STATE_TAW_MAX + "), "
                        + "CHECK (" + COL_STATE_RAW_MAX + " IS NULL OR "
                        + COL_STATE_TAW_MAX + " IS NULL OR "
                        + COL_STATE_RAW_MAX + " <= " + COL_STATE_TAW_MAX + "), "
                        + "CHECK (" + COL_STATE_STATUS
                        + " NOT IN ('IRRIGATION_TRIGGERED_ACROSS_GRID', "
                        + "'NO_IRRIGATION_TRIGGER_ACROSS_GRID') OR ("
                        + COL_STATE_DEPLETION_MIN + " IS NOT NULL AND "
                        + COL_STATE_TAW_MIN + " IS NOT NULL AND "
                        + COL_STATE_VALID_SCENARIO_COUNT + " > 0)), "
                        + "PRIMARY KEY (" + COL_STATE_PLOT_ID + ", " + COL_STATE_DATE + "), "
                        + "FOREIGN KEY (" + COL_STATE_PLOT_ID + ") REFERENCES "
                        + TABLE_PLOTS + "(" + COL_PLOT_ID + ") ON DELETE CASCADE"
                        + ")"
        );
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_plot_water_balance_state_date ON "
                + TABLE_PLOT_WATER_BALANCE_STATES + "(" + COL_STATE_PLOT_ID + ", "
                + COL_STATE_DATE + " DESC)");
    }

    /**
     * Rebuilds the local relation family to make farm-level area nullable.
     * Plot area remains required and is calculated from validated WGS84 geometry.
     *
     * The rebuild is atomic under SQLiteOpenHelper's upgrade transaction. Child
     * rows are copied to temporary tables before the old parent/child tables are
     * dropped, then restored in FK order. No data is replaced by a guessed area.
     */
    static void migrateFarmAreaToNullable(SQLiteDatabase db) {
        if (!hasColumns(db, TABLE_FARMS, new String[]{
                COL_FARM_ID, COL_NAME, COL_LATITUDE, COL_LONGITUDE, COL_AREA_HA,
                COL_CROP_CODE, COL_CULTIVAR, COL_PLANTING_DATE, COL_SOIL_TYPE,
                COL_FIELD_CAPACITY, COL_WILTING_POINT, COL_SOIL_PARAMETER_SOURCE,
                COL_SOIL_PARAMETER_QUALITY, COL_IRRIGATION_METHOD, COL_WATER_SOURCE,
                COL_FLOW_RATE, COL_APPLICATION_EFFICIENCY, COL_LOCATION_SOURCE,
                COL_CREATED_AT
        }) || !hasColumns(db, TABLE_PLOTS, new String[]{
                COL_PLOT_ID, COL_FARM_ID, COL_PLOT_NAME, COL_GEOMETRY_GEOJSON,
                COL_PLOT_AREA_HA, COL_PLOT_CROP_CODE, COL_PLOT_CULTIVAR,
                COL_PLOT_PLANTING_DATE, COL_CROP_STAGE_CODE, COL_PLOT_SOIL_TYPE,
                COL_PLOT_FC, COL_PLOT_WP, COL_PLOT_SOIL_SOURCE, COL_PLOT_SOIL_QUALITY,
                COL_PLOT_IRRIGATION_METHOD, COL_PLOT_FLOW_RATE, COL_PLOT_EFFICIENCY,
                COL_PLOT_CREATED_AT, COL_UPDATED_AT
        }) || !hasColumns(db, TABLE_OPERATIONS, new String[]{
                COL_OPERATION_ID, COL_OPERATION_FARM_ID, COL_OPERATION_PLOT_ID,
                COL_OPERATION_TYPE, COL_OPERATION_OCCURRED_AT,
                COL_OPERATION_WATER_DEPTH_MM, COL_OPERATION_QUANTITY_BASIS,
                COL_OPERATION_SOURCE, COL_OPERATION_NOTES, COL_OPERATION_CREATED_AT
        }) || !hasColumns(db, TABLE_PLOT_WATER_BALANCE_STATES, new String[]{
                COL_STATE_PLOT_ID, COL_STATE_DATE, COL_STATE_DEPLETION_MIN,
                COL_STATE_DEPLETION_MAX, COL_STATE_TAW_MIN, COL_STATE_TAW_MAX,
                COL_STATE_RAW_MIN, COL_STATE_RAW_MAX, COL_STATE_STATUS,
                COL_STATE_SCENARIO_COUNT, COL_STATE_VALID_SCENARIO_COUNT,
                COL_STATE_MODEL_VERSION, COL_STATE_PROVENANCE_JSON,
                COL_STATE_INITIALIZATION_MODE, COL_STATE_INITIALIZATION_REASON,
                COL_STATE_SEMANTICS, COL_STATE_CREATED_AT
        })) {
            // Some very early development/test databases used deliberately
            // partial schemas. Do not destructively reinterpret them as v7.
            return;
        }

        db.execSQL("CREATE TEMP TABLE rootpulse_v8_farms AS SELECT * FROM "
                + TABLE_FARMS);
        db.execSQL("CREATE TEMP TABLE rootpulse_v8_plots AS SELECT * FROM "
                + TABLE_PLOTS);
        db.execSQL("CREATE TEMP TABLE rootpulse_v8_operations AS SELECT * FROM "
                + TABLE_OPERATIONS);
        db.execSQL("CREATE TEMP TABLE rootpulse_v8_water_balance AS SELECT * FROM "
                + TABLE_PLOT_WATER_BALANCE_STATES);

        // Drop dependent tables before the parent to respect enabled FK checks.
        db.execSQL("DROP TABLE " + TABLE_PLOT_WATER_BALANCE_STATES);
        db.execSQL("DROP TABLE " + TABLE_OPERATIONS);
        db.execSQL("DROP TABLE " + TABLE_PLOTS);
        db.execSQL("DROP TABLE " + TABLE_FARMS);

        createFarmProfilesTable(db, false);
        createPlotsTable(db);
        createOperationsTable(db);
        createPlotWaterBalanceStatesTable(db);

        db.execSQL("INSERT INTO " + TABLE_FARMS + " ("
                + COL_FARM_ID + ", " + COL_NAME + ", " + COL_LATITUDE + ", "
                + COL_LONGITUDE + ", " + COL_AREA_HA + ", " + COL_CROP_CODE + ", "
                + COL_CULTIVAR + ", " + COL_PLANTING_DATE + ", " + COL_SOIL_TYPE + ", "
                + COL_FIELD_CAPACITY + ", " + COL_WILTING_POINT + ", "
                + COL_SOIL_PARAMETER_SOURCE + ", " + COL_SOIL_PARAMETER_QUALITY + ", "
                + COL_IRRIGATION_METHOD + ", " + COL_WATER_SOURCE + ", "
                + COL_FLOW_RATE + ", " + COL_APPLICATION_EFFICIENCY + ", "
                + COL_LOCATION_SOURCE + ", " + COL_CREATED_AT + ") "
                + "SELECT " + COL_FARM_ID + ", " + COL_NAME + ", " + COL_LATITUDE + ", "
                + COL_LONGITUDE + ", " + COL_AREA_HA + ", " + COL_CROP_CODE + ", "
                + COL_CULTIVAR + ", " + COL_PLANTING_DATE + ", " + COL_SOIL_TYPE + ", "
                + COL_FIELD_CAPACITY + ", " + COL_WILTING_POINT + ", "
                + COL_SOIL_PARAMETER_SOURCE + ", " + COL_SOIL_PARAMETER_QUALITY + ", "
                + COL_IRRIGATION_METHOD + ", " + COL_WATER_SOURCE + ", "
                + COL_FLOW_RATE + ", " + COL_APPLICATION_EFFICIENCY + ", "
                + COL_LOCATION_SOURCE + ", " + COL_CREATED_AT
                + " FROM rootpulse_v8_farms");
        db.execSQL("INSERT INTO " + TABLE_PLOTS + " ("
                + COL_PLOT_ID + ", " + COL_FARM_ID + ", " + COL_PLOT_NAME + ", "
                + COL_GEOMETRY_GEOJSON + ", " + COL_PLOT_AREA_HA + ", "
                + COL_PLOT_CROP_CODE + ", " + COL_PLOT_CULTIVAR + ", "
                + COL_PLOT_PLANTING_DATE + ", " + COL_CROP_STAGE_CODE + ", "
                + COL_PLOT_SOIL_TYPE + ", " + COL_PLOT_FC + ", " + COL_PLOT_WP + ", "
                + COL_PLOT_SOIL_SOURCE + ", " + COL_PLOT_SOIL_QUALITY + ", "
                + COL_PLOT_IRRIGATION_METHOD + ", " + COL_PLOT_FLOW_RATE + ", "
                + COL_PLOT_EFFICIENCY + ", " + COL_PLOT_CREATED_AT + ", "
                + COL_UPDATED_AT + ") SELECT " + COL_PLOT_ID + ", " + COL_FARM_ID
                + ", " + COL_PLOT_NAME + ", " + COL_GEOMETRY_GEOJSON + ", "
                + COL_PLOT_AREA_HA + ", " + COL_PLOT_CROP_CODE + ", "
                + COL_PLOT_CULTIVAR + ", " + COL_PLOT_PLANTING_DATE + ", "
                + COL_CROP_STAGE_CODE + ", " + COL_PLOT_SOIL_TYPE + ", "
                + COL_PLOT_FC + ", " + COL_PLOT_WP + ", " + COL_PLOT_SOIL_SOURCE
                + ", " + COL_PLOT_SOIL_QUALITY + ", " + COL_PLOT_IRRIGATION_METHOD
                + ", " + COL_PLOT_FLOW_RATE + ", " + COL_PLOT_EFFICIENCY + ", "
                + COL_PLOT_CREATED_AT + ", " + COL_UPDATED_AT
                + " FROM rootpulse_v8_plots");
        db.execSQL("INSERT INTO " + TABLE_OPERATIONS + " ("
                + COL_OPERATION_ID + ", " + COL_OPERATION_FARM_ID + ", "
                + COL_OPERATION_PLOT_ID + ", " + COL_OPERATION_TYPE + ", "
                + COL_OPERATION_OCCURRED_AT + ", " + COL_OPERATION_WATER_DEPTH_MM + ", "
                + COL_OPERATION_QUANTITY_BASIS + ", " + COL_OPERATION_SOURCE + ", "
                + COL_OPERATION_NOTES + ", " + COL_OPERATION_CREATED_AT + ") SELECT "
                + COL_OPERATION_ID + ", " + COL_OPERATION_FARM_ID + ", "
                + COL_OPERATION_PLOT_ID + ", " + COL_OPERATION_TYPE + ", "
                + COL_OPERATION_OCCURRED_AT + ", " + COL_OPERATION_WATER_DEPTH_MM + ", "
                + COL_OPERATION_QUANTITY_BASIS + ", " + COL_OPERATION_SOURCE + ", "
                + COL_OPERATION_NOTES + ", " + COL_OPERATION_CREATED_AT
                + " FROM rootpulse_v8_operations");
        db.execSQL("INSERT INTO " + TABLE_PLOT_WATER_BALANCE_STATES + " ("
                + COL_STATE_PLOT_ID + ", " + COL_STATE_DATE + ", "
                + COL_STATE_DEPLETION_MIN + ", " + COL_STATE_DEPLETION_MAX + ", "
                + COL_STATE_TAW_MIN + ", " + COL_STATE_TAW_MAX + ", "
                + COL_STATE_RAW_MIN + ", " + COL_STATE_RAW_MAX + ", "
                + COL_STATE_STATUS + ", " + COL_STATE_SCENARIO_COUNT + ", "
                + COL_STATE_VALID_SCENARIO_COUNT + ", " + COL_STATE_MODEL_VERSION + ", "
                + COL_STATE_PROVENANCE_JSON + ", " + COL_STATE_INITIALIZATION_MODE + ", "
                + COL_STATE_INITIALIZATION_REASON + ", " + COL_STATE_SEMANTICS + ", "
                + COL_STATE_CREATED_AT + ") SELECT " + COL_STATE_PLOT_ID + ", "
                + COL_STATE_DATE + ", " + COL_STATE_DEPLETION_MIN + ", "
                + COL_STATE_DEPLETION_MAX + ", " + COL_STATE_TAW_MIN + ", "
                + COL_STATE_TAW_MAX + ", " + COL_STATE_RAW_MIN + ", "
                + COL_STATE_RAW_MAX + ", " + COL_STATE_STATUS + ", "
                + COL_STATE_SCENARIO_COUNT + ", " + COL_STATE_VALID_SCENARIO_COUNT
                + ", " + COL_STATE_MODEL_VERSION + ", " + COL_STATE_PROVENANCE_JSON
                + ", " + COL_STATE_INITIALIZATION_MODE + ", "
                + COL_STATE_INITIALIZATION_REASON + ", " + COL_STATE_SEMANTICS
                + ", " + COL_STATE_CREATED_AT
                + " FROM rootpulse_v8_water_balance");

        db.execSQL("DROP TABLE rootpulse_v8_water_balance");
        db.execSQL("DROP TABLE rootpulse_v8_operations");
        db.execSQL("DROP TABLE rootpulse_v8_plots");
        db.execSQL("DROP TABLE rootpulse_v8_farms");

        try (android.database.Cursor violations =
                     db.rawQuery("PRAGMA foreign_key_check", null)) {
            if (violations.moveToFirst()) {
                throw new IllegalStateException(
                        "Foreign-key validation failed while making farm area optional.");
            }
        }
    }

    private static boolean hasColumns(
            SQLiteDatabase db, String table, String[] requiredColumns) {
        java.util.Set<String> found = new java.util.HashSet<>();
        try (android.database.Cursor cursor =
                     db.rawQuery("PRAGMA table_info(" + table + ")", null)) {
            while (cursor.moveToNext()) {
                found.add(cursor.getString(
                        cursor.getColumnIndexOrThrow("name")));
            }
        }
        if (found.isEmpty()) return false;
        for (String column : requiredColumns) {
            if (!found.contains(column)) return false;
        }
        return true;
    }

    @Override
    public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
        if (oldVersion < 2) {
            db.execSQL("ALTER TABLE " + TABLE_FARMS
                    + " ADD COLUMN " + COL_SOIL_PARAMETER_SOURCE
                    + " TEXT NOT NULL DEFAULT ''");
            db.execSQL("ALTER TABLE " + TABLE_FARMS
                    + " ADD COLUMN " + COL_SOIL_PARAMETER_QUALITY
                    + " TEXT NOT NULL DEFAULT 'UNKNOWN'");
            db.execSQL("UPDATE " + TABLE_FARMS
                    + " SET " + COL_SOIL_PARAMETER_SOURCE
                    + " = 'Legacy version 1 record; original source not captured', "
                    + COL_SOIL_PARAMETER_QUALITY + " = 'USER_ENTERED_UNVERIFIED' WHERE "
                    + COL_FIELD_CAPACITY + " IS NOT NULL AND "
                    + COL_WILTING_POINT + " IS NOT NULL");
        }
        if (oldVersion < 3) {
            createPlotsTable(db);
        }
        if (oldVersion < 4) {
            createOperationsTable(db);
        }
        if (oldVersion < 5) {
            db.execSQL("ALTER TABLE " + TABLE_FARMS
                    + " ADD COLUMN " + COL_WATER_SOURCE
                    + " TEXT NOT NULL DEFAULT ''");
        }
        if (oldVersion >= 4 && oldVersion < 6) {
            db.execSQL("ALTER TABLE " + TABLE_OPERATIONS
                    + " ADD COLUMN " + COL_OPERATION_PLOT_ID
                    + " TEXT NULL REFERENCES " + TABLE_PLOTS
                    + "(" + COL_PLOT_ID + ") ON DELETE CASCADE");
            db.execSQL("CREATE INDEX IF NOT EXISTS idx_farm_operations_plot_date ON "
                    + TABLE_OPERATIONS + "(" + COL_OPERATION_PLOT_ID + ", "
                    + COL_OPERATION_OCCURRED_AT + " DESC)");
        }
        if (oldVersion < 6) {
            createPlotWaterBalanceStatesTable(db);
        }
        if (oldVersion < 8) {
            migrateFarmAreaToNullable(db);
        }
        // Additive sync tables are installed for both fresh and upgraded local databases.
        GatewaySyncOutbox.installSchema(db);
        GatewayRemoteIdMap.installSchema(db);
        if (newVersion > 8) {
            throw new IllegalStateException(
                    "No database migration is registered from version "
                            + oldVersion + " to " + newVersion
            );
        }
    }
}
