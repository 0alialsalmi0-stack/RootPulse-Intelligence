
package com.rootpulse.intelligence.science;

/**
 * FAO-56 Penman-Monteith reference evapotranspiration engine.
 *
 * Units:
 * Temperature: degrees Celsius
 * Relative humidity: percent
 * Wind speed at 2 m: m/s
 * Solar radiation: MJ/m2/day
 * Elevation: meters
 * Latitude: decimal degrees
 * Output ET0: mm/day
 *
 * Humidity pathways:
 * 1. RHmax and RHmin: preferred when available.
 * 2. RHmean: supported fallback method.
 */
public final class Fao56PenmanMonteith {

    private static final double SOLAR_CONSTANT = 0.0820;
    private static final double STEFAN_BOLTZMANN = 4.903e-9;
    private static final double ALBEDO = 0.23;

    private Fao56PenmanMonteith() {
    }

    public static final class Input {

        public final int dayOfYear;
        public final double latitudeDegrees;
        public final double elevationMeters;
        public final double minimumTemperatureC;
        public final double maximumTemperatureC;

        public final double relativeHumidityMeanPercent;
        public final Double relativeHumidityMaximumPercent;
        public final Double relativeHumidityMinimumPercent;

        public final double windSpeedAt2m;
        public final double solarRadiation;

        /**
         * Backward-compatible constructor using mean RH.
         */
        public Input(
                int dayOfYear,
                double latitudeDegrees,
                double elevationMeters,
                double minimumTemperatureC,
                double maximumTemperatureC,
                double relativeHumidityMeanPercent,
                double windSpeedAt2m,
                double solarRadiation
        ) {
            this(
                    dayOfYear,
                    latitudeDegrees,
                    elevationMeters,
                    minimumTemperatureC,
                    maximumTemperatureC,
                    relativeHumidityMeanPercent,
                    null,
                    null,
                    windSpeedAt2m,
                    solarRadiation
            );
        }

        /**
         * Preferred constructor using maximum and minimum RH.
         */
        public Input(
                int dayOfYear,
                double latitudeDegrees,
                double elevationMeters,
                double minimumTemperatureC,
                double maximumTemperatureC,
                double relativeHumidityMaximumPercent,
                double relativeHumidityMinimumPercent,
                double windSpeedAt2m,
                double solarRadiation
        ) {
            this(
                    dayOfYear,
                    latitudeDegrees,
                    elevationMeters,
                    minimumTemperatureC,
                    maximumTemperatureC,
                    Double.NaN,
                    relativeHumidityMaximumPercent,
                    relativeHumidityMinimumPercent,
                    windSpeedAt2m,
                    solarRadiation
            );
        }

        private Input(
                int dayOfYear,
                double latitudeDegrees,
                double elevationMeters,
                double minimumTemperatureC,
                double maximumTemperatureC,
                double relativeHumidityMeanPercent,
                Double relativeHumidityMaximumPercent,
                Double relativeHumidityMinimumPercent,
                double windSpeedAt2m,
                double solarRadiation
        ) {
            this.dayOfYear = dayOfYear;
            this.latitudeDegrees = latitudeDegrees;
            this.elevationMeters = elevationMeters;
            this.minimumTemperatureC = minimumTemperatureC;
            this.maximumTemperatureC = maximumTemperatureC;
            this.relativeHumidityMeanPercent =
                    relativeHumidityMeanPercent;
            this.relativeHumidityMaximumPercent =
                    relativeHumidityMaximumPercent;
            this.relativeHumidityMinimumPercent =
                    relativeHumidityMinimumPercent;
            this.windSpeedAt2m = windSpeedAt2m;
            this.solarRadiation = solarRadiation;
        }
    }

    public static final class Result {

        public final double et0MmPerDay;
        public final double netRadiation;
        public final double extraterrestrialRadiation;
        public final double saturationVaporPressure;
        public final double actualVaporPressure;
        public final double vaporPressureDeficit;

