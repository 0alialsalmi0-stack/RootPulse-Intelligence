package com.rootpulse.integration;

import com.google.gson.JsonObject;
import com.google.gson.JsonElement;
import com.google.gson.JsonArray;
import com.google.gson.JsonParser;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;

/**
 * Android client for the authenticated RootPulse gateway.
 *
 * The standalone pilot uses RootPulse's short-lived pilot JWT routes. A future
 * Genoua host integration may proxy the same contract through its own BFF.
 * ROOTPULSE_API_TOKEN remains server-side and is never accepted or stored here.
 *
 * Call methods from a worker thread, never the Android main thread.
 */
public final class RootPulseGatewayClient {
    public static final String API_PREFIX = "/api/rootpulse/v1";
    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 60000;
    private static final int MAX_RESPONSE_BYTES = 2 * 1024 * 1024;
    private static final int MAX_REQUEST_BYTES = 2 * 1024 * 1024;

    private final String baseUrl;
    private final AccessTokenProvider tokenProvider;
    private final ConnectionFactory connectionFactory;

    public RootPulseGatewayClient(String baseUrl, AccessTokenProvider tokenProvider) {
        this(baseUrl, tokenProvider, url -> (HttpURLConnection) url.openConnection());
    }

    RootPulseGatewayClient(
            String baseUrl, AccessTokenProvider tokenProvider,
            ConnectionFactory connectionFactory) {
        this.baseUrl = normalizeBaseUrl(baseUrl);
        if (tokenProvider == null) {
            throw new IllegalArgumentException("An authenticated session token provider is required.");
        }
        if (connectionFactory == null) {
            throw new IllegalArgumentException("HTTP connection factory is required.");
        }
        this.tokenProvider = tokenProvider;
        this.connectionFactory = connectionFactory;
    }

    interface ConnectionFactory {
        HttpURLConnection open(URL url) throws IOException;
    }

    /** Archive a previously synchronized farm. A 404 is an idempotent terminal state. */
    public GatewayResponse archiveFarm(String farmId, String idempotencyKey) throws IOException {
        String route = "farms/" + requireUuidPathSegment(farmId);
        try {
            return execute("DELETE", route, null, validateIdempotencyKey(idempotencyKey));
        } catch (RootPulseGatewayException missing) {
            if (missing.getStatusCode() == 404) return new GatewayResponse(404, "{}");
            throw missing;
        }
    }

    /** Archive a previously synchronized plot. A 404 is an idempotent terminal state. */
    public GatewayResponse archivePlot(String farmId, String plotId, String idempotencyKey)
            throws IOException {
        String route = "farms/" + requireUuidPathSegment(farmId)
                + "/plots/" + requireUuidPathSegment(plotId);
        try {
            return execute("DELETE", route, null, validateIdempotencyKey(idempotencyKey));
        } catch (RootPulseGatewayException missing) {
            if (missing.getStatusCode() == 404) return new GatewayResponse(404, "{}");
            throw missing;
        }
    }

    /** Create a farm using its stable local ID as the server idempotency identity. */
    public GatewayResponse createFarm(JsonObject request, String idempotencyKey)
            throws IOException {
        requireNonEmptyString(request, "client_farm_id");
        return postIdempotent("farms", request, idempotencyKey);
    }

    /** Create a plot under a previously acknowledged remote farm ID. */
    public GatewayResponse createPlot(String farmId, JsonObject request, String idempotencyKey)
            throws IOException {
        requireNonEmptyString(request, "client_plot_id");
        return postIdempotent("farms/" + requireUuidPathSegment(farmId) + "/plots",
                request, idempotencyKey);
    }

    /** Create a field operation with a stable client_operation_id in its JSON body. */
    public GatewayResponse createFarmOperation(
            String farmId, JsonObject request, String idempotencyKey) throws IOException {
        return createFarmOperation(farmId, null, request, idempotencyKey);
    }

    /** Create a farm operation and retain its optional plot association. */
    public GatewayResponse createFarmOperation(
            String farmId, String plotId, JsonObject request, String idempotencyKey)
            throws IOException {
        requireUuidPathSegment(requireNonEmptyString(request, "client_operation_id"));
        String route = "farms/" + requireUuidPathSegment(farmId) + "/operations";
        if (plotId != null && !plotId.trim().isEmpty()) {
            route += "?plot_id=" + requireUuidPathSegment(plotId);
        }
        return postIdempotent(route, request, idempotencyKey);
    }

