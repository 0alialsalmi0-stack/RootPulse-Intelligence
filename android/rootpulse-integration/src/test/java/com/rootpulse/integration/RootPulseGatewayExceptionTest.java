package com.rootpulse.integration;

import org.junit.Test;

import static org.junit.Assert.*;

public final class RootPulseGatewayExceptionTest {
    @Test
    public void authenticationErrorsAreNotRetriedAutomatically() {
        RootPulseGatewayException unauthorized =
                new RootPulseGatewayException(401, "unauthorized");
        RootPulseGatewayException forbidden =
                new RootPulseGatewayException(403, "forbidden");
        assertTrue(unauthorized.isAuthenticationFailure());
        assertFalse(forbidden.isAuthenticationFailure());
        assertTrue(forbidden.isAuthorizationFailure());
        assertTrue(forbidden.isPermanentFailure());
        assertFalse(unauthorized.isRetryable());
        assertFalse(forbidden.isRetryable());
    }

    @Test
    public void transientHttpStatusesAreMarkedRetryable() {
        for (int status : new int[]{408, 425, 429, 500, 502, 503, 504}) {
            assertTrue("Expected retryable status " + status,
                    new RootPulseGatewayException(status, "temporary").isRetryable());
        }
    }

    @Test
    public void validationAndConflictErrorsArePermanent() {
        assertFalse(new RootPulseGatewayException(400, "bad request").isRetryable());
        assertFalse(new RootPulseGatewayException(422, "invalid geometry").isRetryable());
        assertTrue(new RootPulseGatewayException(409, "version conflict").isPermanentFailure());
        assertFalse(new RootPulseGatewayException(503, "upstream").isPermanentFailure());
    }
}
