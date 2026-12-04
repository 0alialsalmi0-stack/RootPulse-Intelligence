
package com.rootpulse.intelligence.data.remote;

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
 * NASA POWER historical daily point-data connector.
 *
 * Reads meteorological observations and source metadata.
 * Does not calculate ET0 or irrigation requirements.
 *
 * Network requests must execute on a background thread.
 */
public final class NasaPowerDailyClient {

    private static final String BASE_URL =
            "https://power.larc.nasa.gov/api/temporal/daily/point";

    private static final String COMMUNITY = "AG";
    private static final String TIME_STANDARD = "UTC";

    private static final int CONNECT_TIMEOUT_MS = 15000;
    private static final int READ_TIMEOUT_MS = 30000;
    private static final int MAX_RESPONSE_BYTES = 5 * 1024 * 1024;

    private static final String[] PARAMETERS = {
            "T2M",
            "T2M_MAX",
            "T2M_MIN",
            "PRECTOTCORR",
            "ALLSKY_SFC_SW_DWN"
    };

    private NasaPowerDailyClient() {
    }

    /**
     * Fetch historical daily data for one WGS84 point.
     * Dates are inclusive and use YYYYMMDD.
     */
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
            connection.setInstanceFollowRedirects(true);

            connection.setRequestProperty(
                    "Accept",
                    "application/json"
            );

            connection.setRequestProperty(
                    "User-Agent",
                    "RootPulse-Intelligence/1.0"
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

    /**
     * Build the NASA POWER daily API request URL.
     */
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
                + URLEncoder.encode(joinParameters(), "UTF-8")
                + "&community=" + COMMUNITY
                + "&longitude="
                + String.format(Locale.US, "%.6f", longitude)
                + "&latitude="
                + String.format(Locale.US, "%.6f", latitude)
                + "&start=" + startDate
                + "&end=" + endDate
                + "&format=JSON"
                + "&time-standard=" + TIME_STANDARD;
    }