    private static String requireNonEmptyString(JsonObject request, String field) {
        if (request == null || !request.has(field) || request.get(field).isJsonNull()
                || !request.get(field).isJsonPrimitive()
                || !request.getAsJsonPrimitive(field).isString()
                || request.get(field).getAsString().trim().isEmpty()) {
            throw new IllegalArgumentException(field + " must be a non-empty string.");
        }
        return request.get(field).getAsString().trim();
    }

    private static String requireUuidPathSegment(String value) {
        if (value == null) throw new IllegalArgumentException("A remote UUID is required.");
        try {
            return UUID.fromString(value).toString();
        } catch (IllegalArgumentException invalid) {
            throw new IllegalArgumentException("Remote record ID must be a canonical UUID.", invalid);
        }
    }

    public GatewayResponse validatePlot(JsonObject request) throws IOException {
        return post("plots/validate", request);
    }

    public GatewayResponse collectFarmEvidence(JsonObject request) throws IOException {
        return post("agronomy/farm-evidence/collect", request);
    }

    public GatewayResponse evaluateFarmEvidence(JsonObject request) throws IOException {
        return post("agronomy/farm-evidence/evaluate", request);
    }

    /**
     * Builds the standard farm-evidence evaluation request from the host app's
     * saved farm context and local operation history.
     */
    public GatewayResponse evaluateFarm(
            JsonObject farm, String assessmentDate, int forecastDays,
            com.google.gson.JsonArray operations, JsonObject waterBalance)
            throws IOException {
        if (farm == null || !farm.has("farm_id")
                || !farm.get("farm_id").isJsonPrimitive()
                || !farm.getAsJsonPrimitive("farm_id").isString()
                || farm.get("farm_id").getAsString().trim().isEmpty()
                || !isCoordinate(farm, "latitude", -90.0, 90.0)
                || !isCoordinate(farm, "longitude", -180.0, 180.0)) {
            throw new IllegalArgumentException(
                    "Farm context must include a non-empty farm_id and valid numeric latitude/longitude.");
        }
        if (!isCanonicalIsoDate(assessmentDate)) {
            throw new IllegalArgumentException(
                    "Assessment date must be a real calendar date in canonical YYYY-MM-DD.");
        }
        if (forecastDays < 1 || forecastDays > 7) {
            throw new IllegalArgumentException("Forecast days must be between 1 and 7.");
        }
        com.google.gson.JsonObject request = new com.google.gson.JsonObject();
        request.add("farm", farm.deepCopy());
        request.addProperty("assessment_date", assessmentDate);
        request.addProperty("forecast_days", forecastDays);
        request.add("operations", operations == null
                ? new com.google.gson.JsonArray() : operations.deepCopy());
        if (waterBalance != null) request.add("water_balance", waterBalance.deepCopy());
        return evaluateFarmEvidence(request);
    }

    /**
     * Evaluate a previously synchronized farm/plot pair. The server loads the
     * persisted field-operation history and stores the dated assessment.
     */
    /** Read persisted assessments for one synchronized plot, newest first. */
    public GatewayResponse getSavedPlotAssessments(
            String remoteFarmId, String remotePlotId) throws IOException {
        String farmId = requireUuidPathSegment(remoteFarmId);
        String plotId = requireUuidPathSegment(remotePlotId);
        return execute("GET", "farms/" + farmId
                + "/assessments?plot_id=" + plotId, null);
    }

    public GatewayResponse evaluateSavedFarmPlot(
            String remoteFarmId, String remotePlotId,
            String assessmentDate, int forecastDays, JsonObject waterBalance)
            throws IOException {
        String farmId = requireUuidPathSegment(remoteFarmId);
        String plotId = requireUuidPathSegment(remotePlotId);
        if (!isCanonicalIsoDate(assessmentDate)) {
            throw new IllegalArgumentException(
                    "Assessment date must be a real calendar date in canonical YYYY-MM-DD.");
        }
        if (forecastDays < 1 || forecastDays > 7) {
            throw new IllegalArgumentException("Forecast days must be between 1 and 7.");
        }
        JsonObject request = new JsonObject();
        request.addProperty("assessment_date", assessmentDate);
        request.addProperty("forecast_days", forecastDays);
        if (waterBalance != null) request.add("water_balance", waterBalance.deepCopy());
        return post("farms/" + farmId + "/plots/" + plotId
                + "/assessments/evaluate", request);
    }

