package com.rootpulse.integration;

import android.database.sqlite.SQLiteDatabase;

import androidx.test.ext.junit.runners.AndroidJUnit4;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.IOException;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public final class GatewaySyncRunnerTest {
    private SQLiteDatabase database;

    @Before public void setUp() {
        database = SQLiteDatabase.create(null);
        GatewaySyncOutbox.installSchema(database);
        GatewayRemoteIdMap.installSchema(database);
    }

    @After public void tearDown() {
        if (database != null) database.close();
    }

    @Test public void runnerAcknowledgesOnlyConfirmedEventsAndPausesAfter401() {
        enqueue("user-a", "farm-event-key-00101", "FARM_UPSERT", 10_001L);
        enqueue("user-a", "farm-event-key-00102", "PLOT_UPSERT", 10_002L);
        enqueue("user-a", "farm-event-key-00103", "OPERATION_CREATE", 10_003L);

        final int[] calls = {0};
        GatewaySyncRunner.SyncResult result = GatewaySyncRunner.runOnce(
                database, "user-a", event -> {
                    calls[0]++;
                    if (calls[0] == 2) throw new RootPulseGatewayException(401, "expired");
                    return "remote-version-1";
                }, 20_000L, 10);

        assertEquals(3, result.claimed);
        assertEquals(1, result.acknowledged);
        assertEquals(0, result.retryScheduled);
        assertEquals(0, result.deadLettered);
        assertTrue(result.authenticationRequired);
        assertEquals(2, calls[0]);
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.ACKNOWLEDGED));
        assertEquals(2, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.PENDING));
    }

    @Test public void transientParentFailureBlocksDependentEventsAndReleasesThem() {
        enqueue("user-a", "farm-event-key-00111", "FARM_UPSERT", 10_001L);
        enqueue("user-a", "farm-event-key-00112", "PLOT_UPSERT", 10_002L);

        final int[] calls = {0};
        GatewaySyncRunner.SyncResult result = GatewaySyncRunner.runOnce(
                database, "user-a", event -> {
                    calls[0]++;
                    throw new IOException("network");
                }, 20_000L, 10);

        assertEquals(2, result.claimed);
        assertEquals(0, result.acknowledged);
        assertEquals(1, result.retryScheduled);
        assertEquals(0, result.deadLettered);
        assertFalse(result.authenticationRequired);
        assertEquals(1, calls[0]);
        assertEquals(2, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.PENDING));

        GatewaySyncRunner.SyncResult beforeRetryWindow = GatewaySyncRunner.runOnce(
                database, "user-a", event -> {
                    fail("A later event must not overtake a parent waiting for retry.");
                    return null;
                }, 21_000L, 10);
        assertEquals(0, beforeRetryWindow.claimed);
    }

    @Test public void permanentParentFailureDeadLettersParentAndBlocksDependentEvents() {
        enqueue("user-a", "farm-event-key-00121", "FARM_UPSERT", 10_001L);
        enqueue("user-a", "farm-event-key-00122", "PLOT_UPSERT", 10_002L);

        final int[] calls = {0};
        GatewaySyncRunner.SyncResult result = GatewaySyncRunner.runOnce(
                database, "user-a", event -> {
                    calls[0]++;
                    throw new RootPulseGatewayException(403, "forbidden");
                }, 20_000L, 10);

        assertEquals(2, result.claimed);
        assertEquals(0, result.acknowledged);
        assertEquals(0, result.retryScheduled);
        assertEquals(1, result.deadLettered);
        assertFalse(result.authenticationRequired);
        assertEquals(1, calls[0]);
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.PENDING));
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.DEAD_LETTER));

        GatewaySyncRunner.SyncResult afterDeadLetter = GatewaySyncRunner.runOnce(
                database, "user-a", event -> {
                    fail("A later event must not overtake an unresolved dead letter.");
                    return null;
                }, 21_000L, 10);
        assertEquals(0, afterDeadLetter.claimed);
    }

    @Test public void concurrentWorkerCannotClaimLaterEventsWhileEarlierLeaseIsActive() {
        enqueue("user-a", "farm-event-key-00131", "FARM_UPSERT", 10_001L);
        enqueue("user-a", "farm-event-key-00132", "PLOT_UPSERT", 10_002L);

        database.beginTransaction();
        try {
            assertEquals(1, GatewaySyncOutbox.claimBatch(
                    database, "user-a", 20_000L, 300_000L, 1).size());
            database.setTransactionSuccessful();
        } finally {
            database.endTransaction();
        }

        GatewaySyncRunner.SyncResult secondWorker = GatewaySyncRunner.runOnce(
                database, "user-a", event -> {
                    fail("A concurrent worker must not overtake the active lease.");
                    return null;
                }, 21_000L, 10);

        assertEquals(0, secondWorker.claimed);
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.IN_FLIGHT));
        assertEquals(1, GatewaySyncOutbox.countByStatus(
                database, "user-a", GatewaySyncOutbox.PENDING));
    }

    @Test public void remoteIdMappingIsDurableAndOwnerScoped() {
        String remoteFarm = "123e4567-e89b-12d3-a456-426614174000";
        database.beginTransaction();
        try {
            GatewayRemoteIdMap.put(database, "user-a", "FARM",
                    "local-farm-01", remoteFarm, 20_000L);
            database.setTransactionSuccessful();
        } finally {
            database.endTransaction();
        }
        assertEquals(remoteFarm, GatewayRemoteIdMap.get(
                database, "user-a", "FARM", "local-farm-01"));
        assertNull(GatewayRemoteIdMap.get(
                database, "user-b", "FARM", "local-farm-01"));

        database.beginTransaction();
        try {
            assertThrows(IllegalStateException.class, () ->
                    GatewayRemoteIdMap.put(database, "user-a", "FARM",
                            "local-farm-01",
                            "123e4567-e89b-12d3-a456-426614174001", 21_000L));
            database.setTransactionSuccessful();
        } finally {
            database.endTransaction();
        }
    }

    private void enqueue(String owner, String key, String type, long createdAt) {
        database.beginTransaction();
        try {
            GatewaySyncOutbox.enqueue(database, owner, "FARM", key, type,
                    "{\"event_type\":\"" + type + "\"}", key, createdAt);
            database.setTransactionSuccessful();
        } finally {
            database.endTransaction();
        }
    }
}