    /**
     * Parse NASA POWER JSON response.
     * Public for deterministic unit testing.
     */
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
            throw new IOException(
                    "NASA POWER returned an empty response."
            );
        }

        try {
            JsonElement rootElement = JsonParser.parseString(json);

            if (!rootElement.isJsonObject()) {
                throw new IOException(
                        "NASA POWER response root must be an object."
                );
            }

            JsonObject root = rootElement.getAsJsonObject();

            JsonObject properties = requiredObject(
                    root,
                    "properties"
            );

            JsonObject parameterData = requiredObject(
                    properties,
                    "parameter"
            );

            JsonObject parameterMetadata = optionalObject(
                    root,
                    "parameters"
            );

            JsonObject header = optionalObject(
                    root,
                    "header"
            );

            double fillValue = optionalNumber(
                    header,
                    "fill_value",
                    -999.0
            );

            Map<String, ParameterMetadata> metadata =
                    new LinkedHashMap<>();

            for (String code : PARAMETERS) {
                JsonObject item = optionalObject(
                        parameterMetadata,
                        code
                );

                String units = optionalString(item, "units");
                String longName = optionalString(item, "longname");

                if (units.isEmpty()) {
                    throw new IOException(
                            "NASA POWER did not provide units for "
                                    + code
                    );
                }

                metadata.put(
                        code,
                        new ParameterMetadata(
                                code,
                                units,
                                longName
                        )
                );
            }

            Map<String, JsonObject> sourceSeries =
                    new LinkedHashMap<>();

            for (String code : PARAMETERS) {
                sourceSeries.put(
                        code,
                        requiredObject(parameterData, code)
                );
            }

            JsonObject firstSeries =
                    sourceSeries.get(PARAMETERS[0]);

            List<String> dates = new ArrayList<>(
                    firstSeries.keySet()
            );

            Collections.sort(dates);

            if (dates.isEmpty()) {
                throw new IOException(
                        "NASA POWER returned no daily observations."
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
                            "NASA POWER returned a date outside "
                                    + "the requested range: " + dateKey
                    );
                }

                Map<String, Double> values =
                        new LinkedHashMap<>();

                for (String code : PARAMETERS) {
                    JsonObject series = sourceSeries.get(code);
                    JsonElement element = series.get(dateKey);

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

                    validateParameterValue(
                            code,
                            value,
                            isoDate
                    );

                    values.put(code, value);
                }

                records.add(
                        new DailyRecord(isoDate, values)
                );
            }

            /*
             * NASA POWER may return actual point coordinates
             * in GeoJSON geometry.coordinates:
             * [longitude, latitude, elevation].
             *
             * Header coordinates remain a fallback.
             */
            double actualLatitude = optionalNumber(
                    header,
                    "latitude",
                    requestedLatitude
            );

            double actualLongitude = optionalNumber(
                    header,
                    "longitude",
                    requestedLongitude
            );

            Double actualElevationMeters = null;

            JsonObject geometry = optionalObject(
                    root,
                    "geometry"
            );

            if (geometry.has("coordinates")
                    && geometry.get("coordinates").isJsonArray()) {

                JsonArray coordinates =
                        geometry.getAsJsonArray("coordinates");

                if (coordinates.size() < 2) {
                    throw new IOException(
                            "Invalid NASA POWER geometry coordinates."
                    );
                }

                try {
                    double geometryLongitude =
                            coordinates.get(0).getAsDouble();

                    double geometryLatitude =
                            coordinates.get(1).getAsDouble();

                    if (!finite(geometryLongitude)
                            || !finite(geometryLatitude)
                            || geometryLongitude < -180.0
                            || geometryLongitude > 180.0
                            || geometryLatitude < -90.0
                            || geometryLatitude > 90.0) {
                        throw new IOException(
                                "NASA POWER returned invalid geometry coordinates."
                        );
                    }

                    actualLongitude = geometryLongitude;
                    actualLatitude = geometryLatitude;

                    if (coordinates.size() >= 3
                            && !coordinates.get(2).isJsonNull()) {

                        double elevation =
                                coordinates.get(2).getAsDouble();

                        if (!finite(elevation)) {
                            throw new IOException(
                                    "Invalid NASA POWER elevation."
                            );
                        }

                        actualElevationMeters = elevation;
                    }

                } catch (RuntimeException exception) {
                    throw new IOException(
                            "Unable to parse NASA POWER geometry coordinates.",
                            exception
                    );
                }
            }

            String timeStandard = optionalString(
                    header,
                    "time_standard"
            );

            if (timeStandard.isEmpty()) {
                timeStandard = TIME_STANDARD;
            }

            String apiVersion = optionalString(
                    optionalObject(header, "api"),
                    "version"
            );

            List<String> sourceNames = readStringArray(
                    header,
                    "sources"
            );

            return new DailyResponse(
                    requestedLatitude,
                    requestedLongitude,
                    actualLatitude,
                    actualLongitude,
                    actualElevationMeters,
                    requestedStartDate,
                    requestedEndDate,
                    retrievedAtMillis,
                    requestUrl,
                    timeStandard,
                    apiVersion,
                    sourceNames,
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

    private static void validateParameterValue(
            String code,
            Double value,
            String date
    ) throws IOException {

        if (value == null) {
            return;
        }

        if ("PRECTOTCORR".equals(code)
                || "ALLSKY_SFC_SW_DWN".equals(code)) {

            if (value < 0.0) {
                throw new IOException(
                        "Negative " + code + " value on " + date
                );
            }
        }

        if ("T2M".equals(code)
                || "T2M_MAX".equals(code)
                || "T2M_MIN".equals(code)) {

            if (value < -100.0 || value > 70.0) {
                throw new IOException(
                        "Implausible " + code + " value on " + date
                );
            }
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
                        "Non-finite " + code + " value on " + date
                );
            }

            if (Math.abs(value - fillValue) < 0.000001
                    || Math.abs(value + 999.0) < 0.000001) {
                return null;
            }

            return value;

        } catch (RuntimeException exception) {
            throw new IOException(
                    "Invalid " + code + " value on " + date,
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
                    "Missing NASA POWER object: " + key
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
                        "Invalid NASA POWER metadata number: " + key
                );
            }

            return value;

        } catch (RuntimeException exception) {
            throw new IOException(
                    "Invalid NASA POWER metadata number: " + key,
                    exception
            );
        }
    }

    private static List<String> readStringArray(
            JsonObject parent,
            String key
    ) {

        List<String> result = new ArrayList<>();

        if (parent == null
                || !parent.has(key)
                || !parent.get(key).isJsonArray()) {
            return result;
        }

        for (JsonElement element :
                parent.getAsJsonArray(key)) {

            if (element != null && !element.isJsonNull()) {
                result.add(element.getAsString());
            }
        }

        return result;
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

    private static void validateDateRange(
            String startDate,
            String endDate
    ) {

        validateApiDate(startDate);
        validateApiDate(endDate);

        if (startDate.compareTo(endDate) > 0) {
            throw new IllegalArgumentException(
                    "Start date must not be after end date."
            );
        }
    }

    private static void validateApiDate(String value) {

        if (value == null || !value.matches("\\d{8}")) {
            throw new IllegalArgumentException(
                    "Date must use YYYYMMDD."
            );
        }

        SimpleDateFormat format =
                new SimpleDateFormat("yyyyMMdd", Locale.ROOT);

        format.setLenient(false);
        format.setTimeZone(TimeZone.getTimeZone("UTC"));

        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(value, position);

        if (parsed == null
                || position.getIndex() != value.length()) {
            throw new IllegalArgumentException(
                    "Invalid calendar date: " + value
            );
        }
    }

    private static String toIsoDate(String value) {
        return value.substring(0, 4)
                + "-"
                + value.substring(4, 6)
                + "-"
                + value.substring(6, 8);
    }

    private static String joinParameters() {
        StringBuilder builder = new StringBuilder();

        for (int i = 0; i < PARAMETERS.length; i++) {
            if (i > 0) {
                builder.append(",");
            }

            builder.append(PARAMETERS[i]);
        }

        return builder.toString();
    }

    private static String readLimited(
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
            int total = 0;
            int count;

            while ((count = input.read(buffer)) != -1) {
                total += count;

                if (total > MAX_RESPONSE_BYTES) {
                    throw new IOException(
                            "NASA POWER response exceeds size limit."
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

        public Double getValue(String parameterCode) {
            return values.get(parameterCode);
        }

        public Map<String, Double> getValues() {
            return values;
        }

        public boolean hasValue(String parameterCode) {
            return values.containsKey(parameterCode)
                    && values.get(parameterCode) != null;
        }
    }

    public static final class DailyResponse {

        private final double requestedLatitude;
        private final double requestedLongitude;
        private final double actualLatitude;
        private final double actualLongitude;
        private final Double actualElevationMeters;

        private final String requestedStartDate;
        private final String requestedEndDate;
        private final long retrievedAtMillis;
        private final String requestUrl;
        private final String timeStandard;
        private final String apiVersion;

        private final List<String> sourceNames;
        private final Map<String, ParameterMetadata> parameters;
        private final List<DailyRecord> records;

        private DailyResponse(
                double requestedLatitude,
                double requestedLongitude,
                double actualLatitude,
                double actualLongitude,
                Double actualElevationMeters,
                String requestedStartDate,
                String requestedEndDate,
                long retrievedAtMillis,
                String requestUrl,
                String timeStandard,
                String apiVersion,
                List<String> sourceNames,
                Map<String, ParameterMetadata> parameters,
                List<DailyRecord> records
        ) {
            this.requestedLatitude = requestedLatitude;
            this.requestedLongitude = requestedLongitude;
            this.actualLatitude = actualLatitude;
            this.actualLongitude = actualLongitude;
            this.actualElevationMeters = actualElevationMeters;

            this.requestedStartDate = requestedStartDate;
            this.requestedEndDate = requestedEndDate;
            this.retrievedAtMillis = retrievedAtMillis;
            this.requestUrl = requestUrl;
            this.timeStandard = timeStandard;
            this.apiVersion = apiVersion;

            this.sourceNames = Collections.unmodifiableList(
                    new ArrayList<>(sourceNames)
            );

            this.parameters = Collections.unmodifiableMap(
                    new LinkedHashMap<>(parameters)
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

        public Double getActualElevationMeters() {
            return actualElevationMeters;
        }

        public String getRequestedStartDate() {
            return requestedStartDate;
        }

        public String getRequestedEndDate() {
            return requestedEndDate;
        }

        public long getRetrievedAtMillis() {
            return retrievedAtMillis;
        }

        public String getRequestUrl() {
            return requestUrl;
        }

        public String getTimeStandard() {
            return timeStandard;
        }

        public String getApiVersion() {
            return apiVersion;
        }

        public List<String> getSourceNames() {
            return sourceNames;
        }

        public Map<String, ParameterMetadata> getParameters() {
            return parameters;
        }

        public List<DailyRecord> getRecords() {
            return records;
        }

        public String getSourceName() {
            return "NASA POWER Daily API";
        }

        public String getSourceUrl() {
            return BASE_URL;
        }

        public String getDataClassification() {
            return "HISTORICAL_GRIDDED_METEOROLOGICAL_DATA";
        }

        public String getSpatialResolutionNote() {
            return "Parameter-dependent original source resolution; "
                    + "not represented by one common grid size.";
        }
    }
}