        private Result(
                double et0MmPerDay,
                double netRadiation,
                double extraterrestrialRadiation,
                double saturationVaporPressure,
                double actualVaporPressure,
                double vaporPressureDeficit
        ) {
            this.et0MmPerDay = et0MmPerDay;
            this.netRadiation = netRadiation;
            this.extraterrestrialRadiation =
                    extraterrestrialRadiation;
            this.saturationVaporPressure =
                    saturationVaporPressure;
            this.actualVaporPressure = actualVaporPressure;
            this.vaporPressureDeficit = vaporPressureDeficit;
        }
    }

    public static Result calculate(Input input) {

        validate(input);

        double tMin = input.minimumTemperatureC;
        double tMax = input.maximumTemperatureC;
        double tMean = (tMin + tMax) / 2.0;

        double u2 = input.windSpeedAt2m;
        double rs = input.solarRadiation;
        double elevation = input.elevationMeters;

        double esMin = saturationVaporPressure(tMin);
        double esMax = saturationVaporPressure(tMax);
        double es = (esMin + esMax) / 2.0;

        /*
         * FAO-56:
         * Prefer RHmax/RHmin when available.
         * Otherwise use the documented RHmean approximation.
         */
        double ea;

        if (input.relativeHumidityMaximumPercent != null) {
            double rhMax =
                    input.relativeHumidityMaximumPercent / 100.0;
            double rhMin =
                    input.relativeHumidityMinimumPercent / 100.0;

            ea = (
                    esMin * rhMax
                    + esMax * rhMin
            ) / 2.0;

        } else {
            double rh =
                    input.relativeHumidityMeanPercent / 100.0;
            ea = rh * es;
        }

        if (!finite(ea) || ea < 0.0 || ea > es + 1.0e-9) {
            throw new IllegalArgumentException(
                    "Calculated actual vapor pressure is invalid."
            );
        }

        double vpd = es - ea;

        // Atmospheric pressure (kPa).
        double pressure = 101.3 * Math.pow(
                (293.0 - 0.0065 * elevation) / 293.0,
                5.26
        );

        // Psychrometric constant (kPa / degree C).
        double gamma = 0.000665 * pressure;

        // Slope of saturation vapor pressure curve.
        double delta = 4098.0
                * saturationVaporPressure(tMean)
                / Math.pow(tMean + 237.3, 2.0);

        // Extraterrestrial radiation.
        double latitude = Math.toRadians(
                input.latitudeDegrees
        );

        double inverseDistance = 1.0
                + 0.033 * Math.cos(
                2.0 * Math.PI * input.dayOfYear / 365.0
        );

        double solarDeclination = 0.409 * Math.sin(
                2.0 * Math.PI * input.dayOfYear / 365.0 - 1.39
        );

        double sunsetAngle = Math.acos(clamp(
                -Math.tan(latitude) * Math.tan(solarDeclination),
                -1.0,
                1.0
        ));

        double ra = (24.0 * 60.0 / Math.PI)
                * SOLAR_CONSTANT
                * inverseDistance
                * (
                    sunsetAngle
                    * Math.sin(latitude)
                    * Math.sin(solarDeclination)
                    +
                    Math.cos(latitude)
                    * Math.cos(solarDeclination)
                    * Math.sin(sunsetAngle)
                );

        ra = Math.max(0.0, ra);

        // Clear-sky solar radiation.
        double rso = (0.75 + 2.0e-5 * elevation) * ra;

        if (!finite(rso) || rso <= 0.0) {
            throw new IllegalArgumentException(
                    "Unable to calculate clear-sky radiation."
            );
        }

        // Net shortwave radiation.
        double rns = (1.0 - ALBEDO) * rs;

        // Cloudiness correction factor.
        double radiationRatio = clamp(
                rs / rso,
                0.0,
                1.0
        );

        double cloudinessFactor = clamp(
                1.35 * radiationRatio - 0.35,
                0.05,
                1.0
        );

        // Convert temperatures to Kelvin.
        double tMaxK = tMax + 273.16;
        double tMinK = tMin + 273.16;

        // Net longwave radiation.
        double vaporFactor = Math.max(
                0.0,
                0.34 - 0.14 * Math.sqrt(ea)
        );

        double rnl = STEFAN_BOLTZMANN
                * (
                    Math.pow(tMaxK, 4.0)
                    + Math.pow(tMinK, 4.0)
                ) / 2.0
                * vaporFactor
                * cloudinessFactor;

        double rn = rns - rnl;

        // FAO-56 daily Penman-Monteith equation.
        double aerodynamicTerm =
                gamma
                * (900.0 / (tMean + 273.0))
                * u2
                * vpd;

        double radiationTerm =
                0.408 * delta * rn;

        double denominator =
                delta + gamma * (1.0 + 0.34 * u2);

        if (!finite(denominator) || denominator <= 0.0) {
            throw new IllegalArgumentException(
                    "Invalid Penman-Monteith denominator."
            );
        }

        double et0 = (
                radiationTerm + aerodynamicTerm
        ) / denominator;

        if (!finite(et0)) {
            throw new IllegalArgumentException(
                    "Penman-Monteith result is not finite."
            );
        }

        // Reference evapotranspiration cannot be negative.
        et0 = Math.max(0.0, et0);

        return new Result(
                et0,
                rn,
                ra,
                es,
                ea,
                vpd
        );
    }

