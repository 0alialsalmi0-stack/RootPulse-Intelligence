package com.rootpulse.intelligence.data.local;

import android.content.Context;
import android.content.SharedPreferences;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

/**
 * Small durable cache for the latest validated daily forecast summary per farm.
 *
 * This cache is informational only: ET0 and precipitation remain forecast
 * estimates, and raw precipitation is never re-labelled as effective rainfall.
 */
public final class FarmWeatherSnapshotStore {
    private static final String PREFERENCES = "rootpulse_weather_snapshots_v1";
    private static final String KEY_PREFIX = "farm:";

    private FarmWeatherSnapshotStore() {
    }

    public static void save(Context context, String farmId, Snapshot snapshot) {
        if (context == null || farmId == null || farmId.trim().isEmpty() || snapshot == null) {
            throw new IllegalArgumentException("Context, farm ID, and snapshot are required.");
        }
        context.getApplicationContext()
                .getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
                .edit()
                .putString(KEY_PREFIX + farmId.trim(), snapshot.toJson().toString())
                .apply();
    }

    public static Snapshot get(Context context, String farmId) {
        if (context == null || farmId == null || farmId.trim().isEmpty()) {
            return null;
        }
        SharedPreferences preferences = context.getApplicationContext()
                .getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE);
        String json = preferences.getString(KEY_PREFIX + farmId.trim(), null);
        if (json == null || json.trim().isEmpty()) {
            return null;
        }
        try {
            return Snapshot.fromJson(JsonParser.parseString(json).getAsJsonObject());
        } catch (RuntimeException exception) {
            // Corrupt cache entries are ignored; a fresh provider request can replace them.
            return null;
        }
    }

    public static void remove(Context context, String farmId) {
        if (context == null || farmId == null || farmId.trim().isEmpty()) {
            return;
        }
        context.getApplicationContext()
                .getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
                .edit()
                .remove(KEY_PREFIX + farmId.trim())
                .apply();
    }

    public static final class Snapshot {
        private final String farmId;
        private final double latitude;
        private final double longitude;
        private final String date;
        private final String timezone;
        private final long retrievedAtMillis;
        private final Double et0MmPerDay;
        private final Double rawPrecipitationMm;
        private final Double temperatureMinC;
        private final Double temperatureMaxC;
        private final String sourceId;

        public Snapshot(
                String farmId,
                double latitude,
                double longitude,
                String date,
                String timezone,
                long retrievedAtMillis,
                Double et0MmPerDay,
                Double rawPrecipitationMm,
                Double temperatureMinC,
                Double temperatureMaxC,
                String sourceId
        ) {
            if (farmId == null || farmId.trim().isEmpty()
                    || !finite(latitude) || latitude < -90.0 || latitude > 90.0
                    || !finite(longitude) || longitude < -180.0 || longitude > 180.0
                    || date == null || !date.matches("\\d{4}-\\d{2}-\\d{2}")
                    || timezone == null || timezone.trim().isEmpty()
                    || retrievedAtMillis <= 0L
                    || et0MmPerDay == null || !finite(et0MmPerDay)
                    || et0MmPerDay < 0.0 || et0MmPerDay > 25.0
                    || (rawPrecipitationMm != null
                    && (!finite(rawPrecipitationMm) || rawPrecipitationMm < 0.0))
                    || (temperatureMinC != null && !finite(temperatureMinC))
                    || (temperatureMaxC != null && !finite(temperatureMaxC))
                    || (temperatureMinC != null && temperatureMaxC != null
                    && temperatureMinC > temperatureMaxC)
                    || sourceId == null || sourceId.trim().isEmpty()) {
                throw new IllegalArgumentException("Weather snapshot contains invalid or incomplete evidence.");
            }
            this.farmId = farmId.trim();
            this.latitude = latitude;
            this.longitude = longitude;
            this.date = date;
            this.timezone = timezone;
            this.retrievedAtMillis = retrievedAtMillis;
            this.et0MmPerDay = et0MmPerDay;
            this.rawPrecipitationMm = rawPrecipitationMm;
            this.temperatureMinC = temperatureMinC;
            this.temperatureMaxC = temperatureMaxC;
            this.sourceId = sourceId;
        }

        public String getFarmId() { return farmId; }
        public double getLatitude() { return latitude; }
        public double getLongitude() { return longitude; }
        public String getDate() { return date; }
        public String getTimezone() { return timezone; }
        public long getRetrievedAtMillis() { return retrievedAtMillis; }
        public Double getEt0MmPerDay() { return et0MmPerDay; }
        public Double getRawPrecipitationMm() { return rawPrecipitationMm; }
        public Double getTemperatureMinC() { return temperatureMinC; }
        public Double getTemperatureMaxC() { return temperatureMaxC; }
        public String getSourceId() { return sourceId; }

        public boolean matchesCoordinates(Double currentLatitude, Double currentLongitude) {
            return currentLatitude != null && currentLongitude != null
                    && Math.abs(latitude - currentLatitude) <= 0.000001
                    && Math.abs(longitude - currentLongitude) <= 0.000001;
        }

        JsonObject toJson() {
            JsonObject json = new JsonObject();
            json.addProperty("schema_version", 1);
            json.addProperty("farm_id", farmId);
            json.addProperty("latitude", latitude);
            json.addProperty("longitude", longitude);
            json.addProperty("date", date);
            json.addProperty("timezone", timezone);
            json.addProperty("retrieved_at_epoch_ms", retrievedAtMillis);
            addNullable(json, "et0_mm_day", et0MmPerDay);
            addNullable(json, "raw_precipitation_mm", rawPrecipitationMm);
            addNullable(json, "temperature_min_c", temperatureMinC);
            addNullable(json, "temperature_max_c", temperatureMaxC);
            json.addProperty("source_id", sourceId);
            json.addProperty("quality", "ESTIMATED");
            json.addProperty("classification", "WEATHER_MODEL_FORECAST");
            return json;
        }

        static Snapshot fromJson(JsonObject json) {
            if (json == null || !json.has("schema_version")
                    || json.get("schema_version").getAsInt() != 1) {
                throw new IllegalArgumentException("Unsupported weather snapshot schema.");
            }
            return new Snapshot(
                    requiredString(json, "farm_id"),
                    requiredNumber(json, "latitude"),
                    requiredNumber(json, "longitude"),
                    requiredString(json, "date"),
                    requiredString(json, "timezone"),
                    requiredLong(json, "retrieved_at_epoch_ms"),
                    nullableNumber(json, "et0_mm_day"),
                    nullableNumber(json, "raw_precipitation_mm"),
                    nullableNumber(json, "temperature_min_c"),
                    nullableNumber(json, "temperature_max_c"),
                    requiredString(json, "source_id")
            );
        }

        private static void addNullable(JsonObject json, String key, Double value) {
            if (value == null) json.add(key, null);
            else json.addProperty(key, value);
        }

        private static String requiredString(JsonObject json, String key) {
            JsonElement value = json.get(key);
            if (value == null || value.isJsonNull() || !value.isJsonPrimitive()) {
                throw new IllegalArgumentException("Missing " + key);
            }
            return value.getAsString();
        }

        private static double requiredNumber(JsonObject json, String key) {
            JsonElement value = json.get(key);
            if (value == null || value.isJsonNull() || !value.isJsonPrimitive()) {
                throw new IllegalArgumentException("Missing " + key);
            }
            double number = value.getAsDouble();
            if (!finite(number)) throw new IllegalArgumentException("Invalid " + key);
            return number;
        }

        private static long requiredLong(JsonObject json, String key) {
            JsonElement value = json.get(key);
            if (value == null || value.isJsonNull() || !value.isJsonPrimitive()) {
                throw new IllegalArgumentException("Missing " + key);
            }
            return value.getAsLong();
        }

        private static Double nullableNumber(JsonObject json, String key) {
            JsonElement value = json.get(key);
            if (value == null || value.isJsonNull()) return null;
            double number = value.getAsDouble();
            if (!finite(number)) throw new IllegalArgumentException("Invalid " + key);
            return number;
        }

        private static boolean finite(double value) {
            return !Double.isNaN(value) && !Double.isInfinite(value);
        }
    }
}