    /** Collect and persist crop-independent evidence for a synchronized plot. */
    public GatewayResponse collectSavedPlotEvidence(
            String remoteFarmId, String remotePlotId,
            String assessmentDate, int forecastDays) throws IOException {
        String farmId = requireUuidPathSegment(remoteFarmId);
        String plotId = requireUuidPathSegment(remotePlotId);
        if (!isCanonicalIsoDate(assessmentDate)) {
            throw new IllegalArgumentException(
                    "Assessment date must be a real calendar date in canonical YYYY-MM-DD.");
        }
        if (forecastDays < 1 || forecastDays > 7) {
            throw new IllegalArgumentException("Forecast days must be between 1 and 7.");
        }
        JsonObject request = new JsonObject();
        request.addProperty("assessment_date", assessmentDate);
        request.addProperty("forecast_days", forecastDays);
        return post("farms/" + farmId + "/plots/" + plotId + "/evidence/collect",
                request);
    }

    /** Read crop-independent evidence history for a synchronized plot. */
    public GatewayResponse getSavedPlotEvidenceHistory(
            String remoteFarmId, String remotePlotId) throws IOException {
        String farmId = requireUuidPathSegment(remoteFarmId);
        String plotId = requireUuidPathSegment(remotePlotId);
        return execute("GET", "farms/" + farmId + "/plots/" + plotId + "/evidence", null);
    }

    /** Read the descriptive temporal intelligence view for one saved plot. */
    public GatewayResponse getSavedPlotIntelligence(
            String remoteFarmId, String remotePlotId, int limit) throws IOException {
        String farmId = requireUuidPathSegment(remoteFarmId);
        String plotId = requireUuidPathSegment(remotePlotId);
        if (limit < 1 || limit > 50) {
            throw new IllegalArgumentException("Intelligence history limit must be from 1 to 50.");
        }
        return execute("GET", "farms/" + farmId + "/plots/" + plotId
                + "/intelligence?limit=" + limit, null);
    }

    /** Read one immutable evidence snapshot, including its source payload and provenance. */
    public GatewayResponse getSavedPlotEvidenceSnapshot(
            String remoteFarmId, String remotePlotId, String snapshotId) throws IOException {
        String farmId = requireUuidPathSegment(remoteFarmId);
        String plotId = requireUuidPathSegment(remotePlotId);
        String id = requireUuidPathSegment(snapshotId);
        return execute("GET", "farms/" + farmId + "/plots/" + plotId
                + "/evidence/" + id, null);
    }

    public GatewayResponse requestDailyIrrigationAssessment(JsonObject request)
            throws IOException {
        return post("agronomy/irrigation-advisory/daily", request);
    }

    public GatewayResponse getDataSources() throws IOException {
        return execute("GET", "data-sources", null);
    }

    public GatewayResponse searchEarthObservation(JsonObject request) throws IOException {
        return post("earth-observation/search", request);
    }

    public GatewayResponse processSentinel2Scene(JsonObject request) throws IOException {
        return post("earth-observation/sentinel-2/process", request);
    }

    public GatewayResponse getWaporMapsets() throws IOException {
        return execute("GET", "earth-observation/wapor/mapsets", null);
    }

    public GatewayResponse summarizeWaporForPlot(JsonObject request) throws IOException {
        return post("earth-observation/wapor/summary", request);
    }

    public GatewayResponse assessWeatherHazards(JsonObject request) throws IOException {
        return post("agronomy/weather-hazards/assess", request);
    }

    public GatewayResponse analyzeSrtmCatchment(JsonObject request) throws IOException {
        return post("hydrology/srtm/catchment/analyze", request);
    }

    public GatewayResponse aggregateImergBasinRainfall(JsonObject request) throws IOException {
        return post("hydrology/imerg/basin/aggregate", request);
    }

    public GatewayResponse screenFlashFloodRisk(JsonObject request) throws IOException {
        return post("hydrology/flash-flood/screen", request);
    }

    public GatewayResponse resolveYemenCropReferences(JsonObject request) throws IOException {
        return post("agronomy/references/yemen/resolve", request);
    }

    public GatewayResponse assessDatePalmGraphiolaContext(JsonObject request) throws IOException {
        return post("agronomy/crop-health/graphiola/context", request);
    }

    public GatewayResponse assessRedPalmWeevilSurveillance(JsonObject request) throws IOException {
        return post("agronomy/crop-health/red-palm-weevil/surveillance", request);
    }

    public GatewayResponse assessBactroceraZonataSurveillance(JsonObject request) throws IOException {
        return post("agronomy/crop-health/bactrocera-zonata/surveillance", request);
    }

