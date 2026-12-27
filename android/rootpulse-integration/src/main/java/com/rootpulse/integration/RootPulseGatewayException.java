package com.rootpulse.integration;

import java.io.IOException;

/** HTTP failure returned by the host application's authenticated RootPulse gateway. */
public final class RootPulseGatewayException extends IOException {
    private final int statusCode;
    private final boolean retryable;
    private final boolean authenticationFailure;
    private final String errorCode;
    private final String requestId;
    private final String serverDetail;

    public RootPulseGatewayException(int statusCode, String message) {
        this(statusCode, message, "", "", "");
    }

    public RootPulseGatewayException(int statusCode, String message,
            String errorCode, String requestId, String serverDetail) {
        super(message == null || message.trim().isEmpty()
                ? "RootPulse gateway request failed." : message);
        this.statusCode = statusCode;
        this.retryable = statusCode == 408 || statusCode == 425
                || statusCode == 429 || statusCode >= 500;
        this.authenticationFailure = statusCode == 401;
        this.errorCode = errorCode == null ? "" : errorCode;
        this.requestId = requestId == null ? "" : requestId;
        this.serverDetail = serverDetail == null ? "" : serverDetail;
    }

    public int getStatusCode() { return statusCode; }
    public String getErrorCode() { return errorCode; }
    public String getRequestId() { return requestId; }
    public String getServerDetail() { return serverDetail; }
    public boolean isRetryable() { return retryable; }
    public boolean isAuthenticationFailure() { return authenticationFailure; }
    public boolean isAuthorizationFailure() { return statusCode == 403; }
    public boolean isPermanentFailure() {
        return statusCode == 400 || statusCode == 403 || statusCode == 404
                || statusCode == 409 || statusCode == 422;
    }
}
