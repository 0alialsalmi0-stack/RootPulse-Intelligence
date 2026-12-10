package com.rootpulse.intelligence.data.remote;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Minimal client for the public RootPulse service health endpoint.
 *
 * The service token is intentionally not accepted by this class and must
 * never be shipped in the Android application. Protected API operations
 * require a separately designed user-authenticated backend gateway.
 */
public final class RootPulseApiClient {

    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 8000;

    private final String baseUrl;

    public RootPulseApiClient(String baseUrl) {
        if (baseUrl == null || baseUrl.trim().isEmpty()) {
            throw new IllegalArgumentException("RootPulse API base URL is not configured.");
        }
        String normalized = baseUrl.trim();
        while (normalized.endsWith("/")) {
            normalized = normalized.substring(0, normalized.length() - 1);
        }
        if (!normalized.startsWith("https://")) {
            throw new IllegalArgumentException("RootPulse API must use HTTPS.");
        }
        this.baseUrl = normalized;
    }

    public HealthStatus fetchHealth() throws IOException {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection)
                    new URL(baseUrl + "/healthz").openConnection();
            connection.setRequestMethod("GET");
            connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
            connection.setReadTimeout(READ_TIMEOUT_MS);
            connection.setUseCaches(false);
            connection.setRequestProperty("Accept", "application/json");

            int status = connection.getResponseCode();
            InputStream stream = status >= 200 && status < 300
                    ? connection.getInputStream()
                    : connection.getErrorStream();
            String body = readFully(stream);
            if (status < 200 || status >= 300) {
                throw new IOException("RootPulse API returned HTTP " + status);
            }
            return parseHealthResponse(body);
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    public static HealthStatus parseHealthResponse(String json)
            throws IOException {
        if (json == null || json.trim().isEmpty()) {
            throw new IOException("RootPulse health response is empty.");
        }
        try {
            JsonObject root = JsonParser.parseString(json).getAsJsonObject();
            String status = requiredString(root, "status");
            String service = requiredString(root, "service");
            boolean authConfigured = root.has("authentication_configured")
                    && root.get("authentication_configured").getAsBoolean();
            boolean effectiveRainfallCalculated =
                    root.has("effective_rainfall_calculated")
                            && root.get("effective_rainfall_calculated").getAsBoolean();
            if (!"ok".equalsIgnoreCase(status)
                    || !"rootpulse-rainfall-api".equals(service)) {
                throw new IOException("Unexpected RootPulse service identity or status.");
            }
            return new HealthStatus(
                    service, authConfigured, effectiveRainfallCalculated);
        } catch (IOException exception) {
            throw exception;
        } catch (RuntimeException exception) {
            throw new IOException("Invalid RootPulse health response.", exception);
        }
    }

    private static String requiredString(JsonObject root, String key)
            throws IOException {
        if (!root.has(key) || root.get(key).isJsonNull()
                || !root.get(key).isJsonPrimitive()) {
            throw new IOException("Missing health field: " + key);
        }
        String value = root.get(key).getAsString();
        if (value.trim().isEmpty()) {
            throw new IOException("Empty health field: " + key);
        }
        return value;
    }

    private static String readFully(InputStream stream) throws IOException {
        if (stream == null) {
            return "";
        }
        try (InputStream input = stream;
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }
            return new String(output.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    public static final class HealthStatus {
        private final String service;
        private final boolean authenticationConfigured;
        private final boolean effectiveRainfallCalculated;

        private HealthStatus(
                String service,
                boolean authenticationConfigured,
                boolean effectiveRainfallCalculated) {
            this.service = service;
            this.authenticationConfigured = authenticationConfigured;
            this.effectiveRainfallCalculated = effectiveRainfallCalculated;
        }

        public String getService() { return service; }
        public boolean isAuthenticationConfigured() { return authenticationConfigured; }
        public boolean isEffectiveRainfallCalculated() { return effectiveRainfallCalculated; }
    }
}
