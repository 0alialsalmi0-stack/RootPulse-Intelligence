package com.rootpulse.intelligence.data.remote;

import org.junit.Test;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;

public final class PilotAuthClientTest {
    @Test
    public void parsesShortLivedBearerSession() throws Exception {
        String token = pilotToken("pilot-owner", 1801L, "rootpulse:pilot");
        PilotAuthClient.Session session = PilotAuthClient.parseSessionResponse(
                "{\"access_token\":\"" + token + "\","
                        + "\"token_type\":\"Bearer\",\"expires_in\":1800,"
                        + "\"scope\":\"rootpulse:pilot\"}",
                1000L);
        assertEquals(token, session.getAccessToken());
        assertEquals("pilot-owner", session.getSubject());
        assertEquals(1_801_000L, session.getExpiresAtEpochMillis());
    }

    @Test
    public void rejectsInvalidScopeAndLifetime() throws Exception {
        String invalid = "{\"access_token\":\"token\",\"token_type\":\"Bearer\","
                + "\"expires_in\":3600,\"scope\":\"rootpulse:admin\"}";
        try {
            PilotAuthClient.parseSessionResponse(invalid, 1000L);
            fail("Expected invalid pilot session to be rejected.");
        } catch (IOException expected) {
            // A pilot token must be Bearer, scoped, and no longer than 30 minutes.
        }
    }

    @Test
    public void requiresHttpsAndOriginOnlyBaseUrl() throws Exception {
        assertEquals("https://example.test",
                PilotAuthClient.normalizeBaseUrl("https://example.test/"));
        assertInvalidUrl("http://example.test");
        assertInvalidUrl("https://user:pass@example.test");
        assertInvalidUrl("https://example.test/api");
        assertInvalidUrl("https://example.test?token=secret");
    }

    @Test
    public void acceptsOnlyCompleteFarmerDatabaseReadiness() throws Exception {
        String ready = "{\"status\":\"ready\",\"checks\":{\"farmer_database\":{"
                + "\"ready\":true,\"configured\":true,\"reachable\":true,"
                + "\"schema_ready\":true,\"status\":\"READY\","
                + "\"migration_version\":\"2026_12_21_001\"}}}";
        PilotAuthClient.assertFarmerDatabaseReady(ready, 200);
    }

    @Test
    public void acceptsDeployedStagingLatestMigrationMarker() throws Exception {
        String ready = "{\\"status\\":\\"ready\\",\\"checks\\":{\\"farmer_database\\":{"
                + "\\"ready\\":true,\\"configured\\":true,\\"reachable\\":true,"
                + "\\"schema_ready\\":true,\\"status\\":\\"READY\\","
                + "\\"migration_version\\":\\"2026_12_21_001\\","
                + "\\"latest_migration_version\\":\\"2026_12_24_001\\"}}}";
        PilotAuthClient.assertFarmerDatabaseReady(ready, 200);
    }

    @Test
    public void rejectsLegacyBaseMigrationMarkerWithoutLatestMigrationProof() throws Exception {
        String incomplete = "{\\"status\\":\\"ready\\",\\"checks\\":{\\"farmer_database\\":{"
                + "\\"ready\\":true,\\"configured\\":true,\\"reachable\\":true,"
                + "\\"schema_ready\\":true,\\"status\\":\\"READY\\","
                + "\\"migration_version\\":\\"2026_12_21_001\\"}}}";
        try {
            PilotAuthClient.assertFarmerDatabaseReady(incomplete, 200);
            fail("The base migration alone must not satisfy Phase 1.4 readiness.");
        } catch (IOException expected) {
            assertEquals("الخادم استجاب، لكن فحص قاعدة بيانات المزارع لم يؤكد اكتمال المخطط.",
                    expected.getMessage());
        }
    }

    @Test
    public void explainsMissingFarmerDatabaseWithoutLeakingConnectionDetails() throws Exception {
        String missing = "{\"detail\":{\"message\":\"not ready\",\"readiness\":{"
                + "\"ready\":false,\"configured\":false,\"reachable\":false,"
                + "\"schema_ready\":false,\"status\":\"NOT_CONFIGURED\"}}}";
        try {
            PilotAuthClient.assertFarmerDatabaseReady(missing, 503);
            fail("Expected missing farmer database to block cloud sync.");
        } catch (IOException expected) {
            assertEquals("قاعدة بيانات المزارع غير مربوطة بالخادم بعد.", expected.getMessage());
        }
    }

    @Test
    public void explainsSchemaMigrationAndUnavailableDatabaseStates() throws Exception {
        String migrationMissing = "{\"detail\":{\"readiness\":{\"status\":\"MIGRATION_MISSING\"}}}";
        String unavailable = "{\"detail\":{\"readiness\":{\"status\":\"UNAVAILABLE\"}}}";
        assertReadinessBlocked(migrationMissing,
                "لم يطبق ترحيل جداول المزارع على قاعدة البيانات.");
        assertReadinessBlocked(unavailable,
                "الخادم لا يستطيع الاتصال بقاعدة بيانات المزارع.");
    }

    @Test
    public void explainsOldServerWithoutReadinessEndpoint() throws Exception {
        try {
            PilotAuthClient.assertFarmerDatabaseReady("{\"detail\":\"Not Found\"}", 404);
            fail("Expected a server without /readyz to be rejected.");
        } catch (IOException expected) {
            assertEquals("نسخة الخادم لا تتضمن فحص جاهزية قاعدة المزارع بعد.",
                    expected.getMessage());
        }
    }

    private static void assertReadinessBlocked(String body, String message) throws Exception {
        try {
            PilotAuthClient.assertFarmerDatabaseReady(body, 503);
            fail("Expected readiness to be blocked.");
        } catch (IOException expected) {
            assertEquals(message, expected.getMessage());
        }
    }

    private static String pilotToken(String subject, long expiresAt, String scope) {
        String header = encode("{\"alg\":\"HS256\",\"typ\":\"JWT\"}");
        String payload = encode("{\"iss\":\"rootpulse-independent-pilot\","
                + "\"aud\":\"rootpulse-android-pilot\","
                + "\"sub\":\"" + subject + "\","
                + "\"scope\":\"" + scope + "\","
                + "\"iat\":1,\"nbf\":1,\"exp\":" + expiresAt + "}");
        return header + "." + payload + ".signature";
    }

    private static String encode(String value) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(
                value.getBytes(StandardCharsets.UTF_8));
    }

    private static void assertInvalidUrl(String value) throws Exception {
        try {
            PilotAuthClient.normalizeBaseUrl(value);
            fail("Expected URL to be rejected: " + value);
        } catch (IOException expected) {
            // Expected: pilot credentials must only be sent to a clean HTTPS origin.
        }
    }
}
