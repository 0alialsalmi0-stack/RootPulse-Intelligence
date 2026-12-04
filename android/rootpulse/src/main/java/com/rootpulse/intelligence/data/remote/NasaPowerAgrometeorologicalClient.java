
package com.rootpulse.intelligence.data.remote;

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
import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;

/**
 * NASA POWER agricultural meteorological connector.
 *
 * Provides daily weather variables for FAO-56 ET0:
 * T2M_MAX, T2M_MIN, RH2M, WS2M, ALLSKY_SFC_SW_DWN.
 *
 * Rainfall is stored separately and may be missing.
 * Fill values such as -999 are converted to null.
 *
 * Network calls must run on a background thread.
 */
public final class NasaPowerAgrometeorologicalClient {

    private static final String BASE_URL =
            "https://power.larc.nasa.gov/api/temporal/daily/point";

    private static final String COMMUNITY = "HY";

    private static final String[] PARAMETERS = {
            "T2M_MAX",
            "T2M_MIN",
            "RH2M",
            "WS2M",
            "PRECTOT",
            "ALLSKY_SFC_SW_DWN"
    };

    private static final int CONNECT_TIMEOUT_MS = 15000;
    private static final int READ_TIMEOUT_MS = 30000;
    private static final int MAX_RESPONSE_BYTES = 5 * 1024 * 1024;

    private NasaPowerAgrometeorologicalClient() {
    }

