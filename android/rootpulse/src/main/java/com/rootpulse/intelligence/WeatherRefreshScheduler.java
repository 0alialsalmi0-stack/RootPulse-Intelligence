package com.rootpulse.intelligence;

import android.content.Context;

import androidx.work.BackoffPolicy;
import androidx.work.Constraints;
import androidx.work.ExistingPeriodicWorkPolicy;
import androidx.work.NetworkType;
import androidx.work.PeriodicWorkRequest;
import androidx.work.WorkManager;

import java.util.concurrent.TimeUnit;

/** Owns the unique six-hour connected-network weather refresh schedule. */
public final class WeatherRefreshScheduler {
    public static final long INTERVAL_HOURS = 6L;
    private static final String UNIQUE_WORK_NAME = "rootpulse_farm_weather_refresh_v1";

    private WeatherRefreshScheduler() {
    }

    public static void ensureScheduled(Context context) {
        if (context == null) {
            throw new IllegalArgumentException("Context is required.");
        }
        Constraints constraints = new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();
        PeriodicWorkRequest request =
                new PeriodicWorkRequest.Builder(
                        WeatherRefreshWorker.class, INTERVAL_HOURS, TimeUnit.HOURS)
                        .setConstraints(constraints)
                        .setBackoffCriteria(
                                BackoffPolicy.EXPONENTIAL, 30L, TimeUnit.MINUTES)
                        .build();
        WorkManager.getInstance(context.getApplicationContext())
                .enqueueUniquePeriodicWork(
                        UNIQUE_WORK_NAME,
                        ExistingPeriodicWorkPolicy.KEEP,
                        request
                );
    }
}
