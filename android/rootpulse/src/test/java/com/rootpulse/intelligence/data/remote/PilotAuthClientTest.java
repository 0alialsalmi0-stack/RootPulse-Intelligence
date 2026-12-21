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
