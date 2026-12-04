
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.remote.NasaPowerAgrometeorologicalClient;

import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;

/**
 * Converts NASA POWER daily weather records into FAO-56 ET0.
 *
 * RH2M is treated as mean relative humidity.
 * WS2M is wind speed at 2 meters.
 * Solar radiation is MJ/m2/day.
 *
 * Missing critical weather values or elevation prevent ET0 calculation.
 * Missing rainfall remains null and is never replaced with zero.
 */
public final class NasaPowerEt0Adapter {

    private NasaPowerEt0Adapter() {
    }

    public static Assessment calculate(
            NasaPowerAgrometeorologicalClient.DailyResponse response
    ) {
        if (response == null) {
            throw new IllegalArgumentException(
                    "NASA POWER response is required."
            );
        }

        Double elevation = response.getElevationMeters();

        if (elevation == null) {
            return missingElevationAssessment(
                    response.getRecords()
            );
        }

        return calculateRecords(
                response.getRecords(),
                response.getActualLatitude(),
                elevation
        );
    }

    private static Assessment missingElevationAssessment(
            List<NasaPowerAgrometeorologicalClient.DailyRecord> records
    ) {
        List<DailyEt0> results = new ArrayList<>();

        for (NasaPowerAgrometeorologicalClient.DailyRecord record
                : records) {
            results.add(
                    new DailyEt0(
                            record.getDate(),
                            null,
                            record.getValue("PRECTOT"),
                            false,
                            "MISSING_ELEVATION"
                    )
            );
        }

        return new Assessment(results, "MISSING_ELEVATION");
    }

    private static Assessment calculateRecords(
            List<NasaPowerAgrometeorologicalClient.DailyRecord> records,
            double latitude,
            double elevation
    ) {
        List<DailyEt0> results = new ArrayList<>();

        for (NasaPowerAgrometeorologicalClient.DailyRecord record
                : records) {

            Double tMin = record.getValue("T2M_MIN");
            Double tMax = record.getValue("T2M_MAX");
            Double rh = record.getValue("RH2M");
            Double wind = record.getValue("WS2M");
            Double radiation =
                    record.getValue("ALLSKY_SFC_SW_DWN");
            Double rainfall = record.getValue("PRECTOT");

            if (tMin == null
                    || tMax == null
                    || rh == null
                    || wind == null
                    || radiation == null) {

                results.add(
                        new DailyEt0(
                                record.getDate(),
                                null,
                                rainfall,
                                false,
                                "MISSING_CRITICAL_WEATHER_DATA"
                        )
                );
                continue;
            }

            try {
                int dayOfYear = dayOfYear(record.getDate());

                Fao56PenmanMonteith.Input input =
                        new Fao56PenmanMonteith.Input(
                                dayOfYear,
                                latitude,
                                elevation,
                                tMin,
                                tMax,
                                rh,
                                wind,
                                radiation
                        );

                Fao56PenmanMonteith.Result result =
                        Fao56PenmanMonteith.calculate(input);

                results.add(
                        new DailyEt0(
                                record.getDate(),
                                result.et0MmPerDay,
                                rainfall,
                                true,
                                rainfall == null
                                        ? "ET0_CALCULATED_RAINFALL_MISSING"
                                        : "ET0_CALCULATED"
                        )
                );

            } catch (RuntimeException exception) {
                results.add(
                        new DailyEt0(
                                record.getDate(),
                                null,
                                rainfall,
                                false,
                                "ET0_CALCULATION_INVALID"
                        )
                );
            }
        }

        return new Assessment(results, "PROCESSED");
    }

    private static int dayOfYear(String isoDate) {
        SimpleDateFormat format =
                new SimpleDateFormat(
                        "yyyy-MM-dd",
                        Locale.US
                );

        format.setLenient(false);
        format.setTimeZone(TimeZone.getTimeZone("UTC"));

        ParsePosition position = new ParsePosition(0);
        Date date = format.parse(isoDate, position);

        if (date == null
                || position.getIndex() != isoDate.length()) {
            throw new IllegalArgumentException(
                    "Invalid ISO date: " + isoDate
            );
        }

        Calendar calendar = Calendar.getInstance(
                TimeZone.getTimeZone("UTC"),
                Locale.US
        );

        calendar.setTime(date);
        return calendar.get(Calendar.DAY_OF_YEAR);
    }

    public static final class DailyEt0 {

        private final String date;
        private final Double et0MmPerDay;
        private final Double rainfallMm;
        private final boolean calculated;
        private final String status;

        private DailyEt0(
                String date,
                Double et0MmPerDay,
                Double rainfallMm,
                boolean calculated,
                String status
        ) {
            this.date = date;
            this.et0MmPerDay = et0MmPerDay;
            this.rainfallMm = rainfallMm;
            this.calculated = calculated;
            this.status = status;
        }

        public String getDate() {
            return date;
        }

        public Double getEt0MmPerDay() {
            return et0MmPerDay;
        }

        public Double getRainfallMm() {
            return rainfallMm;
        }

        public boolean isCalculated() {
            return calculated;
        }

        public String getStatus() {
            return status;
        }
    }

    public static final class Assessment {

        private final List<DailyEt0> dailyResults;
        private final String status;

        private Assessment(
                List<DailyEt0> records,
                String status
        ) {
            this.dailyResults =
                    Collections.unmodifiableList(
                            new ArrayList<>(records)
                    );
            this.status = status;
        }

        public List<DailyEt0> getDailyResults() {
            return dailyResults;
        }

        public String getStatus() {
            return status;
        }

        public int getCalculatedDaysCount() {
            int count = 0;

            for (DailyEt0 item : dailyResults) {
                if (item.isCalculated()) {
                    count++;
                }
            }

            return count;
        }

        public int getMissingEt0DaysCount() {
            return dailyResults.size()
                    - getCalculatedDaysCount();
        }
    }
}
