
package com.rootpulse.intelligence.science;

/**
 * Daily root-zone soil water balance.
 *
 * Water depths: mm
 * Root depth: m
 * Soil water contents: m3/m3
 *
 * Assumptions:
 * - Effective rainfall and net irrigation enter the root zone.
 * - Crop ET is the daily water loss.
 * - Capillary rise and detailed drainage/runoff are not modeled.
 * - When irrigation is triggered, the default refill target is
 *   field capacity.
 */
public final class RootZoneWaterBalance {

    private RootZoneWaterBalance() {
    }

    public static final class Input {
        public final double fieldCapacity;
        public final double wiltingPoint;
        public final double rootDepthMeters;
        public final double depletionFraction;
        public final double previousDepletionMm;
        public final double cropEvapotranspirationMm;
        public final double effectiveRainfallMm;
        public final double netIrrigationMm;

        public Input(
                double fieldCapacity,
                double wiltingPoint,
                double rootDepthMeters,
                double depletionFraction,
                double previousDepletionMm,
                double cropEvapotranspirationMm,
                double effectiveRainfallMm,
                double netIrrigationMm
        ) {
            this.fieldCapacity = fieldCapacity;
            this.wiltingPoint = wiltingPoint;
            this.rootDepthMeters = rootDepthMeters;
            this.depletionFraction = depletionFraction;
            this.previousDepletionMm = previousDepletionMm;
            this.cropEvapotranspirationMm =
                    cropEvapotranspirationMm;
            this.effectiveRainfallMm = effectiveRainfallMm;
            this.netIrrigationMm = netIrrigationMm;
        }
    }

    public static final class Result {
        public final double totalAvailableWaterMm;
        public final double readilyAvailableWaterMm;
        public final double previousDepletionMm;
        /**
         * End-of-day depletion after effective rainfall and the actual net
         * irrigation supplied in Input.netIrrigationMm, but before any
         * recommended refill is assumed to have been applied. Persist this
         * value as the next day's starting depletion; never subtract the
         * recommendation unless a later operation log confirms it was applied.
         */
        public final double newDepletionMm;
        public final double remainingAvailableWaterMm;
        public final double irrigationTriggerDeficitMm;
        public final double netIrrigationToRefillMm;
        public final double excessWaterMm;
        public final boolean irrigationRequired;

        private Result(
                double totalAvailableWaterMm,
                double readilyAvailableWaterMm,
                double previousDepletionMm,
                double newDepletionMm,
                double remainingAvailableWaterMm,
                double irrigationTriggerDeficitMm,
                double netIrrigationToRefillMm,
                double excessWaterMm,
                boolean irrigationRequired
        ) {
            this.totalAvailableWaterMm = totalAvailableWaterMm;
            this.readilyAvailableWaterMm =
                    readilyAvailableWaterMm;
            this.previousDepletionMm = previousDepletionMm;
            this.newDepletionMm = newDepletionMm;
            this.remainingAvailableWaterMm =
                    remainingAvailableWaterMm;
            this.irrigationTriggerDeficitMm =
                    irrigationTriggerDeficitMm;
            this.netIrrigationToRefillMm =
                    netIrrigationToRefillMm;
            this.excessWaterMm = excessWaterMm;
            this.irrigationRequired = irrigationRequired;
        }
    }

    /**
     * Calculates the daily root-zone water balance.
     */
    public static Result calculate(Input input) {
        validate(input);

        double taw = 1000.0
                * (input.fieldCapacity - input.wiltingPoint)
                * input.rootDepthMeters;

        double raw = input.depletionFraction * taw;

        double unboundedDepletion =
                input.previousDepletionMm
                + input.cropEvapotranspirationMm
                - input.effectiveRainfallMm
                - input.netIrrigationMm;

        double excessWater = Math.max(
                0.0,
                -unboundedDepletion
        );

        double newDepletion = clamp(
                unboundedDepletion,
                0.0,
                taw
        );

        double remainingWater = taw - newDepletion;

        boolean irrigationRequired = newDepletion >= raw;

        /*
         * Irrigation trigger: depletion reaches RAW.
         * Refill target: field capacity.
         *
         * Therefore the net refill depth is the current
         * depletion, not only the amount exceeding RAW.
         */
        double refill = irrigationRequired
                ? newDepletion
                : 0.0;

        return new Result(
                taw,
                raw,
                input.previousDepletionMm,
                newDepletion,
                remainingWater,
                raw,
                refill,
                excessWater,
                irrigationRequired
        );
    }

    private static void validate(Input input) {
        if (input == null) {
            throw new IllegalArgumentException(
                    "Water balance input is required."
            );
        }

        if (!finite(input.fieldCapacity)
                || !finite(input.wiltingPoint)
                || input.fieldCapacity <= input.wiltingPoint
                || input.wiltingPoint < 0.0
                || input.fieldCapacity > 1.0) {
            throw new IllegalArgumentException(
                    "Invalid soil water capacity values."
            );
        }

        if (!finite(input.rootDepthMeters)
                || input.rootDepthMeters <= 0.0
                || input.rootDepthMeters > 10.0) {
            throw new IllegalArgumentException(
                    "Root depth must be greater than 0 and at most 10 meters."
            );
        }

        if (!finite(input.depletionFraction)
                || input.depletionFraction <= 0.0
                || input.depletionFraction > 1.0) {
            throw new IllegalArgumentException(
                    "Depletion fraction must be greater than 0 and at most 1."
            );
        }

        if (!finite(input.previousDepletionMm)
                || input.previousDepletionMm < 0.0) {
            throw new IllegalArgumentException(
                    "Previous depletion cannot be negative."
            );
        }

        if (!finite(input.cropEvapotranspirationMm)
                || input.cropEvapotranspirationMm < 0.0) {
            throw new IllegalArgumentException(
                    "Crop evapotranspiration cannot be negative."
            );
        }

        if (!finite(input.effectiveRainfallMm)
                || input.effectiveRainfallMm < 0.0) {
            throw new IllegalArgumentException(
                    "Effective rainfall cannot be negative."
            );
        }

        if (!finite(input.netIrrigationMm)
                || input.netIrrigationMm < 0.0) {
            throw new IllegalArgumentException(
                    "Net irrigation cannot be negative."
            );
        }

        double taw = 1000.0
                * (input.fieldCapacity - input.wiltingPoint)
                * input.rootDepthMeters;

        if (input.previousDepletionMm > taw) {
            throw new IllegalArgumentException(
                    "Previous depletion exceeds total available water."
            );
        }
    }

    private static double clamp(
            double value,
            double minimum,
            double maximum
    ) {
        return Math.max(minimum, Math.min(maximum, value));
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