    public GatewayResponse assessCoffeeBerryMothDifferential(JsonObject request) throws IOException {
        return post("agronomy/crop-health/coffee-berry-moth/differential", request);
    }

    public GatewayResponse assessSorghumEarlyPestSurveillance(JsonObject request) throws IOException {
        return post("agronomy/crop-health/sorghum/early-pest-surveillance", request);
    }

    private GatewayResponse post(String route, JsonObject request) throws IOException {
        return postIdempotent(route, request, UUID.randomUUID().toString());
    }

    /**
     * Executes a POST with a caller-owned idempotency key. Reuse the same key
     * when retrying the same logical operation after a timeout or lost response.
     */
    public GatewayResponse postIdempotent(
            String route, JsonObject request, String idempotencyKey) throws IOException {
        if (request == null) throw new IllegalArgumentException("Request JSON is required.");
        String key = validateIdempotencyKey(idempotencyKey);
        return execute("POST", route, request.toString(), key);
    }

    private GatewayResponse execute(String method, String route, String body)
            throws IOException {
        return execute(method, route, body, null);
    }

    private GatewayResponse execute(
            String method, String route, String body, String idempotencyKey)
            throws IOException {
        if (("GET".equals(method) && !isSupportedGetRoute(route))
                || ("POST".equals(method) && !isSupportedPostRoute(route))
                || ("DELETE".equals(method) && !isSupportedDeleteRoute(route))
                || (!"GET".equals(method) && !"POST".equals(method) && !"DELETE".equals(method))) {
            throw new IllegalArgumentException("Unsupported gateway method/route combination.");
        }
        String token = validateBearerToken(tokenProvider.getAccessToken());
        HttpURLConnection connection = null;
        try {
            URL url = new URL(baseUrl + routePath(route));
            connection = connectionFactory.open(url);
            if (!(connection instanceof javax.net.ssl.HttpsURLConnection)) {
                throw new IOException("Gateway transport must use HTTPS.");
            }
            connection.setRequestMethod(method);
            connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
            connection.setReadTimeout(READ_TIMEOUT_MS);
            connection.setUseCaches(false);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("Accept", "application/json");
            connection.setRequestProperty("Authorization", "Bearer " + token);
            connection.setRequestProperty("X-Request-ID", UUID.randomUUID().toString());
            if ("POST".equals(method) || "DELETE".equals(method)) {
                connection.setRequestProperty("Idempotency-Key",
                        idempotencyKey == null ? UUID.randomUUID().toString() : idempotencyKey);
            }
            if (body != null) {
                byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                if (bytes.length > MAX_REQUEST_BYTES) {
                    throw new IllegalArgumentException("Request JSON exceeds the 2 MiB limit.");
                }
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                connection.setFixedLengthStreamingMode(bytes.length);
                try (OutputStream output = connection.getOutputStream()) {
                    output.write(bytes);
                }
            }

            int status = connection.getResponseCode();
            InputStream stream = status >= 200 && status < 300
                    ? connection.getInputStream() : connection.getErrorStream();
            String response = readLimited(stream, MAX_RESPONSE_BYTES);
            if (status < 200 || status >= 300) {
                throw parseGatewayFailure(status, response);
            }
            return new GatewayResponse(status, response);
        } finally {
            if (connection != null) connection.disconnect();
        }
    }


