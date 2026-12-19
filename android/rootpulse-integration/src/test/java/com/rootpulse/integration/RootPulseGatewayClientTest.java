package com.rootpulse.integration;

import org.junit.Test;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLPeerUnverifiedException;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.URL;
import java.security.Principal;
import java.security.cert.Certificate;
import java.util.HashMap;
import java.util.Map;

import static org.junit.Assert.*;

public final class RootPulseGatewayClientTest {
    @Test
    public void postsThroughHttpsBffWithSessionTokenAndNoRedirects() throws Exception {
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/agronomy/farm-evidence/collect"),
                200, "{\"request_id\":\"r1\",\"data\":{}}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example",
                () -> "short-lived-user-token",
                url -> {
                    assertEquals("/api/rootpulse/v1/agronomy/farm-evidence/collect",
                            url.getPath());
                    return fake;
                });
        com.google.gson.JsonObject payload = new com.google.gson.JsonObject();
        payload.addProperty("farm_id", "farm-1");
        RootPulseGatewayClient.GatewayResponse response =
                client.collectFarmEvidence(payload);

        assertEquals(200, response.getStatusCode());
        assertTrue(response.getBody().contains("request_id"));
        assertEquals("POST", fake.getRequestMethod());
        assertEquals("Bearer short-lived-user-token", fake.headers.get("Authorization"));
        assertEquals("application/json; charset=utf-8", fake.headers.get("Content-Type"));
        assertFalse("Authorization must not follow redirects",
                fake.getInstanceFollowRedirects());
        assertTrue(fake.requestBody.toString("UTF-8").contains("farm-1"));
        assertNotNull(fake.headers.get("X-Request-ID"));
        assertNotNull(fake.headers.get("Idempotency-Key"));
    }

    @Test
    public void reusesCallerProvidedIdempotencyKeyForLogicalPostRetry() throws Exception {
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/agronomy/farm-evidence/collect"),
                200, "{}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);
        com.google.gson.JsonObject payload = new com.google.gson.JsonObject();
        payload.addProperty("farm_id", "farm-1");

        client.postIdempotent("agronomy/farm-evidence/collect", payload,
                "farm-sync-event-000001");

        assertEquals("farm-sync-event-000001", fake.headers.get("Idempotency-Key"));
        assertThrows(IllegalArgumentException.class,
                () -> client.postIdempotent("agronomy/farm-evidence/collect",
                        payload, "short"));
    }

    @Test
    public void rejectsWrongHttpMethodForKnownRouteBeforeNetworkCall() {
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token",
                url -> { throw new AssertionError("Network must not be called"); });
        com.google.gson.JsonObject payload = new com.google.gson.JsonObject();
        assertThrows(IllegalArgumentException.class,
                () -> client.postIdempotent("data-sources", payload,
                        "farm-sync-event-000099"));
        assertThrows(IllegalArgumentException.class,
                () -> client.postIdempotent("earth-observation/wapor/mapsets", payload,
                        "farm-sync-event-000098"));
    }

    @Test
    public void buildsFarmEvaluationRequestFromSavedFarmContext() throws Exception {
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/agronomy/farm-evidence/evaluate"),
                200, "{\"request_id\":\"r2\",\"data\":{\"assessment_status\":\"DEFERRED\"}}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);
        com.google.gson.JsonObject farm = new com.google.gson.JsonObject();
        farm.addProperty("farm_id", "farm-1");
        farm.addProperty("latitude", 15.2);
        farm.addProperty("longitude", 49.1);
        farm.addProperty("crop_code", "TOMATO");

        client.evaluateFarm(farm, "2026-12-19", 7, null, null);
        String payload = fake.requestBody.toString("UTF-8");
        assertTrue(payload.contains("\"assessment_date\":\"2026-12-19\""));
        assertTrue(payload.contains("\"forecast_days\":7"));
        assertTrue(payload.contains("\"operations\":[]"));
        assertTrue(payload.contains("\"farm_id\":\"farm-1\""));
    }

    @Test
    public void rejectsInvalidFarmEvaluationInputsBeforeNetworkCall() {
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token",
                url -> { throw new AssertionError("Network must not be called"); });
        com.google.gson.JsonObject farm = new com.google.gson.JsonObject();
        farm.addProperty("farm_id", "farm-1");
        farm.addProperty("latitude", 15.2);
        farm.addProperty("longitude", 49.1);
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateFarm(farm, "19-12-2026", 7, null, null));
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateFarm(farm, "2026-12-19", 8, null, null));
    }

    @Test
    public void rejectsImpossibleAssessmentDatesAndOutOfRangeFarmCoordinates() {
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token",
                url -> { throw new AssertionError("Network must not be called"); });
        com.google.gson.JsonObject farm = new com.google.gson.JsonObject();
        farm.addProperty("farm_id", "farm-1");
        farm.addProperty("latitude", 15.2);
        farm.addProperty("longitude", 49.1);

        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateFarm(farm, "2026-02-30", 7, null, null));
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateFarm(farm, "2026-13-01", 7, null, null));
        farm.addProperty("latitude", 91.0);
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateFarm(farm, "2026-12-19", 7, null, null));
        farm.addProperty("latitude", 15.2);
        farm.addProperty("longitude", "49.1");
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateFarm(farm, "2026-12-19", 7, null, null));
        farm.addProperty("longitude", 49.1);
        farm.addProperty("farm_id", "   ");
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateFarm(farm, "2026-12-19", 7, null, null));
    }

    @Test
    public void mapsTransientGatewayResponseToRetryableFailure() throws Exception {
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/data-sources"),
                503, "{\"detail\":\"temporarily unavailable\"}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);
        try {
            client.getDataSources();
            fail("Expected gateway exception");
        } catch (RootPulseGatewayException exception) {
            assertEquals(503, exception.getStatusCode());
            assertTrue(exception.isRetryable());
            assertFalse(exception.isAuthenticationFailure());
        }
    }

    private static final class FakeHttpsConnection extends HttpsURLConnection {
        final Map<String, String> headers = new HashMap<>();
        final ByteArrayOutputStream requestBody = new ByteArrayOutputStream();
        private final int status;
        private final byte[] response;

        FakeHttpsConnection(URL url, int status, String response) {
            super(url);
            this.status = status;
            this.response = response.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        }

        @Override public void setRequestProperty(String key, String value) {
            headers.put(key, value);
        }
        @Override public java.io.OutputStream getOutputStream() { return requestBody; }
        @Override public java.io.InputStream getInputStream() {
            return new ByteArrayInputStream(response);
        }
        @Override public java.io.InputStream getErrorStream() {
            return new ByteArrayInputStream(response);
        }
        @Override public int getResponseCode() { return status; }
        @Override public void disconnect() { }
        @Override public boolean usingProxy() { return false; }
        @Override public void connect() { }
        @Override public String getCipherSuite() { return "TLS_FAKE"; }
        @Override public Certificate[] getLocalCertificates() { return null; }
        @Override public Certificate[] getServerCertificates() throws SSLPeerUnverifiedException {
            return new Certificate[0];
        }
        @Override public Principal getPeerPrincipal() throws SSLPeerUnverifiedException {
            return null;
        }
        @Override public Principal getLocalPrincipal() { return null; }
    }

    @Test
    public void requiresHttpsAndRejectsCredentialBearingGatewayUrls() {
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.normalizeBaseUrl("http://gateway.example"));
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.normalizeBaseUrl(
                        "https://user:password@gateway.example"));
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.normalizeBaseUrl(
                        "https://gateway.example?token=secret"));
        assertEquals("https://gateway.example",
                RootPulseGatewayClient.normalizeBaseUrl("https://gateway.example///"));
    }

    @Test
    public void validatesShortLivedBearerTokenWithoutAcceptingWhitespace() throws Exception {
        assertEquals("eyJhbGciOiJIUzI1NiJ9.payload.signature",
                RootPulseGatewayClient.validateBearerToken(
                        "eyJhbGciOiJIUzI1NiJ9.payload.signature"));
        assertThrows(java.io.IOException.class,
                () -> RootPulseGatewayClient.validateBearerToken(null));
        assertThrows(java.io.IOException.class,
                () -> RootPulseGatewayClient.validateBearerToken("token with spaces"));
        assertThrows(java.io.IOException.class,
                () -> RootPulseGatewayClient.validateBearerToken("token\r\nInjected: yes"));
    }

    @Test
    public void onlyUsesFixedVersionedGatewayRoutes() {
        assertEquals("/api/rootpulse/v1/plots/validate",
                RootPulseGatewayClient.routePath("plots/validate"));
        assertEquals("/api/rootpulse/v1/agronomy/farm-evidence/evaluate",
                RootPulseGatewayClient.routePath("agronomy/farm-evidence/evaluate"));
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.routePath("../admin"));
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.routePath("/admin"));
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.routePath("plots/validate?token=x"));
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.routePath("admin"));
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.routePath("plots/%2e%2e/admin"));
        assertThrows(IllegalArgumentException.class,
                () -> RootPulseGatewayClient.routePath("plots/validate/extra"));
    }
}
