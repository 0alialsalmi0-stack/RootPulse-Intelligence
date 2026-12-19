package com.rootpulse.genoua.sandbox;

import android.database.sqlite.SQLiteDatabase;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import com.rootpulse.integration.GatewaySyncOutbox;
import java.util.List;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class SandboxActivityTest {
    @Test public void hostShellLaunchesAndRunsLocalScenario() {
        try (ActivityScenario<SandboxActivity> scenario =
                     ActivityScenario.launch(SandboxActivity.class)) {
            scenario.onActivity(activity -> {
                assertNotNull(activity.findViewById(android.R.id.content));
                assertTrue(SandboxScenario.evidenceSummary().contains("DEMO_ONLY"));
            });
        }
    }

    @Test public void aarOutboxQueuesClaimsAndAcknowledgesOfflineEvent() {
        SQLiteDatabase db = SQLiteDatabase.create(null);
        try {
            db.beginTransaction();
            try {
                GatewaySyncOutbox.installSchema(db);
                GatewaySyncOutbox.enqueue(
                        db, "sandbox-account", "FARM", "farm-demo",
                        "FARM_CREATED", "{\"source\":\"synthetic-test\"}",
                        "sandbox-event-key-0001", 1_000L);
                db.setTransactionSuccessful();
            } finally {
                db.endTransaction();
            }

            db.beginTransaction();
            List<GatewaySyncOutbox.OutboxEvent> claimed;
            try {
                claimed = GatewaySyncOutbox.claimBatch(
                        db, "sandbox-account", 1_001L, 60_000L, 10);
                db.setTransactionSuccessful();
            } finally {
                db.endTransaction();
            }
            assertEquals(1, claimed.size());

            db.beginTransaction();
            try {
                assertTrue(GatewaySyncOutbox.acknowledge(
                        db, "sandbox-account", claimed.get(0).eventId,
                        "sandbox-event-key-0001", "demo-version-1", 1_002L));
                db.setTransactionSuccessful();
            } finally {
                db.endTransaction();
            }
            assertEquals(1, GatewaySyncOutbox.countByStatus(
                    db, "sandbox-account", GatewaySyncOutbox.ACKNOWLEDGED));
        } finally {
            db.close();
        }
    }
}