    /**
     * Extracts only bounded, non-secret diagnostics from a JSON error response.
     * Raw response bodies are never attached to exceptions or written to logs.
     */
    private static RootPulseGatewayException parseGatewayFailure(
            int status, String responseBody) {
        String errorCode = "";
        String requestId = "";
        String detail = "";
        try {
            JsonObject root = JsonParser.parseString(responseBody).getAsJsonObject();
            JsonElement rawDetail = root.get("detail");
            if (rawDetail != null && rawDetail.isJsonPrimitive()
                    && rawDetail.getAsJsonPrimitive().isString()) {
                detail = rawDetail.getAsString();
            } else if (rawDetail != null && rawDetail.isJsonObject()) {
                JsonObject object = rawDetail.getAsJsonObject();
                errorCode = safeCode(stringValue(object, "error"));
                requestId = safeRequestId(stringValue(object, "request_id"));
                detail = stringValue(object, "detail");
            } else if (rawDetail != null && rawDetail.isJsonArray()) {
                JsonArray errors = rawDetail.getAsJsonArray();
                if (!errors.isEmpty() && errors.get(0).isJsonObject()) {
                    JsonObject first = errors.get(0).getAsJsonObject();
                    detail = stringValue(first, "msg");
                    JsonElement location = first.get("loc");
                    if (location != null && location.isJsonArray()) {
                        StringBuilder path = new StringBuilder();
                        for (JsonElement part : location.getAsJsonArray()) {
                            if (!part.isJsonPrimitive()) continue;
                            String value = part.getAsString();
                            if (!value.matches("[A-Za-z0-9_]{1,48}")) continue;
                            if (path.length() > 0) path.append('.');
                            path.append(value);
                        }
                        if (path.length() > 0) detail = path + ": " + detail;
                    }
                }
            }
        } catch (RuntimeException ignored) {
            // Gateways may return non-JSON or malformed error bodies.
        }

        detail = sanitizeDiagnostic(detail);
        StringBuilder message = new StringBuilder(
                "RootPulse gateway returned HTTP ").append(status).append('.');
        if (!errorCode.isEmpty()) message.append(" Code: ").append(errorCode).append('.');
        if (!requestId.isEmpty()) message.append(" Request ID: ").append(requestId).append('.');
        if (!detail.isEmpty()) message.append(' ').append(detail);
        return new RootPulseGatewayException(
                status, message.toString(), errorCode, requestId, detail);
    }

