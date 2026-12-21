package com.rootpulse.intelligence.data.remote;

import android.content.Context;

import androidx.work.Constraints;
import androidx.work.ExistingPeriodicWorkPolicy;
import androidx.work.ExistingWorkPolicy;
import androidx.work.NetworkType;
import androidx.work.OneTimeWorkRequest;
import androidx.work.PeriodicWorkRequest;
import androidx.work.WorkManager;

import java.util.concurrent.TimeUnit;

/** Network-constrained scheduling for the independent RootPulse farmer sync. */
public final class StandaloneSyncScheduler {
    private static final String PERIODIC_NAME = "rootpulse-standalone-sync-periodic";
    private static final String IMMEDIATE_NAME = "rootpulse-standalone-sync-immediate";

    private StandaloneSyncScheduler() { }

    public static void ensurePeriodic(Context context) {
        if (context == null) throw new IllegalArgumentException("Context is required.");
        PeriodicWorkRequest request = new PeriodicWorkRequest.Builder(
                StandaloneSyncWorker.class, 15, TimeUnit.MINUTES)
                .setConstraints(networkConstraints())
                .build();
        WorkManager.getInstance(context.getApplicationContext())
                .enqueueUniquePeriodicWork(PERIODIC_NAME,
                        ExistingPeriodicWorkPolicy.KEEP, request);
    }

    public static void syncNow(Context context) {
        if (context == null) throw new IllegalArgumentException("Context is required.");
        OneTimeWorkRequest request = new OneTimeWorkRequest.Builder(
                StandaloneSyncWorker.class)
                .setConstraints(networkConstraints())
                .setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL,
                        30, TimeUnit.SECONDS)
                .build();
        WorkManager.getInstance(context.getApplicationContext())
                .enqueueUniqueWork(IMMEDIATE_NAME, ExistingWorkPolicy.KEEP, request);
    }

    private static Constraints networkConstraints() {
        return new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();
    }
}
