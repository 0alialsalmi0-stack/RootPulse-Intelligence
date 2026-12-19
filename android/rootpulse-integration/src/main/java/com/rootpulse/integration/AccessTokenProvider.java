package com.rootpulse.integration;

import java.io.IOException;

/**
 * Supplies a short-lived user access token from the host application's
 * authenticated session. Implementations must not return a RootPulse service
 * secret or persist a long-lived shared API token in the Android application.
 */
public interface AccessTokenProvider {
    String getAccessToken() throws IOException;
}