    private static String stringValue(JsonObject object, String key) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()
                || !object.getAsJsonPrimitive(key).isString()) return "";
        return object.get(key).getAsString();
    }

    private static String safeCode(String value) {
        return value != null && value.matches("[A-Za-z0-9_-]{1,64}") ? value : "";
    }

    private static String safeRequestId(String value) {
        return value != null && value.matches("[A-Fa-f0-9-]{16,64}") ? value : "";
    }

    private static String sanitizeDiagnostic(String value) {
        if (value == null || value.trim().isEmpty()) return "";
        String safe = value.replaceAll("[\\p{Cntrl}]", " ")
                .replaceAll("(?i)https?://[^\\s]+", "[رابط محجوب]")
                .replaceAll("(?i)(bearer\\s+)[A-Za-z0-9._~+/-]{8,}", "$1[محجوب]")
                .replaceAll("(?i)(token|secret|password|authorization)\\s*[:=]\\s*[^\\s,;]+",
                        "$1=[محجوب]")
                .replaceAll("[\\s]{2,}", " ")
                .trim();
        if (safe.length() > 220) safe = safe.substring(0, 220).trim();
        return safe;
    }

    private static boolean isCoordinate(
            JsonObject object, String key, double minimum, double maximum) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()
                || !object.getAsJsonPrimitive(key).isNumber()) return false;
        try {
            double value = object.get(key).getAsDouble();
            return Double.isFinite(value) && value >= minimum && value <= maximum;
        } catch (RuntimeException ignored) {
            return false;
        }
    }

    private static boolean isCanonicalIsoDate(String value) {
        if (value == null || !value.matches("\\d{4}-\\d{2}-\\d{2}")) return false;
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        format.setLenient(false);
        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(value, position);
        return parsed != null && position.getIndex() == value.length()
                && value.equals(format.format(parsed));
    }

    static String normalizeBaseUrl(String value) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException("Gateway base URL is required.");
        }
        final URI uri;
        try {
            uri = URI.create(value.trim());
        } catch (IllegalArgumentException exception) {
            throw new IllegalArgumentException("Gateway base URL is invalid.", exception);
        }
        if (!"https".equalsIgnoreCase(uri.getScheme())
                || uri.getHost() == null
                || uri.getUserInfo() != null
                || uri.getQuery() != null
                || uri.getFragment() != null) {
            throw new IllegalArgumentException(
                    "Gateway URL must be HTTPS and cannot contain credentials, query, or fragment.");
        }
        String normalized = value.trim();
        while (normalized.endsWith("/")) {
            normalized = normalized.substring(0, normalized.length() - 1);
        }
        return normalized;
    }

    static String validateIdempotencyKey(String key) {
        if (key == null || !key.matches("[A-Za-z0-9._:-]{16,128}")) {
            throw new IllegalArgumentException(
                    "Idempotency key must contain 16 to 128 safe ASCII characters.");
        }
        return key;
    }

    static String validateBearerToken(String token) throws IOException {
        if (token == null || token.trim().isEmpty()
                || token.length() > 8192
                || token.indexOf('\n') >= 0 || token.indexOf('\r') >= 0
                || token.indexOf(' ') >= 0 || token.indexOf('\t') >= 0) {
            throw new IOException("Authenticated session token is missing or invalid.");
        }
        return token.trim();
    }

    static String routePath(String route) {
        // postIdempotent() is public for host-owned retry workflows. Never let
        // callers turn it into an arbitrary authenticated URL/path primitive.
        if (!isSupportedRoute(route)) {
            throw new IllegalArgumentException("Unsupported RootPulse gateway route.");
        }
        return API_PREFIX + "/" + route;
    }

    private static boolean isSupportedRoute(String route) {
        if (route == null) return false;
        if (route.matches("farms/[0-9a-fA-F-]{36}")
                || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}")
                || route.matches("farms/[0-9a-fA-F-]{36}/plots")
                || route.matches("farms/[0-9a-fA-F-]{36}/operations")
                || route.matches("farms/[0-9a-fA-F-]{36}/operations\\?plot_id=[0-9a-fA-F-]{36}")
                || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}/assessments/evaluate")
                || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}/evidence/collect")
                || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}/evidence")
                || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}/evidence/[0-9a-fA-F-]{36}")
                || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}/intelligence")
                || route.matches("farms/[0-9a-fA-F-]{36}/assessments\\?plot_id=[0-9a-fA-F-]{36}")) {
            String[] segments = route.split("/");
            try {
                UUID.fromString(segments[1]);
                if (route.contains("/plots/")) UUID.fromString(segments[3]);
                if (route.contains("/evidence/") && !route.endsWith("/evidence/collect")) {
                    UUID.fromString(segments[5]);
                }
                if (route.contains("?plot_id=")) {
                    UUID.fromString(route.substring(route.indexOf("?plot_id=") + 9));
                }
                return true;
            } catch (IllegalArgumentException invalid) {
                return false;
            }
        }
        switch (route) {
            case "farms":
            case "data-sources":
            case "plots/validate":
            case "agronomy/farm-evidence/collect":
            case "agronomy/farm-evidence/evaluate":
            case "agronomy/irrigation-advisory/daily":
            case "earth-observation/search":
            case "earth-observation/sentinel-2/process":
            case "earth-observation/wapor/mapsets":
            case "earth-observation/wapor/summary":
            case "agronomy/weather-hazards/assess":
            case "hydrology/srtm/catchment/analyze":
            case "hydrology/imerg/basin/aggregate":
            case "hydrology/flash-flood/screen":
            case "agronomy/references/yemen/resolve":
            case "agronomy/crop-health/graphiola/context":
            case "agronomy/crop-health/red-palm-weevil/surveillance":
            case "agronomy/crop-health/bactrocera-zonata/surveillance":
            case "agronomy/crop-health/coffee-berry-moth/differential":
            case "agronomy/crop-health/sorghum/early-pest-surveillance":
                return true;
            default:
                return false;
        }
    }
    private static boolean isSupportedGetRoute(String route) {
        return "data-sources".equals(route)
                || "earth-observation/wapor/mapsets".equals(route)
                || (route != null && (route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}/evidence")
                    || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}/evidence/[0-9a-fA-F-]{36}")
                    || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}/intelligence")))
                || (route != null
                    && route.matches("farms/[0-9a-fA-F-]{36}/assessments\\?plot_id=[0-9a-fA-F-]{36}"));
    }

    private static boolean isSupportedPostRoute(String route) {
        return isSupportedRoute(route) && !isSupportedGetRoute(route);
    }

    private static boolean isSupportedDeleteRoute(String route) {
        return route != null && (route.matches("farms/[0-9a-fA-F-]{36}")
                || route.matches("farms/[0-9a-fA-F-]{36}/plots/[0-9a-fA-F-]{36}"));
    }


    private static String readLimited(InputStream stream, int maximumBytes)
            throws IOException {
        if (stream == null) return "";
        try (InputStream input = stream;
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int count;
            int total = 0;
            while ((count = input.read(buffer)) != -1) {
                total += count;
                if (total > maximumBytes) {
                    throw new IOException("Gateway response exceeds the 2 MiB limit.");
                }
                output.write(buffer, 0, count);
            }
            return new String(output.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    public static final class GatewayResponse {
        private final int statusCode;
        private final String body;

        GatewayResponse(int statusCode, String body) {
            this.statusCode = statusCode;
            this.body = body == null ? "" : body;
        }

        public int getStatusCode() { return statusCode; }
        public String getBody() { return body; }
    }
}