    private static double saturationVaporPressure(
            double temperatureC
    ) {
        return 0.6108 * Math.exp(
                (17.27 * temperatureC)
                / (temperatureC + 237.3)
        );
    }

    private static double clamp(
            double value,
            double minimum,
            double maximum
    ) {
        return Math.max(minimum, Math.min(maximum, value));
    }

    private static void validate(Input input) {

        if (input == null) {
            throw new IllegalArgumentException(
                    "Weather input is required."
            );
        }

        if (input.dayOfYear < 1 || input.dayOfYear > 366) {
            throw new IllegalArgumentException(
                    "Day of year must be between 1 and 366."
            );
        }

        if (!finite(input.latitudeDegrees)
                || input.latitudeDegrees < -90.0
                || input.latitudeDegrees > 90.0) {
            throw new IllegalArgumentException(
                    "Invalid latitude."
            );
        }

        if (!finite(input.elevationMeters)
                || input.elevationMeters < -500.0
                || input.elevationMeters > 9000.0) {
            throw new IllegalArgumentException(
                    "Invalid elevation."
            );
        }

        if (!finite(input.minimumTemperatureC)
                || !finite(input.maximumTemperatureC)
                || input.minimumTemperatureC < -80.0
                || input.maximumTemperatureC > 60.0
                || input.maximumTemperatureC
                < input.minimumTemperatureC) {
            throw new IllegalArgumentException(
                    "Invalid minimum or maximum temperature."
            );
        }

        boolean hasMaximumHumidity =
                input.relativeHumidityMaximumPercent != null;

        boolean hasMinimumHumidity =
                input.relativeHumidityMinimumPercent != null;

        if (hasMaximumHumidity != hasMinimumHumidity) {
            throw new IllegalArgumentException(
                    "Both maximum and minimum humidity are required."
            );
        }

        if (hasMaximumHumidity) {

            double rhMax =
                    input.relativeHumidityMaximumPercent;
            double rhMin =
                    input.relativeHumidityMinimumPercent;

            if (!finite(rhMax)
                    || !finite(rhMin)
                    || rhMin < 0.0
                    || rhMax > 100.0
                    || rhMax < rhMin) {
                throw new IllegalArgumentException(
                        "Invalid maximum or minimum relative humidity."
                );
            }

        } else if (!finite(input.relativeHumidityMeanPercent)
                || input.relativeHumidityMeanPercent < 0.0
                || input.relativeHumidityMeanPercent > 100.0) {

            throw new IllegalArgumentException(
                    "Mean relative humidity must be between 0 and 100."
            );
        }

        if (!finite(input.windSpeedAt2m)
                || input.windSpeedAt2m < 0.0
                || input.windSpeedAt2m > 75.0) {
            throw new IllegalArgumentException(
                    "Invalid wind speed at 2 meters."
            );
        }

        if (!finite(input.solarRadiation)
                || input.solarRadiation < 0.0
                || input.solarRadiation > 50.0) {
            throw new IllegalArgumentException(
                    "Invalid solar radiation."
            );
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
