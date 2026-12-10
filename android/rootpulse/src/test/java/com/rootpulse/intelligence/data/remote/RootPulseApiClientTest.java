package com.rootpulse.intelligence.data.remote;

import org.junit.Test;

import java.io.IOException;

import static org.junit.Assert.*;

public class RootPulseApiClientTest {

    @Test
    public void parsesHealthyServiceWithoutClaimingEffectiveRainfall() throws Exception {
        RootPulseApiClient.HealthStatus status =
                RootPulseApiClient.parseHealthResponse(
                        "{\"status\":\"ok\","
                                + "\"service\":\"rootpulse-rainfall-api\","
                                + "\"authentication_configured\":true,"
                                + "\"effective_rainfall_calculated\":false}");

        assertEquals("rootpulse-rainfall-api", status.getService());
        assertTrue(status.isAuthenticationConfigured());
        assertFalse(status.isEffectiveRainfallCalculated());
    }

    @Test(expected = IOException.class)
    public void rejectsUnexpectedServiceIdentity() throws Exception {
        RootPulseApiClient.parseHealthResponse(
                "{\"status\":\"ok\",\"service\":\"other-api\"}");
    }

    @Test(expected = IOException.class)
    public void rejectsMalformedJson() throws Exception {
        RootPulseApiClient.parseHealthResponse("{not-json");
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsHttpBaseUrl() {
        new RootPulseApiClient("http://example.org");
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsMissingBaseUrl() {
        new RootPulseApiClient(" ");
    }
}
