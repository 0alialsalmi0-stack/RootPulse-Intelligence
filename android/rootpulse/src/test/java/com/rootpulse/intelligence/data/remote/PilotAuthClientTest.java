package com.rootpulse.intelligence.data.remote;

import org.junit.Test;

import java.io.IOException;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;

public final class PilotAuthClientTest {
    @Test
    public void parsesShortLivedBearerSession() throws Exception {
        PilotAuthClient.Session session = PilotAuthClient.parseSessionResponse(
                "{\"access_token\":\"header.payload.signature\","
                        + "\"token_type\":\"Bearer\",\"expires_in\":1800,"
                        + "\"scope\":\"rootpulse:pilot\"}",
                1000L);
        assertEquals("header.payload.signature", session.getAccessToken());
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

    private static void assertInvalidUrl(String value) throws Exception {
        try {
            PilotAuthClient.normalizeBaseUrl(value);
            fail("Expected URL to be rejected: " + value);
        } catch (IOException expected) {
            // Expected: pilot credentials must only be sent to a clean HTTPS origin.
        }
    }
}
