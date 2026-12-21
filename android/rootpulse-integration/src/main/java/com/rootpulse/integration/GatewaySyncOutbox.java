package com.rootpulse.integration;

import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.google.gson.JsonElement;
import com.google.gson.JsonParser;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

/**
 * Transaction-aware offline event outbox for the host application's SQLite DB.
 *
 * The host must call enqueue() inside the SAME SQLite transaction as its farm,
 * plot, or operation mutation. The host's WorkManager worker claims events,
 * sends them to its authenticated BFF with the stable idempotency key, then
 * acknowledges or schedules retry. No credentials are persisted here.
 */
public final class GatewaySyncOutbox {
    public static final String TABLE = "rootpulse_gateway_sync_outbox";
    public static final String PENDING = "PENDING";
    public static final String IN_FLIGHT = "IN_FLIGHT";
    public static final String ACKNOWLEDGED = "ACKNOWLEDGED";
    public static final String DEAD_LETTER = "DEAD_LETTER";
    private static final int MAX_PAYLOAD_CHARS = 1_000_000;
    private static final long BASE_RETRY_MS = 30_000L;
    private static final long MAX_RETRY_MS = 6L * 60L * 60L * 1000L;

    private GatewaySyncOutbox() { }

    /** Install once from the host database's onCreate/onUpgrade migration. */
    public static void installSchema(SQLiteDatabase db) {
        if (db == null) throw new IllegalArgumentException("SQLiteDatabase is required.");
        db.execSQL("CREATE TABLE IF NOT EXISTS " + TABLE + " ("
                + "event_id TEXT PRIMARY KEY NOT NULL,"
                + "owner_scope TEXT NOT NULL,"
                + "entity_type TEXT NOT NULL,"
                + "entity_id TEXT NOT NULL,"
                + "event_type TEXT NOT NULL,"
                + "payload_json TEXT NOT NULL,"
                + "idempotency_key TEXT NOT NULL UNIQUE,"
                + "status TEXT NOT NULL CHECK(status IN ('PENDING','IN_FLIGHT','ACKNOWLEDGED','DEAD_LETTER')),"
                + "attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),"
                + "next_attempt_at_ms INTEGER NOT NULL,"
                + "lease_until_ms INTEGER,"
                + "created_at_ms INTEGER NOT NULL,"
                + "updated_at_ms INTEGER NOT NULL,"
                + "last_error TEXT NOT NULL DEFAULT '',"
                + "remote_version TEXT"
                + ")");
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_rootpulse_outbox_claim "
                + "ON " + TABLE + "(owner_scope,status,next_attempt_at_ms,created_at_ms)");
    }

    /**
     * Enqueue atomically with the caller's domain mutation. ownerScope must be
     * an opaque, stable account subject from the host identity system, not a
     * display name, phone number, or user-supplied farm identifier.
     */
    public static String enqueue(
            SQLiteDatabase db, String ownerScope, String entityType, String entityId,
            String eventType, String payloadJson, String idempotencyKey, long nowMs) {
        requireTransaction(db);
        requireText(ownerScope, "ownerScope", 128);
        requireText(entityType, "entityType", 64);
        requireText(entityId, "entityId", 128);
        requireText(eventType, "eventType", 96);
        requireText(payloadJson, "payloadJson", MAX_PAYLOAD_CHARS);
        String key = RootPulseGatewayClient.validateIdempotencyKey(idempotencyKey);
        try {
            JsonElement parsed = JsonParser.parseString(payloadJson);
            if (!parsed.isJsonObject()) throw new IllegalArgumentException("Outbox payload must be a JSON object.");
        } catch (RuntimeException invalidJson) {
            throw new IllegalArgumentException("Outbox payload must be valid JSON object data.", invalidJson);
        }

        try (Cursor cursor = db.query(TABLE,
                new String[]{"event_id", "owner_scope", "entity_type", "entity_id", "event_type", "payload_json"},
                "idempotency_key = ?", new String[]{key}, null, null, null, "1")) {
            if (cursor.moveToFirst()) {
                boolean same = ownerScope.equals(cursor.getString(1))
                        && entityType.equals(cursor.getString(2))
                        && entityId.equals(cursor.getString(3))
                        && eventType.equals(cursor.getString(4))
                        && payloadJson.equals(cursor.getString(5));
                if (!same) {
                    throw new IllegalStateException(
                            "Idempotency key already belongs to a different owner or payload.");
                }
                return cursor.getString(0);
            }
        }

        String eventId = UUID.randomUUID().toString();
        ContentValues values = new ContentValues();
        values.put("event_id", eventId);
        values.put("owner_scope", ownerScope);
        values.put("entity_type", entityType);
        values.put("entity_id", entityId);
        values.put("event_type", eventType);
        values.put("payload_json", payloadJson);
        values.put("idempotency_key", key);
        values.put("status", PENDING);
        values.put("attempts", 0);
        values.put("next_attempt_at_ms", nowMs);
        values.putNull("lease_until_ms");
        values.put("created_at_ms", nowMs);
        values.put("updated_at_ms", nowMs);
        values.put("last_error", "");
        db.insertOrThrow(TABLE, null, values);
        return eventId;
    }

    /** Claim pending or expired-lease events for one authenticated account only. */
    public static List<OutboxEvent> claimBatch(
            SQLiteDatabase db, String ownerScope, long nowMs, long leaseDurationMs, int limit) {
        requireTransaction(db);
        requireText(ownerScope, "ownerScope", 128);
        if (leaseDurationMs < 1_000L || leaseDurationMs > 30L * 60L * 1000L) {
            throw new IllegalArgumentException("Lease duration must be between 1 second and 30 minutes.");
        }
        if (limit < 1 || limit > 100) throw new IllegalArgumentException("Batch limit must be 1..100.");

        // A live lease for this account means another worker owns the
        // ordered stream. Do not let a concurrent worker skip ahead to later
        // PENDING events while an earlier event is being dispatched.
        try (Cursor cursor = db.query(TABLE, new String[]{"event_id"},
                "owner_scope = ? AND status = ? AND lease_until_ms > ?",
                new String[]{ownerScope, IN_FLIGHT, String.valueOf(nowMs)},
                null, null, "created_at_ms ASC", "1")) {
            if (cursor.moveToFirst()) return Collections.emptyList();
        }

        List<OutboxEvent> candidates = new ArrayList<>();
        try (Cursor cursor = db.query(TABLE, null,
                "owner_scope = ? AND ((status = ? AND next_attempt_at_ms <= ?) "
                        + "OR (status = ? AND lease_until_ms <= ?)) "
                        + "AND NOT EXISTS (SELECT 1 FROM " + TABLE + " earlier "
                        + "WHERE earlier.owner_scope = " + TABLE + ".owner_scope "
                        + "AND earlier.status IN (?,?,?) "
                        + "AND (earlier.created_at_ms < " + TABLE + ".created_at_ms "
                        + "OR (earlier.created_at_ms = " + TABLE + ".created_at_ms "
                        + "AND earlier.event_id < " + TABLE + ".event_id)))",
                new String[]{ownerScope, PENDING, String.valueOf(nowMs),
                        IN_FLIGHT, String.valueOf(nowMs),
                        PENDING, IN_FLIGHT, DEAD_LETTER},
                null, null, "created_at_ms ASC, event_id ASC", String.valueOf(limit))) {
            while (cursor.moveToNext()) candidates.add(fromCursor(cursor));
        }

        List<OutboxEvent> claimed = new ArrayList<>();
        long leaseUntil = nowMs + leaseDurationMs;
        for (OutboxEvent event : candidates) {
            ContentValues update = new ContentValues();
            update.put("status", IN_FLIGHT);
            update.put("lease_until_ms", leaseUntil);
            update.put("updated_at_ms", nowMs);
            int changed = db.update(TABLE, update,
                    "event_id = ? AND owner_scope = ? AND status IN (?,?)",
                    new String[]{event.eventId, ownerScope, PENDING, IN_FLIGHT});
            if (changed == 1) {
                claimed.add(new OutboxEvent(event.eventId, event.ownerScope, event.entityType,
                        event.entityId, event.eventType, event.payloadJson, event.idempotencyKey,
                        IN_FLIGHT, event.attempts, leaseUntil, event.createdAtMs));
            }
        }
        return Collections.unmodifiableList(claimed);
    }

    public static boolean acknowledge(
            SQLiteDatabase db, String ownerScope, String eventId, String idempotencyKey,
            String remoteVersion, long nowMs) {
        requireTransaction(db);
        requireText(ownerScope, "ownerScope", 128);
        requireText(eventId, "eventId", 128);
        String key = RootPulseGatewayClient.validateIdempotencyKey(idempotencyKey);
        ContentValues update = new ContentValues();
        update.put("status", ACKNOWLEDGED);
        update.putNull("lease_until_ms");
        update.put("updated_at_ms", nowMs);
        if (remoteVersion == null || remoteVersion.trim().isEmpty()) update.putNull("remote_version");
        else update.put("remote_version", remoteVersion.trim());
        return db.update(TABLE, update,
                "event_id = ? AND owner_scope = ? AND idempotency_key = ? AND status = ?",
                new String[]{eventId, ownerScope, key, IN_FLIGHT}) == 1;
    }

    /** Retry with bounded exponential backoff; terminal failures go to DEAD_LETTER. */
    public static boolean retryLater(
            SQLiteDatabase db, String ownerScope, String eventId, String error,
            long nowMs, int maximumAttempts) {
        requireTransaction(db);
        requireText(ownerScope, "ownerScope", 128);
        requireText(eventId, "eventId", 128);
        if (maximumAttempts < 1 || maximumAttempts > 20) {
            throw new IllegalArgumentException("maximumAttempts must be 1..20.");
        }
        int attempts;
        try (Cursor cursor = db.query(TABLE, new String[]{"attempts"},
                "event_id = ? AND owner_scope = ? AND status = ?",
                new String[]{eventId, ownerScope, IN_FLIGHT}, null, null, null, "1")) {
            if (!cursor.moveToFirst()) return false;
            attempts = cursor.getInt(0) + 1;
        }
        long multiplier = 1L << Math.min(attempts - 1, 10);
        long delay = Math.min(MAX_RETRY_MS, BASE_RETRY_MS * multiplier);
        ContentValues update = new ContentValues();
        update.put("status", attempts >= maximumAttempts ? DEAD_LETTER : PENDING);
        update.put("attempts", attempts);
        update.put("next_attempt_at_ms", nowMs + delay);
        update.putNull("lease_until_ms");
        update.put("updated_at_ms", nowMs);
        update.put("last_error", safeErrorCode(error));
        return db.update(TABLE, update,
                "event_id = ? AND owner_scope = ? AND status = ?",
                new String[]{eventId, ownerScope, IN_FLIGHT}) == 1;
    }

    /** Move authorization/validation/conflict failures to review instead of retrying forever. */
    public static boolean rejectPermanently(
            SQLiteDatabase db, String ownerScope, String eventId, String error, long nowMs) {
        requireTransaction(db);
        requireText(ownerScope, "ownerScope", 128);
        requireText(eventId, "eventId", 128);
        ContentValues update = new ContentValues();
        update.put("status", DEAD_LETTER);
        update.putNull("lease_until_ms");
        update.put("updated_at_ms", nowMs);
        update.put("last_error", safeErrorCode(error));
        return db.update(TABLE, update,
                "event_id = ? AND owner_scope = ? AND status = ?",
                new String[]{eventId, ownerScope, IN_FLIGHT}) == 1;
    }

    /** Release claimed but unprocessed events when an earlier ordered event blocks the batch. */
    public static boolean releaseUnprocessed(
            SQLiteDatabase db, String ownerScope, String eventId, long nowMs) {
        requireTransaction(db);
        requireText(ownerScope, "ownerScope", 128);
        requireText(eventId, "eventId", 128);
        ContentValues update = new ContentValues();
        update.put("status", PENDING);
        update.put("next_attempt_at_ms", nowMs);
        update.putNull("lease_until_ms");
        update.put("updated_at_ms", nowMs);
        update.put("last_error", "BLOCKED_BY_PREVIOUS_EVENT");
        return db.update(TABLE, update,
                "event_id = ? AND owner_scope = ? AND status = ?",
                new String[]{eventId, ownerScope, IN_FLIGHT}) == 1;
    }

    /** Release events after 401 only; a 403 is an authorization failure, not an expired session. */
    public static boolean releaseForAuthentication(
            SQLiteDatabase db, String ownerScope, String eventId, long nowMs) {
        requireTransaction(db);
        requireText(ownerScope, "ownerScope", 128);
        requireText(eventId, "eventId", 128);
        ContentValues update = new ContentValues();
        update.put("status", PENDING);
        update.put("next_attempt_at_ms", nowMs);
        update.putNull("lease_until_ms");
        update.put("updated_at_ms", nowMs);
        update.put("last_error", "AUTHENTICATION_REQUIRED");
        return db.update(TABLE, update,
                "event_id = ? AND owner_scope = ? AND status = ?",
                new String[]{eventId, ownerScope, IN_FLIGHT}) == 1;
    }

    public static int countByStatus(SQLiteDatabase db, String ownerScope, String status) {
        if (db == null) throw new IllegalArgumentException("SQLiteDatabase is required.");
        requireText(ownerScope, "ownerScope", 128);
        requireText(status, "status", 32);
        try (Cursor cursor = db.rawQuery(
                "SELECT COUNT(*) FROM " + TABLE + " WHERE owner_scope = ? AND status = ?",
                new String[]{ownerScope, status})) {
            return cursor.moveToFirst() ? cursor.getInt(0) : 0;
        }
    }

    private static OutboxEvent fromCursor(Cursor c) {
        return new OutboxEvent(c.getString(c.getColumnIndexOrThrow("event_id")),
                c.getString(c.getColumnIndexOrThrow("owner_scope")),
                c.getString(c.getColumnIndexOrThrow("entity_type")),
                c.getString(c.getColumnIndexOrThrow("entity_id")),
                c.getString(c.getColumnIndexOrThrow("event_type")),
                c.getString(c.getColumnIndexOrThrow("payload_json")),
                c.getString(c.getColumnIndexOrThrow("idempotency_key")),
                c.getString(c.getColumnIndexOrThrow("status")),
                c.getInt(c.getColumnIndexOrThrow("attempts")),
                c.isNull(c.getColumnIndexOrThrow("lease_until_ms"))
                        ? null : c.getLong(c.getColumnIndexOrThrow("lease_until_ms")),
                c.getLong(c.getColumnIndexOrThrow("created_at_ms")));
    }

    private static void requireTransaction(SQLiteDatabase db) {
        if (db == null || !db.inTransaction()) {
            throw new IllegalStateException(
                    "Outbox writes and claims must run inside a SQLite transaction.");
        }
    }

    private static void requireText(String value, String name, int maximum) {
        if (value == null || value.trim().isEmpty() || value.length() > maximum) {
            throw new IllegalArgumentException(name + " is required and must be at most " + maximum + " characters.");
        }
    }

    private static String safeErrorCode(String value) {
        if (value == null || value.trim().isEmpty()) return "UNKNOWN_FAILURE";
        String normalized = value.trim().toUpperCase(Locale.ROOT);
        return normalized.matches("[A-Z0-9_:-]{1,128}")
                ? normalized : "RETRYABLE_FAILURE";
    }

    public static final class OutboxEvent {
        public final String eventId;
        public final String ownerScope;
        public final String entityType;
        public final String entityId;
        public final String eventType;
        public final String payloadJson;
        public final String idempotencyKey;
        public final String status;
        public final int attempts;
        public final Long leaseUntilMs;
        public final long createdAtMs;

        private OutboxEvent(String eventId, String ownerScope, String entityType,
                String entityId, String eventType, String payloadJson, String idempotencyKey,
                String status, int attempts, Long leaseUntilMs, long createdAtMs) {
            this.eventId = eventId;
            this.ownerScope = ownerScope;
            this.entityType = entityType;
            this.entityId = entityId;
            this.eventType = eventType;
            this.payloadJson = payloadJson;
            this.idempotencyKey = idempotencyKey;
            this.status = status;
            this.attempts = attempts;
            this.leaseUntilMs = leaseUntilMs;
            this.createdAtMs = createdAtMs;
        }
    }
}
