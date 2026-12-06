package com.rootpulse.intelligence.data.local;

import android.content.Context;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

/**
 * Local SQLite database. No network or account is required to create/read
 * farm profiles. Schema changes must use explicit migrations.
 */
public final class FarmDatabaseHelper extends SQLiteOpenHelper {

    public static final String DATABASE_NAME = "rootpulse_local.db";
    public static final int DATABASE_VERSION = 2;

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
    public static final String COL_FLOW_RATE = "flow_rate_m3_per_hour";
    public static final String COL_APPLICATION_EFFICIENCY = "application_efficiency";
    public static final String COL_LOCATION_SOURCE = "location_source";
    public static final String COL_CREATED_AT = "created_at_epoch_ms";

    public FarmDatabaseHelper(Context context) {
        super(context.getApplicationContext(), DATABASE_NAME, null, DATABASE_VERSION);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL(
                "CREATE TABLE " + TABLE_FARMS + " ("
                        + COL_FARM_ID + " TEXT PRIMARY KEY NOT NULL, "
                        + COL_NAME + " TEXT NOT NULL, "
                        + COL_LATITUDE + " REAL NULL, "
                        + COL_LONGITUDE + " REAL NULL, "
                        + COL_AREA_HA + " REAL NOT NULL CHECK (" + COL_AREA_HA + " > 0), "
                        + COL_CROP_CODE + " TEXT NOT NULL, "
                        + COL_CULTIVAR + " TEXT NULL, "
                        + COL_PLANTING_DATE + " TEXT NULL, "
                        + COL_SOIL_TYPE + " TEXT NULL, "
                        + COL_FIELD_CAPACITY + " REAL NULL, "
                        + COL_WILTING_POINT + " REAL NULL, "
                        + COL_SOIL_PARAMETER_SOURCE + " TEXT NOT NULL DEFAULT '', "
                        + COL_SOIL_PARAMETER_QUALITY + " TEXT NOT NULL DEFAULT 'UNKNOWN', "
                        + COL_IRRIGATION_METHOD + " TEXT NULL, "
                        + COL_FLOW_RATE + " REAL NULL, "
                        + COL_APPLICATION_EFFICIENCY + " REAL NULL, "
                        + COL_LOCATION_SOURCE + " TEXT NOT NULL, "
                        + COL_CREATED_AT + " INTEGER NOT NULL, "
                        + "CHECK ((" + COL_LATITUDE + " IS NULL AND "
                        + COL_LONGITUDE + " IS NULL) OR ("
                        + COL_LATITUDE + " IS NOT NULL AND "
                        + COL_LONGITUDE + " IS NOT NULL AND "
                        + COL_LATITUDE + " BETWEEN -90 AND 90 AND "
                        + COL_LONGITUDE + " BETWEEN -180 AND 180)), "
                        + "CHECK ((" + COL_FIELD_CAPACITY + " IS NULL AND "
                        + COL_WILTING_POINT + " IS NULL) OR ("
                        + COL_FIELD_CAPACITY + " IS NOT NULL AND "
                        + COL_WILTING_POINT + " IS NOT NULL AND "
                        + COL_FIELD_CAPACITY + " > " + COL_WILTING_POINT
                        + " AND " + COL_FIELD_CAPACITY + " <= 1 AND "
                        + COL_WILTING_POINT + " >= 0)), "
                        + "CHECK (" + COL_APPLICATION_EFFICIENCY
                        + " IS NULL OR (" + COL_APPLICATION_EFFICIENCY
                        + " > 0 AND " + COL_APPLICATION_EFFICIENCY + " <= 1)), "
                        + "CHECK (" + COL_FLOW_RATE + " IS NULL OR "
                        + COL_FLOW_RATE + " > 0 AND "
                        + COL_FLOW_RATE + " <= 1000000.0)"
                        + ")"
        );
        db.execSQL(
                "CREATE INDEX idx_farm_profiles_crop ON "
                        + TABLE_FARMS + "(" + COL_CROP_CODE + ")"
        );
    }

    @Override
    public void onUpgrade(
            SQLiteDatabase db,
            int oldVersion,
            int newVersion
    ) {
        if (oldVersion < 2) {
            db.execSQL(
                    "ALTER TABLE " + TABLE_FARMS
                            + " ADD COLUMN " + COL_SOIL_PARAMETER_SOURCE
                            + " TEXT NOT NULL DEFAULT ''"
            );
            db.execSQL(
                    "ALTER TABLE " + TABLE_FARMS
                            + " ADD COLUMN " + COL_SOIL_PARAMETER_QUALITY
                            + " TEXT NOT NULL DEFAULT 'UNKNOWN'"
            );
            db.execSQL(
                    "UPDATE " + TABLE_FARMS
                            + " SET " + COL_SOIL_PARAMETER_SOURCE
                            + " = 'Legacy version 1 record; original source not captured', "
                            + COL_SOIL_PARAMETER_QUALITY
                            + " = 'USER_ENTERED_UNVERIFIED' WHERE "
                            + COL_FIELD_CAPACITY + " IS NOT NULL AND "
                            + COL_WILTING_POINT + " IS NOT NULL"
            );
        }

        if (newVersion > 2) {
            throw new IllegalStateException(
                    "No database migration is registered from version "
                            + oldVersion + " to " + newVersion
            );
        }
    }
}
