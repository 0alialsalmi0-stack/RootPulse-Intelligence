package com.rootpulse.integration;

import android.database.sqlite.SQLiteDatabase;

import java.io.IOException;
import java.util.Collections;
import java.util.List;

/**
 * Sequential outbox executor. The host schedules this from a background worker
 * and supplies an authenticated event handler that translates its event
 * payloads, resolves local-to-remote IDs, and calls RootPulseGatewayClient.
 *
 * Network I/O is never performed inside a SQLite transaction. A successful
 * handler return is the only path that acknowledges an event.
 */
public final class GatewaySyncRunner {
    private static final long LEASE_MS = 5L * 60L * 1000L;
    private static final int MAX_ATTEMPTS = 8;

    private GatewaySyncRunner() { }

    /**
     * Dispatch one ordered batch for exactly one signed-in account.
     * The handler must persist any FARM/PLOT remote-ID mapping before returning.
     */
    public static SyncResult runOnce(SQLiteDatabase db, String ownerScope,
            EventHandler handler, long nowMs, int batchLimit) {
        if (db == null) throw new IllegalArgumentException("SQLiteDatabase is required.");
        if (ownerScope == null || ownerScope.trim().isEmpty() || ownerScope.length() > 128) {
            throw new IllegalArgumentException("A stable authenticated owner scope is required.");
        }
        if (handler == null) throw new IllegalArgumentException("EventHandler is required.");

        List<GatewaySyncOutbox.OutboxEvent> events = inTransaction(db, () ->
                GatewaySyncOutbox.claimBatch(db, ownerScope, nowMs, LEASE_MS, batchLimit));
        int acknowledged = 0;
        int retried = 0;
        int rejected = 0;
        boolean authenticationRequired = false;
        boolean batchBlocked = false;

        for (int index = 0; index < events.size(); index++) {
            GatewaySyncOutbox.OutboxEvent event = events.get(index);
            if (batchBlocked) {
                inTransaction(db, () -> GatewaySyncOutbox.releaseUnprocessed(
                        db, ownerScope, event.eventId, nowMs));
                continue;
            }
            try {
                String remoteVersion = handler.dispatch(event);
                boolean acked = inTransaction(db, () -> GatewaySyncOutbox.acknowledge(
                        db, ownerScope, event.eventId, event.idempotencyKey,
                        remoteVersion, nowMs));
                if (acked) {
                    acknowledged++;
                } else {
                    // The lease/status changed while the handler was running.
                    // Do not send dependent events from a stale claimed batch.
                    retried++;
                    batchBlocked = true;
                }
            } catch (RootPulseGatewayException failure) {
                final String error = "HTTP_" + failure.getStatusCode();
                if (failure.isAuthenticationFailure()) {
                    inTransaction(db, () -> GatewaySyncOutbox.releaseForAuthentication(
                            db, ownerScope, event.eventId, nowMs));
                    authenticationRequired = true;
                } else if (failure.isPermanentFailure() || failure.isAuthorizationFailure()) {
                    inTransaction(db, () -> GatewaySyncOutbox.rejectPermanently(
                            db, ownerScope, event.eventId, error, nowMs));
                    rejected++;
                } else {
                    inTransaction(db, () -> GatewaySyncOutbox.retryLater(
                            db, ownerScope, event.eventId, error, nowMs, MAX_ATTEMPTS));
                    retried++;
                }
                // A failed event may be a parent FARM/PLOT record. Never send
                // later dependent events until this event is resolved.
                batchBlocked = true;
            } catch (IOException transientFailure) {
                inTransaction(db, () -> GatewaySyncOutbox.retryLater(
                        db, ownerScope, event.eventId, "NETWORK_IO_FAILURE",
                        nowMs, MAX_ATTEMPTS));
                retried++;
                batchBlocked = true;
            } catch (RuntimeException localFailure) {
                // A malformed host event or failed local mapping is not safe
                // to retry blindly. Quarantine it and stop dependent events.
                inTransaction(db, () -> GatewaySyncOutbox.rejectPermanently(
                        db, ownerScope, event.eventId, "LOCAL_HANDLER_FAILURE", nowMs));
                rejected++;
                batchBlocked = true;
            }
        }
        return new SyncResult(events.size(), acknowledged, retried, rejected,
                authenticationRequired);
    }

    private static <T> T inTransaction(SQLiteDatabase db, TransactionWork<T> work) {
        db.beginTransaction();
        try {
            T result = work.run();
            db.setTransactionSuccessful();
            return result;
        } finally {
            db.endTransaction();
        }
    }

    public interface EventHandler {
        /**
         * Send exactly one event. Return only after server persistence is
         * confirmed. For FARM_UPSERT/PLOT_UPSERT, store the returned remote UUID
         * through GatewayRemoteIdMap in the same local DB before returning.
         * Resolve parent remote IDs before sending dependent PLOT/OPERATION events.
         */
        String dispatch(GatewaySyncOutbox.OutboxEvent event) throws IOException;
    }

    private interface TransactionWork<T> {
        T run();
    }

    public static final class SyncResult {
        public final int claimed;
        public final int acknowledged;
        public final int retryScheduled;
        public final int deadLettered;
        public final boolean authenticationRequired;

        private SyncResult(int claimed, int acknowledged, int retryScheduled,
                int deadLettered, boolean authenticationRequired) {
            this.claimed = claimed;
            this.acknowledged = acknowledged;
            this.retryScheduled = retryScheduled;
            this.deadLettered = deadLettered;
            this.authenticationRequired = authenticationRequired;
        }
    }
}
