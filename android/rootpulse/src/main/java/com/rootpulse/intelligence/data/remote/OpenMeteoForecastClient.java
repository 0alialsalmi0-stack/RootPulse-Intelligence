package com.rootpulse.intelligence.data.remote;

import com.rootpulse.intelligence.BuildConfig;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Open-Meteo daily forecast connector.
 *
 * Network calls must be executed on a background thread.
 *
 * The returned ET0 is a provider-generated reference
 * evapotranspiration estimate, not a local measurement.
 */
public final class OpenMeteoForecastClient {

    private static final String BASE_URL =
            "https://api.open-meteo.com/v1/forecast";

    private static final int CONNECT_TIMEOUT_MS = 15000;
    private static final int READ_TIMEOUT_MS = 20000;

    private static final String DAILY_VARIABLES =
            "temperature_2m_max,"
            + "temperature_2m_min,"
            + "precipitation_sum,"
            + "et0_fao_evapotranspiration,"
            + "relative_humidity_2m_mean,"
            + "relative_humidity_2m_min,"
            + "relative_humidity_2m_max,"
            + "wind_speed_10m_max,"
            + "shortwave_radiation_sum";

    /**
     * Fetches daily forecast for a geographic point.
     *
     * @param latitude WGS84 latitude, -90 to +90
     * @param longitude WGS84 longitude, -180 to +180
     */
    public ForecastResponse fetchForecast(
            double latitude,
            double longitude
    ) throws IOException {

        validateCoordinates(latitude, longitude);

        if (!isDirectAccessEnabled()) {
            throw new IOException(
                    "الاتصال المباشر بمصدر Open-Meteo غير مفعّل في هذه النسخة. "
                            + "لا تفعّله إلا بعد التحقق من أن استخدام التطبيق غير تجاري. "
                            + "الاستخدام التجاري يتطلب بوابة خادم موثّقة، ولا يجوز وضع مفتاح المزود داخل التطبيق."
            );
        }

        String url = buildForecastUrl(latitude, longitude);

        HttpURLConnection connection = null;

        try {
            connection = (HttpURLConnection)
                    new URL(url).openConnection();

            connection.setRequestMethod("GET");
            connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
            connection.setReadTimeout(READ_TIMEOUT_MS);
            connection.setUseCaches(false);
            connection.setRequestProperty(
                    "Accept",
                    "application/json"
            );

            int status = connection.getResponseCode();

            InputStream stream = status >= 200 && status < 300
                    ? connection.getInputStream()
                    : connection.getErrorStream();

            String body = readFully(stream);

            if (status < 200 || status >= 300) {
                throw new IOException(
                        "Open-Meteo HTTP error "
                                + status
                                + ": "
                                + body
                );
            }

            return parseResponse(
                    body,
                    latitude,
                    longitude,
                    System.currentTimeMillis()
            );

        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    /**
     * Direct access to the public Open-Meteo endpoint is permitted only in a
     * build explicitly marked NON_COMMERCIAL. Commercial credentials must
     * remain on the server and must never be embedded in the APK.
     */
    public static boolean isDirectAccessEnabled() {
        return "NON_COMMERCIAL".equals(BuildConfig.OPEN_METEO_DIRECT_ACCESS_MODE);
    }

    /**
     * Public parser for deterministic unit testing.
     */
    public static ForecastResponse parseResponse(
            String json,
            double requestedLatitude,
            double requestedLongitude,
            long retrievedAtMillis
    ) throws IOException {

        validateCoordinates(
                requestedLatitude,
                requestedLongitude
        );

        if (json == null || json.trim().isEmpty()) {
            throw new IOException(
                    "Open-Meteo returned an empty response."
            );
        }

        try {
            JsonElement parsed = JsonParser.parseString(json);

            if (!parsed.isJsonObject()) {
                throw new IOException(
                        "Open-Meteo response root must be an object."
                );
            }

            JsonObject root = parsed.getAsJsonObject();

            if (root.has("error")
                    && root.get("error").getAsBoolean()) {
                String reason = optionalString(root, "reason");

                throw new IOException(
                        "Open-Meteo API error: " + reason
                );
            }

            double actualLatitude =
                    requiredNumber(root, "latitude");

            double actualLongitude =
                    requiredNumber(root, "longitude");

            double elevation =
                    optionalNumber(root, "elevation");

            String timezone =
                    requiredString(root, "timezone");

            JsonObject daily =
                    requiredObject(root, "daily");

            JsonObject dailyUnits =
                    requiredObject(root, "daily_units");

            JsonArray dates =
                    requiredArray(daily, "time");

            if (dates.size() == 0) {
                throw new IOException(
                        "Forecast contains no daily records."
                );
            }

            Map<String, JsonArray> arrays =
                    new LinkedHashMap<>();

            String[] variables = {
                    "temperature_2m_max",
                    "temperature_2m_min",
                    "precipitation_sum",
                    "et0_fao_evapotranspiration",
                    "relative_humidity_2m_mean",
                    "relative_humidity_2m_min",
                    "relative_humidity_2m_max",
                    "wind_speed_10m_max",
                    "shortwave_radiation_sum"
            };

            Map<String, String> units = new LinkedHashMap<>();

            for (String variable : variables) {
                JsonArray values =
                        requiredArray(daily, variable);

                if (values.size() != dates.size()) {
                    throw new IOException(
                            "Array length mismatch for "
                                    + variable
                    );
                }

                arrays.put(variable, values);

                String unit =
                        requiredString(dailyUnits, variable);

                units.put(variable, unit);
            }

            List<DailyForecast> records =
                    new ArrayList<>();

            for (int i = 0; i < dates.size(); i++) {

                String date = dates.get(i).getAsString();

                if (!date.matches("\\d{4}-\\d{2}-\\d{2}")) {
                    throw new IOException(
                            "Invalid forecast date: " + date
                    );
                }

                Double tMax = valueAt(
                        arrays.get("temperature_2m_max"), i
                );

                Double tMin = valueAt(
                        arrays.get("temperature_2m_min"), i
                );

                Double precipitation = valueAt(
                        arrays.get("precipitation_sum"), i
                );

                Double et0 = valueAt(
                        arrays.get("et0_fao_evapotranspiration"), i
                );

                Double humidityMean = valueAt(
                        arrays.get("relative_humidity_2m_mean"), i
                );

                Double humidityMin = valueAt(
                        arrays.get("relative_humidity_2m_min"), i
                );

                Double humidityMax = valueAt(
                        arrays.get("relative_humidity_2m_max"), i
                );

                Double windMax = valueAt(
                        arrays.get("wind_speed_10m_max"), i
                );

                Double radiation = valueAt(
                        arrays.get("shortwave_radiation_sum"), i
                );

                validateDailyValues(
                        date,
                        tMax,
                        tMin,
                        precipitation,
                        et0,
                        humidityMean,
                        humidityMin,
                        humidityMax,
                        windMax,
                        radiation
                );

                records.add(
                        new DailyForecast(
                                date,
                                tMax,
                                tMin,
                                precipitation,
                                et0,
                                humidityMean,
                                humidityMin,
                                humidityMax,
                                windMax,
                                radiation
                        )
                );
            }

            return new ForecastResponse(
                    requestedLatitude,
                    requestedLongitude,
                    actualLatitude,
                    actualLongitude,
                    elevation,
                    timezone,
                    retrievedAtMillis,
                    records,
                    units
            );

        } catch (IOException exception) {
            throw exception;

        } catch (RuntimeException exception) {
            throw new IOException(
                    "Unable to parse Open-Meteo response.",
                    exception
            );
        }
    }

    private static String buildForecastUrl(
            double latitude,
            double longitude
    ) throws IOException {

        return BASE_URL
                + "?latitude="
                + String.format(
                        Locale.US,
                        "%.6f",
                        latitude
                )
                + "&longitude="
                + String.format(
                        Locale.US,
                        "%.6f",
                        longitude
                )
                + "&daily="
                + URLEncoder.encode(
                        DAILY_VARIABLES,
                        "UTF-8"
                )
                + "&forecast_days=7"
                + "&timezone=auto"
                + "&temperature_unit=celsius"
                + "&precipitation_unit=mm"
                + "&wind_speed_unit=ms";
    }

    private static void validateCoordinates(
            double latitude,
            double longitude
    ) {
        if (!finite(latitude)
                || latitude < -90.0
                || latitude > 90.0) {
            throw new IllegalArgumentException(
                    "Latitude must be between -90 and 90."
            );
        }

        if (!finite(longitude)
                || longitude < -180.0
                || longitude > 180.0) {
            throw new IllegalArgumentException(
                    "Longitude must be between -180 and 180."
            );
        }
    }

    private static void validateDailyValues(
            String date,
            Double tMax,
            Double tMin,
            Double precipitation,
            Double et0,
            Double humidityMean,
            Double humidityMin,
            Double humidityMax,
            Double windMax,
            Double radiation
    ) throws IOException {

        if (tMax != null && tMin != null && tMax < tMin) {
            throw new IOException(
                    "Maximum temperature is below minimum "
                            + "temperature for " + date
            );
        }

        validateNonNegative(
                precipitation,
                "precipitation",
                date
        );

        validateNonNegative(et0, "ET0", date);
        validateNonNegative(windMax, "wind speed", date);
        validateNonNegative(radiation, "radiation", date);

        validatePercentage(humidityMean, "mean humidity", date);
        validatePercentage(humidityMin, "minimum humidity", date);
        validatePercentage(humidityMax, "maximum humidity", date);

        if (humidityMin != null
                && humidityMax != null
                && humidityMin > humidityMax) {
            throw new IOException(
                    "Minimum humidity exceeds maximum humidity "
                            + "for " + date
            );
        }
    }

    private static void validateNonNegative(
            Double value,
            String label,
            String date
    ) throws IOException {

        if (value != null && value < 0.0) {
            throw new IOException(
                    "Negative " + label + " for " + date
            );
        }
    }

    private static void validatePercentage(
            Double value,
            String label,
            String date
    ) throws IOException {

        if (value != null && (value < 0.0 || value > 100.0)) {
            throw new IOException(
                    "Invalid " + label + " for " + date
            );
        }
    }

    private static JsonObject requiredObject(
            JsonObject object,
            String key
    ) throws IOException {

        JsonElement element = object.get(key);

        if (element == null || !element.isJsonObject()) {
            throw new IOException(
                    "Missing JSON object: " + key
            );
        }

        return element.getAsJsonObject();
    }

    private static JsonArray requiredArray(
            JsonObject object,
            String key
    ) throws IOException {

        JsonElement element = object.get(key);

        if (element == null || !element.isJsonArray()) {
            throw new IOException(
                    "Missing JSON array: " + key
            );
        }

        return element.getAsJsonArray();
    }

    private static String requiredString(
            JsonObject object,
            String key
    ) throws IOException {

        JsonElement element = object.get(key);

        if (element == null
                || element.isJsonNull()
                || !element.isJsonPrimitive()) {
            throw new IOException(
                    "Missing string field: " + key
            );
        }

        String value = element.getAsString();

        if (value.trim().isEmpty()) {
            throw new IOException(
                    "Empty string field: " + key
            );
        }

        return value;
    }

    private static String optionalString(
            JsonObject object,
            String key
    ) {
        if (!object.has(key) || object.get(key).isJsonNull()) {
            return "";
        }

        return object.get(key).getAsString();
    }

    private static double requiredNumber(
            JsonObject object,
            String key
    ) throws IOException {

        Double value = optionalNumber(object, key);

        if (value == null) {
            throw new IOException(
                    "Missing numeric field: " + key
            );
        }

        return value;
    }

    private static Double optionalNumber(
            JsonObject object,
            String key
    ) throws IOException {

        if (!object.has(key) || object.get(key).isJsonNull()) {
            return null;
        }

        try {
            double value = object.get(key).getAsDouble();

            if (!finite(value)) {
                throw new IOException(
                        "Non-finite number: " + key
                );
            }

            return value;

        } catch (RuntimeException exception) {
            throw new IOException(
                    "Invalid numeric field: " + key,
                    exception
            );
        }
    }

    private static Double valueAt(
            JsonArray array,
            int index
    ) throws IOException {

        JsonElement element = array.get(index);

        if (element == null || element.isJsonNull()) {
            return null;
        }

        try {
            double value = element.getAsDouble();

            if (!finite(value)) {
                throw new IOException(
                        "Non-finite daily value."
                );
            }

            return value;

        } catch (RuntimeException exception) {
            throw new IOException(
                    "Invalid daily numeric value.",
                    exception
            );
        }
    }

    private static String readFully(
            InputStream stream
    ) throws IOException {

        if (stream == null) {
            return "";
        }

        try (
                InputStream input = stream;
                ByteArrayOutputStream output =
                        new ByteArrayOutputStream()
        ) {
            byte[] buffer = new byte[8192];
            int count;

            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }

            return new String(
                    output.toByteArray(),
                    StandardCharsets.UTF_8
            );
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }

    public static final class ForecastResponse {

        private final double requestedLatitude;
        private final double requestedLongitude;
        private final double actualLatitude;
        private final double actualLongitude;
        private final Double elevationMeters;
        private final String timezone;
        private final long retrievedAtMillis;
        private final List<DailyForecast> dailyForecasts;
        private final Map<String, String> units;

        private ForecastResponse(
                double requestedLatitude,
                double requestedLongitude,
                double actualLatitude,
                double actualLongitude,
                Double elevationMeters,
                String timezone,
                long retrievedAtMillis,
                List<DailyForecast> dailyForecasts,
                Map<String, String> units
        ) {
            this.requestedLatitude = requestedLatitude;
            this.requestedLongitude = requestedLongitude;
            this.actualLatitude = actualLatitude;
            this.actualLongitude = actualLongitude;
            this.elevationMeters = elevationMeters;
            this.timezone = timezone;
            this.retrievedAtMillis = retrievedAtMillis;

            this.dailyForecasts = Collections.unmodifiableList(
                    new ArrayList<>(dailyForecasts)
            );

            this.units = Collections.unmodifiableMap(
                    new LinkedHashMap<>(units)
            );
        }

        public double getRequestedLatitude() {
            return requestedLatitude;
        }

        public double getRequestedLongitude() {
            return requestedLongitude;
        }

        public double getActualLatitude() {
            return actualLatitude;
        }

        public double getActualLongitude() {
            return actualLongitude;
        }

        public Double getElevationMeters() {
            return elevationMeters;
        }

        public String getTimezone() {
            return timezone;
        }

        public long getRetrievedAtMillis() {
            return retrievedAtMillis;
        }

        public List<DailyForecast> getDailyForecasts() {
            return dailyForecasts;
        }

        public Map<String, String> getUnits() {
            return units;
        }

        public String getSourceName() {
            return "Open-Meteo Forecast API";
        }

        public String getSourceUrl() {
            return BASE_URL;
        }

        public String getDataClassification() {
            return "WEATHER_MODEL_FORECAST";
        }
    }

    public static final class DailyForecast {

        private final String date;
        private final Double temperatureMaxC;
        private final Double temperatureMinC;
        private final Double precipitationMm;
        private final Double et0Mm;
        private final Double relativeHumidityMeanPercent;
        private final Double relativeHumidityMinPercent;
        private final Double relativeHumidityMaxPercent;
        private final Double windSpeedMaxMetersPerSecond;
        private final Double shortwaveRadiationMegajoulesPerSquareMeter;

        private DailyForecast(
                String date,
                Double temperatureMaxC,
                Double temperatureMinC,
                Double precipitationMm,
                Double et0Mm,
                Double relativeHumidityMeanPercent,
                Double relativeHumidityMinPercent,
                Double relativeHumidityMaxPercent,
                Double windSpeedMaxMetersPerSecond,
                Double shortwaveRadiationMegajoulesPerSquareMeter
        ) {
            this.date = date;
            this.temperatureMaxC = temperatureMaxC;
            this.temperatureMinC = temperatureMinC;
            this.precipitationMm = precipitationMm;
            this.et0Mm = et0Mm;
            this.relativeHumidityMeanPercent =
                    relativeHumidityMeanPercent;
            this.relativeHumidityMinPercent =
                    relativeHumidityMinPercent;
            this.relativeHumidityMaxPercent =
                    relativeHumidityMaxPercent;
            this.windSpeedMaxMetersPerSecond =
                    windSpeedMaxMetersPerSecond;
            this.shortwaveRadiationMegajoulesPerSquareMeter =
                    shortwaveRadiationMegajoulesPerSquareMeter;
        }

        public String getDate() {
            return date;
        }

        public Double getTemperatureMaxC() {
            return temperatureMaxC;
        }

        public Double getTemperatureMinC() {
            return temperatureMinC;
        }

        public Double getPrecipitationMm() {
            return precipitationMm;
        }

        public Double getEt0Mm() {
            return et0Mm;
        }

        public Double getRelativeHumidityMeanPercent() {
            return relativeHumidityMeanPercent;
        }

        public Double getRelativeHumidityMinPercent() {
            return relativeHumidityMinPercent;
        }

        public Double getRelativeHumidityMaxPercent() {
            return relativeHumidityMaxPercent;
        }

        public Double getWindSpeedMaxMetersPerSecond() {
            return windSpeedMaxMetersPerSecond;
        }

        public Double getShortwaveRadiationMegajoulesPerSquareMeter() {
            return shortwaveRadiationMegajoulesPerSquareMeter;
        }

        public boolean hasEt0() {
            return et0Mm != null;
        }

        public boolean hasTemperatureRange() {
            return temperatureMaxC != null
                    && temperatureMinC != null;
        }

        public boolean hasPrecipitation() {
            return precipitationMm != null;
        }

        public boolean hasCompleteBasicWeatherData() {
            return hasTemperatureRange()
                    && hasPrecipitation()
                    && hasEt0();
        }
    }
      }
