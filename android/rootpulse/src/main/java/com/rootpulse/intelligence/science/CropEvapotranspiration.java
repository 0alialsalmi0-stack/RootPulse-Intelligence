
package com.rootpulse.intelligence.science;

/**
 * FAO-56 crop evapotranspiration calculator.
 *
 * ETc = Kc * ET0
 *
 * Kc is interpolated across four crop growth stages:
 * Initial, Development, Mid-season, Late-season.
 */
public final class CropEvapotranspiration {

    private CropEvapotranspiration() {
    }

    public static final class CropCurve {

        public final double kcInitial;
        public final double kcMid;
        public final double kcEnd;

        public final int initialDays;
        public final int developmentDays;
        public final int midSeasonDays;
        public final int lateSeasonDays;

        public CropCurve(
                double kcInitial,
                double kcMid,
                double kcEnd,
                int initialDays,
                int developmentDays,
                int midSeasonDays,
                int lateSeasonDays
        ) {
            this.kcInitial = kcInitial;
            this.kcMid = kcMid;
            this.kcEnd = kcEnd;
            this.initialDays = initialDays;
            this.developmentDays = developmentDays;
            this.midSeasonDays = midSeasonDays;
            this.lateSeasonDays = lateSeasonDays;

            validateCurve(this);
        }

        public int getTotalSeasonDays() {
            return initialDays
                    + developmentDays
                    + midSeasonDays
                    + lateSeasonDays;
        }
    }

    public static final class Result {

        public final double kc;
        public final double et0MmPerDay;
        public final double etcMmPerDay;
        public final int dayAfterPlanting;

        private Result(
                double kc,
                double et0MmPerDay,
                double etcMmPerDay,
                int dayAfterPlanting
        ) {
            this.kc = kc;
            this.et0MmPerDay = et0MmPerDay;
            this.etcMmPerDay = etcMmPerDay;
            this.dayAfterPlanting = dayAfterPlanting;
        }
    }

    /**
     * Calculates daily crop evapotranspiration.
     *
     * dayAfterPlanting starts at 1.
     */
    public static Result calculate(
            double et0MmPerDay,
            CropCurve curve,
            int dayAfterPlanting
    ) {
        if (!finite(et0MmPerDay) || et0MmPerDay < 0.0) {
            throw new IllegalArgumentException(
                    "ET0 must be a valid non-negative value."
            );
        }

        if (curve == null) {
            throw new IllegalArgumentException(
                    "Crop coefficient curve is required."
            );
        }

        if (dayAfterPlanting < 1
                || dayAfterPlanting > curve.getTotalSeasonDays()) {
            throw new IllegalArgumentException(
                    "Day is outside the defined crop season."
            );
        }

        double kc = calculateKc(curve, dayAfterPlanting);
        double etc = et0MmPerDay * kc;

        return new Result(
                kc,
                et0MmPerDay,
                etc,
                dayAfterPlanting
        );
    }

    /**
     * Returns Kc for the specified crop age.
     */
    public static double calculateKc(
            CropCurve curve,
            int dayAfterPlanting
    ) {
        if (curve == null) {
            throw new IllegalArgumentException(
                    "Crop curve is required."
            );
        }

        if (dayAfterPlanting < 1
                || dayAfterPlanting > curve.getTotalSeasonDays()) {
            throw new IllegalArgumentException(
                    "Day is outside the crop season."
            );
        }

        int day = dayAfterPlanting;

        // Initial stage: constant Kc.
        if (day <= curve.initialDays) {
            return curve.kcInitial;
        }

        day -= curve.initialDays;

        // Development stage: linear increase.
        if (day <= curve.developmentDays) {
            double progress =
                    (double) day / curve.developmentDays;

            return interpolate(
                    curve.kcInitial,
                    curve.kcMid,
                    progress
            );
        }

        day -= curve.developmentDays;

        // Mid-season stage: constant Kc.
        if (day <= curve.midSeasonDays) {
            return curve.kcMid;
        }

        day -= curve.midSeasonDays;

        // Late-season stage: linear decrease or increase.
        double progress =
                (double) day / curve.lateSeasonDays;

        return interpolate(
                curve.kcMid,
                curve.kcEnd,
                progress
        );
    }

    private static double interpolate(
            double start,
            double end,
            double progress
    ) {
        return start + (end - start) * progress;
    }

    private static void validateCurve(CropCurve curve) {

        if (!validKc(curve.kcInitial)
                || !validKc(curve.kcMid)
                || !validKc(curve.kcEnd)) {
            throw new IllegalArgumentException(
                    "Kc values must be finite and between 0 and 2.5."
            );
        }

        if (curve.initialDays <= 0
                || curve.developmentDays <= 0
                || curve.midSeasonDays <= 0
                || curve.lateSeasonDays <= 0) {
            throw new IllegalArgumentException(
                    "All growth stage durations must be positive."
            );
        }

        if (curve.getTotalSeasonDays() > 2000) {
            throw new IllegalArgumentException(
                    "Crop season duration is outside supported limits."
            );
        }
    }

    private static boolean validKc(double value) {
        return finite(value) && value >= 0.0 && value <= 2.5;
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
