package com.rootpulse.integration;

import java.io.IOException;

/** HTTP failure returned by the host application's authenticated RootPulse gateway. */
public final class RootPulseGatewayException extends IOException {
    private final int statusCode;
    private final boolean retryable;
    private final boolean authenticationFailure;

    public RootPulseGatewayException(int statusCode, String message) {
        super(message == null || message.trim().isEmpty()
                ? "RootPulse gateway request failed." : message);
        this.statusCode = statusCode;
        this.retryable = statusCode == 408 || statusCode == 425
                || statusCode == 429 || statusCode >= 500;
        this.authenticationFailure = statusCode == 401;
    }

    public int getStatusCode() { return statusCode; }
    public boolean isRetryable() { return retryable; }
    public boolean isAuthenticationFailure() { return authenticationFailure; }\n    public boolean isAuthorizationFailure() { return statusCode == 403; }\n    public boolean isPermanentFailure() {\n        return statusCode == 400 || statusCode == 403 || statusCode == 404\n                || statusCode == 409 || statusCode == 422;\n    }
}
