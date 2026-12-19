package com.rootpulse.integration;

import org.junit.Test;

import static org.junit.Assert.*;

public final class RootPulseGatewayClientTest {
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
    }
}
