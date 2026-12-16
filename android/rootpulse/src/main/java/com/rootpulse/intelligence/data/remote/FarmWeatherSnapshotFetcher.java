package com.rootpulse.intelligence.data.remote;

import android.content.Context;

import com.rootpulse.intelligence.data.local.FarmWeatherSnapshotStore;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.science.OpenMeteoEt0Adapter;

import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Locale;
import java.util.TimeZone;

/** Fetches and validates one daily forecast record for a farm. */
public final class FarmWeatherSnapshotFetcher {
    private FarmWeatherSnapshotFetcher() {
    }

    public static FarmWeatherSnapshotStore.Snapshot fetch(
            FarmProfile farm,
            long nowMillis
    ) throws java.io.IOException {
        if (farm == null || farm.getLatitude() == null || farm.getLongitude() == null) {
            throw new IllegalArgumentException("Farm coordinates are required for weather retrieval.");
        }
        OpenMeteoForecastClient.ForecastResponse response =
                new OpenMeteoForecastClient().fetchForecast(
                        farm.getLatitude(), farm.getLongitude());

        long validationNowMillis = Math.max(
                nowMillis, Math.max(response.getRetrievedAtMillis(), System.currentTimeMillis()));
        TimeZone timezone = TimeZone.getTimeZone(response.getTimezone());
        Calendar calendar = Calendar.getInstance(timezone);
        calendar.setTimeInMillis(validationNowMillis);
        SimpleDateFormat dateFormat = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        dateFormat.setTimeZone(timezone);
        String targetDate = dateFormat.format(calendar.getTime());

        OpenMeteoEt0Adapter.DailyWeatherEvidence evidence =
                OpenMeteoEt0Adapter.select(response, targetDate, validationNowMillis);

        OpenMeteoForecastClient.DailyForecast selected = null;
        for (OpenMeteoForecastClient.DailyForecast daily : response.getDailyForecasts()) {
            if (targetDate.equals(daily.getDate())) {
                selected = daily;
                break;
            }
        }
        if (selected == null) {
            throw new java.io.IOException("No daily weather record is available for the farm's local date.");
        }

        return new FarmWeatherSnapshotStore.Snapshot(
                farm.getFarmId(),
                response.getRequestedLatitude(),
                response.getRequestedLongitude(),
                targetDate,
                response.getTimezone(),
                evidence.getRetrievedAtMillis(),
                evidence.getEt0MmPerDay(),
                evidence.getRawPrecipitationMm(),
                selected.getTemperatureMinC(),
                selected.getTemperatureMaxC(),
                "OPEN_METEO_FORECAST"
        );
    }

    public static FarmWeatherSnapshotStore.Snapshot fetchAndStore(
            Context context,
            FarmProfile farm,
            long nowMillis
    ) throws java.io.IOException {
        FarmWeatherSnapshotStore.Snapshot snapshot = fetch(farm, nowMillis);
        FarmWeatherSnapshotStore.save(context, farm.getFarmId(), snapshot);
        return snapshot;
    }
}
