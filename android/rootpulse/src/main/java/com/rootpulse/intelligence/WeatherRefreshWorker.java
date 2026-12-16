package com.rootpulse.intelligence;

import android.content.Context;

import androidx.annotation.NonNull;
import androidx.work.Worker;
import androidx.work.WorkerParameters;

import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.remote.FarmWeatherSnapshotFetcher;
import com.rootpulse.intelligence.models.FarmProfile;

/**
 * Periodically refreshes forecast evidence for farms with saved coordinates.
 * This worker stores weather estimates only; it does not issue irrigation advice.
 */
public final class WeatherRefreshWorker extends Worker {
    public WeatherRefreshWorker(
            @NonNull Context context,
            @NonNull WorkerParameters parameters
    ) {
        super(context, parameters);
    }

    @NonNull
    @Override
    public Result doWork() {
        if (!com.rootpulse.intelligence.data.remote.OpenMeteoForecastClient
                .isDirectAccessEnabled()) {
            return Result.success();
        }

        FarmRepository repository = null;
        int eligibleFarms = 0;
        int successfulFarms = 0;
        try {
            repository = new FarmRepository(getApplicationContext());
            for (FarmProfile farm : repository.getAll()) {
                if (farm.getLatitude() == null || farm.getLongitude() == null) {
                    continue;
                }
                eligibleFarms++;
                try {
                    FarmWeatherSnapshotFetcher.fetchAndStore(
                            getApplicationContext(), farm, System.currentTimeMillis());
                    successfulFarms++;
                } catch (java.io.IOException | IllegalArgumentException exception) {
                    // Preserve the last known snapshot; retry the work if every
                    // eligible farm failed, without deleting previously valid data.
                }
            }
        } catch (RuntimeException exception) {
            return Result.retry();
        } finally {
            if (repository != null) {
                repository.close();
            }
        }

        if (eligibleFarms > 0 && successfulFarms == 0) {
            return Result.retry();
        }
        return Result.success();
    }
}
