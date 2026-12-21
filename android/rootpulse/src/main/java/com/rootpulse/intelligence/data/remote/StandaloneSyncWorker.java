package com.rootpulse.intelligence.data.remote;

import android.content.Context;
import android.database.sqlite.SQLiteDatabase;

import androidx.annotation.NonNull;
import androidx.work.Worker;
import androidx.work.WorkerParameters;

import com.rootpulse.integration.GatewaySyncOutbox;
import com.rootpulse.integration.GatewaySyncRunner;
import com.rootpulse.integration.RootPulseGatewayClient;
import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;

/** Executes one authenticated, ordered sync batch off the Android main thread. */
public final class StandaloneSyncWorker extends Worker {
    public StandaloneSyncWorker(@NonNull Context context, @NonNull WorkerParameters parameters) {
        super(context, parameters);
    }

    @NonNull
    @Override
    public Result doWork() {
        PilotSessionStore.Session session;
        try {
            session = new PilotSessionStore(getApplicationContext()).load();
        } catch (java.io.IOException unavailable) {
            return Result.failure();
        }
        if (session == null || !session.isValidAt(System.currentTimeMillis() + 15_000L)) {
            return Result.failure();
        }

        FarmDatabaseHelper helper = new FarmDatabaseHelper(getApplicationContext());
        try {
            SQLiteDatabase database = helper.getWritableDatabase();
            RootPulseGatewayClient client = new RootPulseGatewayClient(
                    session.getBaseUrl(), session::getAccessToken);
            GatewaySyncRunner.SyncResult result = GatewaySyncRunner.runOnce(
                    database, session.getSubject(),
                    new StandaloneSyncEventHandler(database, client, session.getSubject()),
                    System.currentTimeMillis(), 100);

            if (result.authenticationRequired) {
                new PilotSessionStore(getApplicationContext()).clear();
                return Result.failure();
            }
            if (result.retryScheduled > 0) return Result.retry();
            if (result.deadLettered > 0) return Result.failure();

            // A periodic run will pick up delayed or larger pending queues.
            int pending = GatewaySyncOutbox.countByStatus(
                    database, session.getSubject(), GatewaySyncOutbox.PENDING);
            return pending > 0 && result.claimed >= 100 ? Result.retry() : Result.success();
        } catch (RuntimeException failure) {
            return Result.retry();
        } finally {
            helper.close();
        }
    }
}