    public static DailyResponse fetch(
            double latitude,
            double longitude,
            String startDate,
            String endDate
    ) throws IOException {

        validateCoordinates(latitude, longitude);
        validateDateRange(startDate, endDate);

        String requestUrl = buildRequestUrl(
                latitude,
                longitude,
                startDate,
                endDate
        );

        HttpURLConnection connection = null;

        try {
            connection = (HttpURLConnection)
                    new URL(requestUrl).openConnection();

            connection.setRequestMethod("GET");
            connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
            connection.setReadTimeout(READ_TIMEOUT_MS);
            connection.setUseCaches(false);

            connection.setRequestProperty(
                    "Accept", "application/json"
            );

            connection.setRequestProperty(
                    "User-Agent", "RootPulse-Intelligence/1.0"
            );

            int status = connection.getResponseCode();

            InputStream stream = status >= 200 && status < 300
                    ? connection.getInputStream()
                    : connection.getErrorStream();

            String body = readLimited(stream);

            if (status < 200 || status >= 300) {
                throw new IOException(
                        "NASA POWER HTTP " + status + ": " + body
                );
            }

            return parseResponse(
                    body,
                    latitude,
                    longitude,
                    startDate,
                    endDate,
                    requestUrl,
                    System.currentTimeMillis()
            );

        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    public static String buildRequestUrl(
            double latitude,
            double longitude,
            String startDate,
            String endDate
    ) throws IOException {

        validateCoordinates(latitude, longitude);
        validateDateRange(startDate, endDate);

        return BASE_URL
                + "?parameters="
                + URLEncoder.encode(
                        joinParameters(),
                        "UTF-8"
                )
                + "&community=" + COMMUNITY
                + "&longitude="
                + String.format(Locale.US, "%.6f", longitude)
                + "&latitude="
                + String.format(Locale.US, "%.6f", latitude)
                + "&start=" + startDate
                + "&end=" + endDate
                + "&format=JSON"
                + "&time-standard=UTC";
    }

    public static DailyResponse parseResponse(
            String json,
            double requestedLatitude,
            double requestedLongitude,
            String requestedStartDate,
            String requestedEndDate,
            String requestUrl,
            long retrievedAtMillis
    ) throws IOException {

        validateCoordinates(
                requestedLatitude,
                requestedLongitude
        );

        validateDateRange(
                requestedStartDate,
                requestedEndDate
        );

        if (json == null || json.trim().isEmpty()) {
            throw new IOException("Empty NASA POWER response.");
        }

        try {
            JsonElement parsed = JsonParser.parseString(json);

            if (!parsed.isJsonObject()) {
                throw new IOException(
                        "NASA response root must be an object."
                );
            }

            JsonObject root = parsed.getAsJsonObject();

            JsonObject properties = requiredObject(
                    root, "properties"
            );

            JsonObject parameterData = requiredObject(
                    properties, "parameter"
            );

            JsonObject metadataRoot = requiredObject(
                    root, "parameters"
            );

            JsonObject header = optionalObject(
                    root, "header"
            );

            double fillValue = optionalNumber(
                    header, "fill_value", -999.0
            );

            Map<String, ParameterMetadata> metadata =
                    new LinkedHashMap<>();

            Map<String, JsonObject> series =
                    new LinkedHashMap<>();

            for (String code : PARAMETERS) {

                JsonObject parameterMetadata =
                        requiredObject(metadataRoot, code);

                String units = requiredString(
                        parameterMetadata, "units"
                );

                String longName = optionalString(
                        parameterMetadata, "longname"
                );

                validateUnits(code, units);

                metadata.put(
                        code,
                        new ParameterMetadata(
                                code, units, longName
                        )
                );

                series.put(
                        code,
                        requiredObject(parameterData, code)
                );
            }

            List<String> dates = new ArrayList<>(
                    series.get("T2M_MAX").keySet()
            );

            Collections.sort(dates);

            if (dates.isEmpty()) {
                throw new IOException(
                        "NASA returned no daily observations."
                );
            }

            List<DailyRecord> records = new ArrayList<>();

            for (String dateKey : dates) {

                validateApiDate(dateKey);

                String isoDate = toIsoDate(dateKey);

                if (isoDate.compareTo(
                        toIsoDate(requestedStartDate)
                ) < 0 || isoDate.compareTo(
                        toIsoDate(requestedEndDate)
                ) > 0) {
                    throw new IOException(
                            "Returned date outside requested range: "
                                    + dateKey
                    );
                }

                Map<String, Double> values =
                        new LinkedHashMap<>();

                for (String code : PARAMETERS) {

                    JsonElement element =
                            series.get(code).get(dateKey);

                    if (element == null) {
                        values.put(code, null);
                        continue;
                    }

                    Double value = parseNullableNumber(
                            element,
                            fillValue,
                            code,
                            isoDate
                    );

                    validateValue(code, value, isoDate);

                    values.put(code, value);
                }

                Double tMin = values.get("T2M_MIN");
                Double tMax = values.get("T2M_MAX");

                if (tMin != null && tMax != null
                        && tMin > tMax) {
                    throw new IOException(
                            "Minimum temperature exceeds maximum "
                                    + "temperature on " + isoDate
                    );
                }

                records.add(
                        new DailyRecord(isoDate, values)
                );
            }

            double actualLatitude = requestedLatitude;
            double actualLongitude = requestedLongitude;
            Double elevation = null;

            JsonObject geometry = optionalObject(
                    root, "geometry"
            );

            if (geometry.has("coordinates")
                    && geometry.get("coordinates").isJsonArray()) {

                com.google.gson.JsonArray coordinates =
                        geometry.getAsJsonArray("coordinates");

                if (coordinates.size() < 2) {
                    throw new IOException(
                            "Invalid geometry coordinates."
                    );
                }

                actualLongitude =
                        coordinates.get(0).getAsDouble();

                actualLatitude =
                        coordinates.get(1).getAsDouble();

                if (coordinates.size() >= 3
                        && !coordinates.get(2).isJsonNull()) {
                    elevation =
                            coordinates.get(2).getAsDouble();
                }

                validateCoordinates(
                        actualLatitude,
                        actualLongitude
                );

                if (elevation != null
                        && (!finite(elevation)
                        || elevation < -500
                        || elevation > 9000)) {
                    throw new IOException(
                            "Invalid NASA elevation."
                    );
                }
            }

            String apiVersion = optionalString(
                    optionalObject(header, "api"),
                    "version"
            );

            String timeStandard = optionalString(
                    header, "time_standard"
            );

            if (timeStandard.isEmpty()) {
                timeStandard = "UTC";
            }

            return new DailyResponse(
                    requestedLatitude,
                    requestedLongitude,
                    actualLatitude,
                    actualLongitude,
                    elevation,
                    requestUrl,
                    retrievedAtMillis,
                    apiVersion,
                    timeStandard,
                    metadata,
                    records
            );

        } catch (IOException exception) {
            throw exception;
        } catch (RuntimeException exception) {
            throw new IOException(
                    "Unable to parse NASA POWER response.",
                    exception
            );
        }
    }

    private static void validateUnits(
            String code,
            String units
    ) throws IOException {

        String expected;

        switch (code) {
            case "T2M_MAX":
            case "T2M_MIN":
                expected = "C";
                break;

            case "RH2M":
                expected = "%";
                break;

            case "WS2M":
                expected = "m/s";
                break;

            case "PRECTOT":
                expected = "mm/day";
                break;

            case "ALLSKY_SFC_SW_DWN":
                expected = "MJ/m^2/day";
                break;

            default:
                throw new IOException(
                        "Unsupported NASA parameter: " + code
                );
        }

        if (!expected.equals(units)) {
            throw new IOException(
                    "Unexpected units for " + code
                            + ": expected " + expected
                            + ", received " + units
            );
        }
    }

    private static void validateValue(
            String code,
            Double value,
            String date
    ) throws IOException {

        if (value == null) {
            return;
        }

        switch (code) {
            case "T2M_MAX":
            case "T2M_MIN":
                if (value < -80 || value > 65) {
                    throw new IOException(
                            "Implausible temperature on " + date
                    );
                }
                break;

            case "RH2M":
                if (value < 0 || value > 100) {
                    throw new IOException(
                            "Invalid relative humidity on " + date
                    );
                }
                break;

            case "WS2M":
                if (value < 0 || value > 75) {
                    throw new IOException(
                            "Invalid wind speed on " + date
                    );
                }
                break;

            case "PRECTOT":
            case "ALLSKY_SFC_SW_DWN":
                if (value < 0) {
                    throw new IOException(
                            "Negative " + code + " on " + date
                    );
                }
                break;

            default:
                throw new IOException(
                        "Unknown parameter: " + code
                );
        }
    }

    private static Double parseNullableNumber(
            JsonElement element,
            double fillValue,
            String code,
            String date
    ) throws IOException {

        if (element == null || element.isJsonNull()) {
            return null;
        }

        try {
            double value = element.getAsDouble();

            if (!finite(value)) {
                throw new IOException(
                        "Non-finite " + code + " on " + date
                );
            }

            if (Math.abs(value - fillValue) < 0.000001
                    || Math.abs(value + 999.0) < 0.000001) {
                return null;
            }

            return value;

        } catch (RuntimeException exception) {
            throw new IOException(
                    "Invalid " + code + " on " + date,
                    exception
            );
        }
    }

    private static JsonObject requiredObject(
            JsonObject parent,
            String key
    ) throws IOException {

        if (parent == null
                || !parent.has(key)
                || !parent.get(key).isJsonObject()) {
            throw new IOException(
                    "Missing required NASA object: " + key
            );
        }

        return parent.getAsJsonObject(key);
    }

    private static JsonObject optionalObject(
            JsonObject parent,
            String key
    ) {
        if (parent == null
                || !parent.has(key)
                || !parent.get(key).isJsonObject()) {
            return new JsonObject();
        }

        return parent.getAsJsonObject(key);
    }

    private static String requiredString(
            JsonObject parent,
            String key
    ) throws IOException {

        String value = optionalString(parent, key);

        if (value.isEmpty()) {
            throw new IOException(
                    "Missing required metadata: " + key
            );
        }

        return value;
    }

    private static String optionalString(
            JsonObject parent,
            String key
    ) {
        if (parent == null
                || !parent.has(key)
                || parent.get(key).isJsonNull()) {
            return "";
        }

        try {
            return parent.get(key).getAsString();
        } catch (RuntimeException ignored) {
            return "";
        }
    }

    private static double optionalNumber(
            JsonObject parent,
            String key,
            double fallback
    ) throws IOException {

        if (parent == null
                || !parent.has(key)
                || parent.get(key).isJsonNull()) {
            return fallback;
        }

        try {
            double value = parent.get(key).getAsDouble();

            if (!finite(value)) {
                throw new IOException(
                        "Invalid metadata number: " + key
                );
            }

            return value;

        } catch (RuntimeException exception) {
            throw new IOException(
                    "Invalid metadata number: " + key,
                    exception
            );
        }
    }

    private static String readLimited(
            InputStream input
    ) throws IOException {

        if (input == null) {
            throw new IOException(
                    "NASA POWER returned no response stream."
            );
        }

        try (
                InputStream stream = input;
                ByteArrayOutputStream output =
                        new ByteArrayOutputStream()
        ) {
            byte[] buffer = new byte[8192];
            int total = 0;
            int count;

            while ((count = stream.read(buffer)) != -1) {
                total += count;

                if (total > MAX_RESPONSE_BYTES) {
                    throw new IOException(
                            "NASA response exceeds size limit."
                    );
                }

                output.write(buffer, 0, count);
            }

            return new String(
                    output.toByteArray(),
                    StandardCharsets.UTF_8
            );
        }
    }

    private static void validateCoordinates(
            double latitude,
            double longitude
    ) throws IOException {

        if (!finite(latitude)
                || !finite(longitude)
                || latitude < -90
                || latitude > 90
                || longitude < -180
                || longitude > 180) {
            throw new IOException(
                    "Invalid WGS84 coordinates."
            );
        }
    }

    private static void validateDateRange(
            String start,
            String end
    ) throws IOException {

        validateApiDate(start);
        validateApiDate(end);

        if (start.compareTo(end) > 0) {
            throw new IOException(
                    "Start date must not exceed end date."
            );
        }
    }

    private static void validateApiDate(
            String value
    ) throws IOException {

        if (value == null || value.length() != 8) {
            throw new IOException(
                    "Date must use YYYYMMDD."
            );
        }

        SimpleDateFormat format =
                new SimpleDateFormat("yyyyMMdd", Locale.US);

        format.setLenient(false);
        format.setTimeZone(TimeZone.getTimeZone("UTC"));

        ParsePosition position = new ParsePosition(0);

        Date date = format.parse(value, position);

        if (date == null
                || position.getIndex() != value.length()) {
            throw new IOException(
                    "Invalid date: " + value
            );
        }
    }

    private static String toIsoDate(String value) {
        return value.substring(0, 4)
                + "-" + value.substring(4, 6)
                + "-" + value.substring(6, 8);
    }

    private static String joinParameters() {
        StringBuilder builder = new StringBuilder();

        for (String parameter : PARAMETERS) {
            if (builder.length() > 0) {
                builder.append(",");
            }
            builder.append(parameter);
        }

        return builder.toString();
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }

    public static final class ParameterMetadata {
        private final String code;
        private final String units;
        private final String longName;

        private ParameterMetadata(
                String code,
                String units,
                String longName
        ) {
            this.code = code;
            this.units = units;
            this.longName = longName;
        }

        public String getCode() {
            return code;
        }

        public String getUnits() {
            return units;
        }

        public String getLongName() {
            return longName;
        }
    }

    public static final class DailyRecord {
        private final String date;
        private final Map<String, Double> values;

        private DailyRecord(
                String date,
                Map<String, Double> values
        ) {
            this.date = date;
            this.values = Collections.unmodifiableMap(
                    new LinkedHashMap<>(values)
            );
        }

        public String getDate() {
            return date;
        }

        public Double getValue(String code) {
            return values.get(code);
        }

        public Map<String, Double> getValues() {
            return values;
        }

        public boolean hasValue(String code) {
            return values.get(code) != null;
        }
    }

    public static final class DailyResponse {
        private final double requestedLatitude;
        private final double requestedLongitude;
        private final double actualLatitude;
        private final double actualLongitude;
        private final Double elevationMeters;
        private final String requestUrl;
        private final long retrievedAtMillis;
        private final String apiVersion;
        private final String timeStandard;
        private final Map<String, ParameterMetadata> metadata;
        private final List<DailyRecord> records;

        private DailyResponse(
                double requestedLatitude,
                double requestedLongitude,
                double actualLatitude,
                double actualLongitude,
                Double elevationMeters,
                String requestUrl,
                long retrievedAtMillis,
                String apiVersion,
                String timeStandard,
                Map<String, ParameterMetadata> metadata,
                List<DailyRecord> records
        ) {
            this.requestedLatitude = requestedLatitude;
            this.requestedLongitude = requestedLongitude;
            this.actualLatitude = actualLatitude;
            this.actualLongitude = actualLongitude;
            this.elevationMeters = elevationMeters;
            this.requestUrl = requestUrl;
            this.retrievedAtMillis = retrievedAtMillis;
            this.apiVersion = apiVersion;
            this.timeStandard = timeStandard;
            this.metadata = Collections.unmodifiableMap(
                    new LinkedHashMap<>(metadata)
            );
            this.records = Collections.unmodifiableList(
                    new ArrayList<>(records)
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

        public String getRequestUrl() {
            return requestUrl;
        }

        public long getRetrievedAtMillis() {
            return retrievedAtMillis;
        }

        public String getApiVersion() {
            return apiVersion;
        }

        public String getTimeStandard() {
            return timeStandard;
        }

        public Map<String, ParameterMetadata> getMetadata() {
            return metadata;
        }

        public List<DailyRecord> getRecords() {
            return records;
        }
    }
}
