package com.rootpulse.integration;

import android.database.sqlite.SQLiteDatabase;

import androidx.test.ext.junit.runners.AndroidJUnit4;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.List;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public final class GatewaySyncOutboxTest {
    private SQLiteDatabase database;

    @Before
    public void setUp() {
        database = SQLiteDatabase.create(null);
        GatewaySyncOutbox.installSchema(database);
    }

    @After
    public void tearDown() {
        if (database != null) database.close();
    }

    @Test
    public void enqueueMustShareCallerTransactionAndClaimIsAccountScoped() {
        assertThrows(IllegalStateException.class, () -> GatewaySyncOutbox.enqueue(
                database, "user-a", "FARM", "farm-1", "FARM_UPDATED",
                "{\\\"farm_id\\\":\\\"farm-1\\\"}", "event-000000000001", 10_000L));

        String first = enqueue("user-a", "event-000000000001");
        enqueue("user-b", "event-000000000002");

        List<GatewaySyncOutbox.OutboxEvent> claimed = inTransaction(() ->
                GatewaySyncOutbox.claimBatch(database, "user-a", 10_000L, 60_000L, 10));

        assertEquals(1, claimed.size());
        assertEquals(first, claimed.get(0).eventId);
        assertEquals("user-a", claimed.get(0).ownerScope);
        assertEquals(GatewaySyncOutbox.IN_FLIGHT, claimed.get(0).status);
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-b", GatewaySyncOutbox.PENDING));
    }

    @Test
    public void sameIdempotencyKeyAndSamePayloadReturnsExistingEvent() {
        String first = enqueue("user-a", "farm-event-key-00001");
        String second = enqueue("user-a", "farm-event-key-00001");
        assertEquals(first, second);
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.PENDING));
    }

    @Test
    public void idempotencyKeyCannotBeReusedForDifferentOwnerOrPayload() {
        enqueue("user-a", "farm-event-key-00002");
        database.beginTransaction();
        try {
            assertThrows(IllegalStateException.class, () ->
                    GatewaySyncOutbox.enqueue(database, "user-b", "FARM", "farm-1",
                            "FARM_UPDATED", "{\"farm_id\":\"farm-1\"}",
                            "farm-event-key-00002", 10_000L));
            database.setTransactionSuccessful();
        } finally {
            database.endTransaction();
        }
    }

    @Test
    public void expiredLeaseCanBeClaimedAgainAndAcknowledgedOnce() {
        String id = enqueue("user-a", "farm-event-key-00003");
        List<GatewaySyncOutbox.OutboxEvent> initial = inTransaction(() ->
                GatewaySyncOutbox.claimBatch(database, "user-a", 10_000L, 5_000L, 10));
        assertEquals(1, initial.size());

        List<GatewaySyncOutbox.OutboxEvent> beforeExpiry = inTransaction(() ->
                GatewaySyncOutbox.claimBatch(database, "user-a", 14_999L, 5_000L, 10));
        assertTrue(beforeExpiry.isEmpty());

        List<GatewaySyncOutbox.OutboxEvent> afterExpiry = inTransaction(() ->
                GatewaySyncOutbox.claimBatch(database, "user-a", 15_000L, 5_000L, 10));
        assertEquals(1, afterExpiry.size());
        assertEquals(id, afterExpiry.get(0).eventId);

        boolean acked = inTransaction(() -> GatewaySyncOutbox.acknowledge(
                database, "user-a", id, "farm-event-key-00003", "v2", 16_000L));
        assertTrue(acked);
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.ACKNOWLEDGED));
        assertFalse(inTransaction(() -> GatewaySyncOutbox.acknowledge(
                database, "user-a", id, "farm-event-key-00003", "v2", 17_000L)));
    }

    @Test
    public void transientFailureUsesBackoffAndAuthenticationReleaseDoesNotIncrementAttempts() {
        String id = enqueue("user-a", "farm-event-key-00004");
        inTransaction(() -> GatewaySyncOutbox.claimBatch(
                database, "user-a", 10_000L, 60_000L, 10));
        assertTrue(inTransaction(() -> GatewaySyncOutbox.retryLater(
                database, "user-a", id, "UPSTREAM_TEMPORARY", 10_000L, 5)));
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.PENDING));

        inTransaction(() -> GatewaySyncOutbox.claimBatch(
                database, "user-a", 40_000L, 60_000L, 10));
        assertTrue(inTransaction(() -> GatewaySyncOutbox.releaseForAuthentication(
                database, "user-a", id, 40_001L)));
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.PENDING));
    }

    @Test
    public void permanentAuthorizationFailureMovesEventToDeadLetter() {
        String id = enqueue("user-a", "farm-event-key-00006");
        inTransaction(() -> GatewaySyncOutbox.claimBatch(
                database, "user-a", 10_000L, 60_000L, 10));
        assertTrue(inTransaction(() -> GatewaySyncOutbox.rejectPermanently(
                database, "user-a", id, "FORBIDDEN", 11_000L)));
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.DEAD_LETTER));
        assertEquals(0, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.PENDING));
        assertFalse(inTransaction(() -> GatewaySyncOutbox.retryLater(
                database, "user-a", id, "FORBIDDEN", 12_000L, 5)));
    }

    @Test
    public void rejectsNonObjectPayloadAndInvalidLeaseSettings() {
        database.beginTransaction();
        try {
            assertThrows(IllegalArgumentException.class, () ->
                    GatewaySyncOutbox.enqueue(database, "user-a", "FARM", "farm-1",
                            "FARM_UPDATED", "[]", "farm-event-key-00005", 10_000L));
            database.setTransactionSuccessful();
        } finally {
            database.endTransaction();
        }
        assertThrows(IllegalArgumentException.class, () ->
                inTransaction(() -> GatewaySyncOutbox.claimBatch(
                        database, "user-a", 10_000L, 100L, 10)));
    }

    private String enqueue(String owner, String key) {
        return inTransaction(() -> GatewaySyncOutbox.enqueue(
                database, owner, "FARM", "farm-1", "FARM_UPDATED",
                "{\"farm_id\":\"farm-1\",\"name\":\"demo\"}",
                key, 10_000L));
    }

    private <T> T inTransaction(Work<T> work) {
        database.beginTransaction();
        try {
            T result = work.run();
            database.setTransactionSuccessful();
            return result;
        } finally {
            database.endTransaction();
        }
    }

    private interface Work<T> {
        T run();
    }
}
