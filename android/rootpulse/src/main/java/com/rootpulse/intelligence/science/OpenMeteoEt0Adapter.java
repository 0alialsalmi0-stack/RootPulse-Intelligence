package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.remote.OpenMeteoForecastClient;
import com.rootpulse.intelligence.models.DataProvenance;

import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;

/**
 * Validates and exposes a single Open-Meteo daily ET0 forecast record.
 *
 * The provider ET0 is an estimated forecast value, not a field measurement
 * and not a locally calibrated observation. Its provenance deliberately
 * remains ESTIMATED so RecommendationQuality can prevent it from being
 * treated as verified evidence for an operational irrigation instruction.
 *
 * Raw precipitation is exposed separately and MUST NOT be passed as
 * effective rainfall without a documented effective-rainfall method.
 */
public final class OpenMeteoEt0Adapter {

    public static final long MAX_RETRIEVAL_AGE_MILLIS =
            24L * 60L * 60L * 1000L;

    private OpenMeteoEt0Adapter() {
    }

    public static final class DailyWeatherEvidence {
        private final String date;
        private final double et0MmPerDay;
        private final Double rawPrecipitationMm;
        private final long retrievedAtMillis;
        private final DataProvenance et0Provenance;
        private final DataProvenance precipitationProvenance;

        private DailyWeatherEvidence(
                String date,
                double et0MmPerDay,
                Double rawPrecipitationMm,
                long retrievedAtMillis,
                DataProvenance et0Provenance,
                DataProvenance precipitationProvenance
        ) {
            this.date = date;
            this.et0MmPerDay = et0MmPerDay;
            this.rawPrecipitationMm = rawPrecipitationMm;
            this.retrievedAtMillis = retrievedAtMillis;
            this.et0Provenance = et0Provenance;
            this.precipitationProvenance = precipitationProvenance;
        }

        public String getDate() {
            return date;
        }

        public double getEt0MmPerDay() {
            return et0MmPerDay;
        }

        public Double getRawPrecipitationMm() {
            return rawPrecipitationMm;
        }

        public long getRetrievedAtMillis() {
            return retrievedAtMillis;
        }

        public DataProvenance getEt0Provenance() {
            return et0Provenance;
        }

        public DataProvenance getPrecipitationProvenance() {
            return precipitationProvenance;
        }
    }

    /**
     * Selects one forecast date and enforces retrieval freshness.
     *
     * @param response parsed Open-Meteo response
     * @param targetDate exact daily date in yyyy-MM-dd
     * @param nowMillis caller-supplied clock for deterministic testing
     */
    public static DailyWeatherEvidence select(
            OpenMeteoForecastClient.ForecastResponse response,
            String targetDate,
            long nowMillis
    ) {
        if (response == null) {
            throw new IllegalArgumentException(
                    "Open-Meteo forecast response is required."
            );
        }

        validateDate(targetDate);

        long retrievedAt = response.getRetrievedAtMillis();
        if (retrievedAt <= 0L
                || nowMillis < retrievedAt
                || nowMillis - retrievedAt > MAX_RETRIEVAL_AGE_MILLIS) {
            throw new IllegalArgumentException(
                    "Open-Meteo forecast is stale or has an invalid retrieval time."
            );
        }

        Map<String, String> units = response.getUnits();
        if (units == null || !"mm".equals(units.get(
                "et0_fao_evapotranspiration"))) {
            throw new IllegalArgumentException(
                    "Open-Meteo ET0 unit must be mm per day."
            );
        }
        if (!"mm".equals(units.get("precipitation_sum"))) {
            throw new IllegalArgumentException(
                    "Open-Meteo precipitation unit must be mm."
            );
        }

        OpenMeteoForecastClient.DailyForecast selected = null;
        for (OpenMeteoForecastClient.DailyForecast record
                : response.getDailyForecasts()) {
            if (targetDate.equals(record.getDate())) {
                if (selected != null) {
                    throw new IllegalArgumentException(
                            "Forecast contains duplicate records for " + targetDate
                    );
                }
                selected = record;
            }
        }

        if (selected == null || selected.getEt0Mm() == null) {
            throw new IllegalArgumentException(
                    "A valid ET0 value is unavailable for " + targetDate
            );
        }

        double et0 = selected.getEt0Mm();
        if (!finite(et0) || et0 < 0.0 || et0 > 25.0) {
            throw new IllegalArgumentException(
                    "Open-Meteo ET0 is outside the supported daily range."
            );
        }

        Double precipitation = selected.getPrecipitationMm();
        if (precipitation != null
                && (!finite(precipitation) || precipitation < 0.0)) {
            throw new IllegalArgumentException(
                    "Open-Meteo precipitation is invalid."
            );
        }

        DataProvenance et0Provenance = new DataProvenance(
                "ET0",
                DataProvenance.SourceType.OPEN_WEATHER_DATA,
                DataProvenance.QualityStatus.ESTIMATED,
                response.getSourceName(),
                response.getSourceUrl(),
                targetDate,
                null,
                "daily",
                "provider-generated forecast ET0",
                "mm/day",
                "Forecast estimate; not a field measurement or locally calibrated value."
        );

        DataProvenance precipitationProvenance = new DataProvenance(
                "WEATHER.RAW_PRECIPITATION",
                DataProvenance.SourceType.OPEN_WEATHER_DATA,
                precipitation == null
                        ? DataProvenance.QualityStatus.MISSING
                        : DataProvenance.QualityStatus.ESTIMATED,
                precipitation == null ? "" : response.getSourceName(),
                precipitation == null ? "" : response.getSourceUrl(),
                precipitation == null ? "" : targetDate,
                null,
                "daily",
                "provider-generated forecast precipitation",
                "mm",
                "Raw precipitation only; not effective rainfall."
        );

        return new DailyWeatherEvidence(
                targetDate,
                et0,
                precipitation,
                retrievedAt,
                et0Provenance,
                precipitationProvenance
        );
    }

    private static void validateDate(String value) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException("Forecast date is required.");
        }

        SimpleDateFormat format =
                new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        format.setLenient(false);
        format.setTimeZone(TimeZone.getTimeZone("UTC"));
        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(value, position);

        if (parsed == null || position.getIndex() != value.length()) {
            throw new IllegalArgumentException(
                    "Forecast date must use yyyy-MM-dd."
            );
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value) && !Double.isInfinite(value);
    }
}
