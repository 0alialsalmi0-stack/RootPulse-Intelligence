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
    public void propagatesExpiredPilotSessionAsAuthenticationFailure() {
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example",
                () -> { throw new RootPulseGatewayException(401, "session expired"); },
                url -> { throw new AssertionError("Network must not be called"); });

        RootPulseGatewayException failure = assertThrows(
                RootPulseGatewayException.class, client::getDataSources);
        assertEquals(401, failure.getStatusCode());
        assertTrue(failure.isAuthenticationFailure());
    }

    @Test
    public void evaluatesPersistedFarmerPlotAndRequestsServerSideAssessmentHistory() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + farmId + "/plots/" + plotId + "/assessments/evaluate"),
                200, "{\"assessment_id\":\"assessment-1\","
                        + "\"status\":\"PARTIAL\",\"persistence\":\"POSTGRESQL\","
                        + "\"data\":{\"assessment_status\":\"DEFERRED\"}}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        RootPulseGatewayClient.GatewayResponse response = client.evaluateSavedFarmPlot(
                farmId, plotId, "2026-12-21", 7, null);

        assertEquals(200, response.getStatusCode());
        assertEquals("/api/rootpulse/v1/farms/" + farmId + "/plots/" + plotId
                + "/assessments/evaluate", fake.getURL().getPath());
        assertEquals("Bearer session-token", fake.headers.get("Authorization"));
        assertNotNull(fake.headers.get("Idempotency-Key"));
        String payload = fake.requestBody.toString("UTF-8");
        assertTrue(payload.contains("\"assessment_date\":\"2026-12-21\""));
        assertTrue(payload.contains("\"forecast_days\":7"));
        assertFalse(payload.contains("\"operations\""));
    }

    @Test
    public void preservesSafe422DiagnosticAndRequestIdWithoutLeakingSecrets() throws Exception {
        String requestId = "123e4567-e89b-12d3-a456-426614174000";
        com.google.gson.JsonObject detail = new com.google.gson.JsonObject();
        detail.addProperty("request_id", requestId);
        detail.addProperty("error", "farm_assessment_failed");
        detail.addProperty("detail", "Farm location is missing. token=do-not-show "
                + "https://provider.example/private?signature=hidden");
        com.google.gson.JsonObject body = new com.google.gson.JsonObject();
        body.add("detail", detail);
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + "123e4567-e89b-12d3-a456-426614174000/plots/"
                        + "123e4567-e89b-12d3-a456-426614174001/assessments/evaluate"),
                422, body.toString());
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        RootPulseGatewayException failure = assertThrows(
                RootPulseGatewayException.class,
                () -> client.evaluateSavedFarmPlot(
                        "123e4567-e89b-12d3-a456-426614174000",
                        "123e4567-e89b-12d3-a456-426614174001",
                        "2026-12-27", 7, null));

        assertEquals(422, failure.getStatusCode());
        assertEquals("farm_assessment_failed", failure.getErrorCode());
        assertEquals(requestId, failure.getRequestId());
        assertTrue(failure.getServerDetail().contains("Farm location is missing."));
        assertFalse(failure.getMessage().contains("do-not-show"));
        assertFalse(failure.getMessage().contains("signature=hidden"));
    }

    @Test
    public void getsSavedPlotAssessmentHistoryWithAuthenticatedFarmAndPlotScope() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        com.google.gson.JsonObject row = new com.google.gson.JsonObject();
        row.addProperty("assessment_id", "a1");
        row.addProperty("assessment_date", "2026-12-21");
        row.addProperty("status", "PARTIAL");
        com.google.gson.JsonArray rows = new com.google.gson.JsonArray();
        rows.add(row);
        com.google.gson.JsonObject payload = new com.google.gson.JsonObject();
        payload.addProperty("count", 1);
        payload.addProperty("persistence", "POSTGRESQL");
        payload.add("data", rows);
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + farmId + "/assessments?plot_id=" + plotId),
                200, payload.toString());
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        RootPulseGatewayClient.GatewayResponse response =
                client.getSavedPlotAssessments(farmId, plotId);

        assertEquals(200, response.getStatusCode());
        assertTrue(fake.getURL().getPath().endsWith(
                "/farms/" + farmId + "/assessments"));
        assertTrue(fake.getURL().getQuery().contains("plot_id=" + plotId));
        assertEquals("GET", fake.getRequestMethod());
        assertEquals("Bearer session-token", fake.headers.get("Authorization"));
        assertNull(fake.headers.get("Idempotency-Key"));
        assertTrue(response.getBody().contains("assessment_id"));
    }


    @Test
    public void collectsCropIndependentEvidenceForSavedPlot() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + farmId + "/plots/" + plotId + "/evidence/collect"),
                200, "{\"snapshot_id\":\"snapshot-1\",\"status\":\"PARTIAL\"}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        RootPulseGatewayClient.GatewayResponse response = client.collectSavedPlotEvidence(
                farmId, plotId, "2026-12-24", 7);

        assertEquals(200, response.getStatusCode());
        assertEquals("POST", fake.getRequestMethod());
        assertEquals("/api/rootpulse/v1/farms/" + farmId + "/plots/" + plotId
                + "/evidence/collect", fake.getURL().getPath());
        assertEquals("Bearer session-token", fake.headers.get("Authorization"));
        assertNotNull(fake.headers.get("Idempotency-Key"));
        String payload = fake.requestBody.toString("UTF-8");
        assertTrue(payload.contains("\"assessment_date\":\"2026-12-24\""));
        assertTrue(payload.contains("\"forecast_days\":7"));
        assertFalse("Collection endpoint must not require a crop code",
                payload.contains("crop_code"));
    }

    @Test
    public void readsSavedPlotEvidenceHistoryWithOwnerScopedGatewayPath() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + farmId + "/plots/" + plotId + "/evidence"),
                200, "{\"count\":1,\"data\":[{\"status\":\"PARTIAL\"}]}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        RootPulseGatewayClient.GatewayResponse response =
                client.getSavedPlotEvidenceHistory(farmId, plotId);

        assertEquals(200, response.getStatusCode());
        assertEquals("GET", fake.getRequestMethod());
        assertEquals("Bearer session-token", fake.headers.get("Authorization"));
        assertNull(fake.headers.get("Idempotency-Key"));
        assertTrue(response.getBody().contains("PARTIAL"));
    }


    @Test
    public void readsSavedPlotIntelligenceFromTheOwnerScopedGatewayPath() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + farmId + "/plots/" + plotId + "/intelligence"),
                200, "{\"data\":{\"status\":\"INSUFFICIENT_TEMPORAL_EVIDENCE\"}}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        RootPulseGatewayClient.GatewayResponse response =
                client.getSavedPlotIntelligence(farmId, plotId);

        assertEquals(200, response.getStatusCode());
        assertEquals("GET", fake.getRequestMethod());
        assertEquals("Bearer session-token", fake.headers.get("Authorization"));
        assertNull(fake.headers.get("Idempotency-Key"));
        assertTrue(fake.getURL().getPath().endsWith("/intelligence"));
        assertTrue(response.getBody().contains("INSUFFICIENT_TEMPORAL_EVIDENCE"));
    }

    @Test
    public void rejectsInvalidParcelIntelligenceIdentifiersBeforeNetworkCall() {
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token",
                url -> { throw new AssertionError("Network must not be called"); });
        String farmId = "123e4567-e89b-12d3-a456-426614174000";

        assertThrows(IllegalArgumentException.class,
                () -> client.getSavedPlotIntelligence("farm-1", "plot-1"));
        assertThrows(IllegalArgumentException.class,
                () -> client.getSavedPlotIntelligence(farmId, "../other"));
    }

    @Test
    public void readsOneSavedPlotEvidenceSnapshotWithAuthenticatedOwnerScopedPath() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        String snapshotId = "123e4567-e89b-12d3-a456-426614174002";
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + farmId + "/plots/" + plotId + "/evidence/" + snapshotId),
                200, "{\"data\":{\"snapshot_id\":\"" + snapshotId
                        + "\",\"result\":{\"sources\":{}}}}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        RootPulseGatewayClient.GatewayResponse response =
                client.getSavedPlotEvidenceSnapshot(farmId, plotId, snapshotId);

        assertEquals(200, response.getStatusCode());
        assertEquals("GET", fake.getRequestMethod());
        assertEquals("Bearer session-token", fake.headers.get("Authorization"));
        assertTrue(fake.getURL().getPath().endsWith("/evidence/" + snapshotId));
        assertNull(fake.headers.get("Idempotency-Key"));
        assertTrue(response.getBody().contains(snapshotId));
    }

    @Test
    public void rejectsInvalidCropIndependentEvidenceRequestBeforeNetworkCall() {
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token",
                url -> { throw new AssertionError("Network must not be called"); });
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";

        assertThrows(IllegalArgumentException.class,
                () -> client.collectSavedPlotEvidence(farmId, plotId, "2026-02-30", 7));
        assertThrows(IllegalArgumentException.class,
                () -> client.collectSavedPlotEvidence("farm-1", plotId, "2026-12-24", 7));
        assertThrows(IllegalArgumentException.class,
                () -> client.collectSavedPlotEvidence(farmId, plotId, "2026-12-24", 0));
        assertThrows(IllegalArgumentException.class,
                () -> client.getSavedPlotEvidenceHistory(farmId, "../other"));
    }

    @Test
    public void rejectsInvalidPersistedFarmPlotAssessmentInputsBeforeNetworkCall() {
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token",
                url -> { throw new AssertionError("Network must not be called"); });
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateSavedFarmPlot("farm-1", plotId, "2026-12-21", 7, null));
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateSavedFarmPlot(farmId, "plot-1", "2026-12-21", 7, null));
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateSavedFarmPlot(farmId, plotId, "2026-02-30", 7, null));
        assertThrows(IllegalArgumentException.class,
                () -> client.evaluateSavedFarmPlot(farmId, plotId, "2026-12-21", 8, null));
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

    @Test
    public void sendsFarmerCreateRequestsWithStableIdempotencyKeysAndUuidRoutes() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        FakeHttpsConnection farmResponse = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms"),
                200, "{\"data\":{\"farm_id\":\"" + farmId + "\"}}");
        RootPulseGatewayClient farmClient = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> farmResponse);
        com.google.gson.JsonObject farm = new com.google.gson.JsonObject();
        farm.addProperty("name", "Farm");
        farm.addProperty("client_farm_id", "local-farm-001");
        farmClient.createFarm(farm, "farm-event-00000001");
        assertEquals("/api/rootpulse/v1/farms", farmResponse.getURL().getPath());
        assertEquals("farm-event-00000001", farmResponse.headers.get("Idempotency-Key"));
        assertTrue(farmResponse.requestBody.toString("UTF-8").contains("local-farm-001"));

        FakeHttpsConnection plotResponse = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/" + farmId + "/plots"),
                200, "{}");
        RootPulseGatewayClient plotClient = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> plotResponse);
        com.google.gson.JsonObject plot = new com.google.gson.JsonObject();
        plot.addProperty("name", "Plot");
        plot.addProperty("client_plot_id", "local-plot-001");
        plot.add("geometry_geojson", new com.google.gson.JsonObject());
        plotClient.createPlot(farmId, plot, "plot-event-00000001");
        assertEquals("plot-event-00000001", plotResponse.headers.get("Idempotency-Key"));

        FakeHttpsConnection operationResponse = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/" + farmId + "/operations"),
                200, "{}");
        RootPulseGatewayClient operationClient = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> operationResponse);
        com.google.gson.JsonObject operation = new com.google.gson.JsonObject();
        operation.addProperty("type", "FIELD_OBSERVATION");
        operation.addProperty("client_operation_id", "123e4567-e89b-12d3-a456-426614174001");
        operation.addProperty("occurred_at", "2026-12-21T08:00:00Z");
        operationClient.createFarmOperation(farmId, operation, "operation-event-0001");
        assertEquals("operation-event-0001", operationResponse.headers.get("Idempotency-Key"));
        assertTrue(operationResponse.requestBody.toString("UTF-8")
                .contains("123e4567-e89b-12d3-a456-426614174001"));
    }

    @Test
    public void preservesPlotIdInFarmOperationGatewayRoute() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + farmId + "/operations?plot_id=" + plotId),
                200, "{\"data\":{\"operation_id\":\"op-1\"}}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);
        com.google.gson.JsonObject operation = new com.google.gson.JsonObject();
        operation.addProperty("type", "FIELD_OBSERVATION");
        operation.addProperty("client_operation_id",
                "123e4567-e89b-12d3-a456-426614174002");
        operation.addProperty("occurred_at", "2026-12-21T08:00:00Z");
        operation.addProperty("quantity_basis", "NOT_QUANTIFIED");
        client.createFarmOperation(farmId, plotId, operation, "operation-event-0002");
        assertEquals(plotId, fake.getURL().getQuery().substring("plot_id=".length()));
        assertEquals("operation-event-0002", fake.headers.get("Idempotency-Key"));
    }

    @Test
    public void archivesFarmWithAuthenticatedDeleteAndStableIdempotencyKey() throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/" + farmId),
                200, "{\"farm_id\":\"" + farmId + "\",\"archived\":true}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        client.archiveFarm(farmId, "farm-archive-event-0001");

        assertEquals("DELETE", fake.getRequestMethod());
        assertEquals("/api/rootpulse/v1/farms/" + farmId, fake.getURL().getPath());
        assertEquals("Bearer session-token", fake.headers.get("Authorization"));
        assertEquals("farm-archive-event-0001", fake.headers.get("Idempotency-Key"));
    }

    @Test
    public void archivesPlotAndTreatsAlreadyArchivedNotFoundAsIdempotentSuccess()
            throws Exception {
        String farmId = "123e4567-e89b-12d3-a456-426614174000";
        String plotId = "123e4567-e89b-12d3-a456-426614174001";
        FakeHttpsConnection fake = new FakeHttpsConnection(
                new URL("https://gateway.example/api/rootpulse/v1/farms/"
                        + farmId + "/plots/" + plotId),
                404, "{\"detail\":\"not found\"}");
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token", url -> fake);

        RootPulseGatewayClient.GatewayResponse response =
                client.archivePlot(farmId, plotId, "plot-archive-event-0001");

        assertEquals(404, response.getStatusCode());
        assertEquals("DELETE", fake.getRequestMethod());
        assertEquals("/api/rootpulse/v1/farms/" + farmId + "/plots/" + plotId,
                fake.getURL().getPath());
        assertEquals("plot-archive-event-0001", fake.headers.get("Idempotency-Key"));
    }

    @Test
    public void rejectsNonUuidFarmIdsBeforeOpeningConnection() {
        RootPulseGatewayClient client = new RootPulseGatewayClient(
                "https://gateway.example", () -> "session-token",
                url -> { throw new AssertionError("Network must not be called"); });
        com.google.gson.JsonObject payload = new com.google.gson.JsonObject();
        assertThrows(IllegalArgumentException.class,
                () -> client.createPlot("../admin", payload, "plot-event-0000001"));
        assertThrows(IllegalArgumentException.class,
                () -> client.createFarmOperation("farm-1", payload, "operation-event-0001"));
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
        assertEquals("/api/rootpulse/v1/farms/123e4567-e89b-12d3-a456-426614174000/plots/123e4567-e89b-12d3-a456-426614174001/evidence/collect",
                RootPulseGatewayClient.routePath("farms/123e4567-e89b-12d3-a456-426614174000/plots/123e4567-e89b-12d3-a456-426614174001/evidence/collect"));
        assertThrows(IllegalArgumentException.class,
                () -> new RootPulseGatewayClient("https://gateway.example", () -> "session-token").postIdempotent(
                        "farms/123e4567-e89b-12d3-a456-426614174000/plots/123e4567-e89b-12d3-a456-426614174001/evidence",
                        new com.google.gson.JsonObject(), "evidence-event-000001"));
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
