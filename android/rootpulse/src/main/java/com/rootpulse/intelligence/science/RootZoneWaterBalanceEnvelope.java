package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.PlotWaterBalanceState;

/**
 * Conservative interval arithmetic for one daily root-zone water-balance step.
 *
 * This is a bounded evidence envelope, not a probabilistic simulation and not
 * an irrigation recommendation. Rainfall and net irrigation are supplied as
 * explicit ranges so gross precipitation or irrigation is never silently
 * treated as fully effective root-zone water.
 */
public final class RootZoneWaterBalanceEnvelope {
    public static final String MODEL_VERSION =
            "ROOTPULSE_INTERVAL_ROOT_ZONE_STATE_1.0";

    private RootZoneWaterBalanceEnvelope() {
    }

    public static final class Range {
        private final double minimum;
        private final double maximum;

        public Range(double minimum, double maximum, String name) {
            requireFinite(minimum, name + ".minimum");
            requireFinite(maximum, name + ".maximum");
            if (minimum > maximum) {
                throw new IllegalArgumentException(name + " range is reversed.");
            }
            this.minimum = minimum;
            this.maximum = maximum;
        }

        public double getMinimum() {
            return minimum;
        }

        public double getMaximum() {
            return maximum;
        }
    }

    public static final class Input {
        private final Range previousDepletionMm;
        private final Range tawMm;
        private final Range depletionFraction;
        private final Range cropEvapotranspirationMm;
        private final Range effectiveRainfallMm;
        private final Range netIrrigationMm;

        public Input(
                Range previousDepletionMm,
                Range tawMm,
                Range depletionFraction,
                Range cropEvapotranspirationMm,
                Range effectiveRainfallMm,
                Range netIrrigationMm
        ) {
            this.previousDepletionMm = requireRange(
                    previousDepletionMm, "previousDepletionMm"
            );
            this.tawMm = requireRange(tawMm, "tawMm");
            this.depletionFraction = requireRange(
                    depletionFraction, "depletionFraction"
            );
            this.cropEvapotranspirationMm = requireRange(
                    cropEvapotranspirationMm, "cropEvapotranspirationMm"
            );
            this.effectiveRainfallMm = requireRange(
                    effectiveRainfallMm, "effectiveRainfallMm"
            );
            this.netIrrigationMm = requireRange(
                    netIrrigationMm, "netIrrigationMm"
            );
            validate();
        }

        private void validate() {
            if (tawMm.minimum <= 0.0) {
                throw new IllegalArgumentException("TAW must be greater than zero.");
            }
            if (previousDepletionMm.minimum < 0.0
                    || previousDepletionMm.maximum > tawMm.maximum) {
                throw new IllegalArgumentException(
                        "Previous depletion must remain within the TAW envelope."
                );
            }
            if (depletionFraction.minimum <= 0.0
                    || depletionFraction.maximum > 1.0) {
                throw new IllegalArgumentException(
                        "Depletion fraction must be within (0, 1]."
                );
            }
            requireNonNegative(cropEvapotranspirationMm, "cropEvapotranspirationMm");
            requireNonNegative(effectiveRainfallMm, "effectiveRainfallMm");
            requireNonNegative(netIrrigationMm, "netIrrigationMm");
        }
    }

    public static final class Result {
        private final double depletionMinMm;
        private final double depletionMaxMm;
        private final double tawMinMm;
        private final double tawMaxMm;
        private final double rawMinMm;
        private final double rawMaxMm;
        private final PlotWaterBalanceState.Status status;

        private Result(
                double depletionMinMm,
                double depletionMaxMm,
                double tawMinMm,
                double tawMaxMm,
                double rawMinMm,
                double rawMaxMm,
                PlotWaterBalanceState.Status status
        ) {
            this.depletionMinMm = depletionMinMm;
            this.depletionMaxMm = depletionMaxMm;
            this.tawMinMm = tawMinMm;
            this.tawMaxMm = tawMaxMm;
            this.rawMinMm = rawMinMm;
            this.rawMaxMm = rawMaxMm;
            this.status = status;
        }

        public double getDepletionMinMm() {
            return depletionMinMm;
        }

        public double getDepletionMaxMm() {
            return depletionMaxMm;
        }

        public double getTawMinMm() {
            return tawMinMm;
        }

        public double getTawMaxMm() {
            return tawMaxMm;
        }

        public double getRawMinMm() {
            return rawMinMm;
        }

        public double getRawMaxMm() {
            return rawMaxMm;
        }

        public PlotWaterBalanceState.Status getStatus() {
            return status;
        }
    }

    public static Result calculate(Input input) {
        if (input == null) {
            throw new IllegalArgumentException("Water-balance input is required.");
        }

        double rawMin = input.depletionFraction.minimum * input.tawMm.minimum;
        double rawMax = input.depletionFraction.maximum * input.tawMm.maximum;

        double unconstrainedDepletionMin =
                input.previousDepletionMm.minimum
                        + input.cropEvapotranspirationMm.minimum
                        - input.effectiveRainfallMm.maximum
                        - input.netIrrigationMm.maximum;

        double unconstrainedDepletionMax =
                input.previousDepletionMm.maximum
                        + input.cropEvapotranspirationMm.maximum
                        - input.effectiveRainfallMm.minimum
                        - input.netIrrigationMm.minimum;

        // The lower bound uses the smallest physically possible TAW; the
        // upper bound uses the largest. This preserves a conservative envelope.
        double depletionMin = Math.min(
                Math.max(0.0, unconstrainedDepletionMin),
                input.tawMm.minimum
        );
        double depletionMax = Math.min(
                Math.max(0.0, unconstrainedDepletionMax),
                input.tawMm.maximum
        );

        if (depletionMin > depletionMax) {
            throw new IllegalStateException(
                    "Interval propagation produced an inverted depletion envelope."
            );
        }

        PlotWaterBalanceState.Status status;
        if (depletionMin >= rawMax) {
            status = PlotWaterBalanceState.Status.IRRIGATION_TRIGGERED_ACROSS_GRID;
        } else if (depletionMax < rawMin) {
            status = PlotWaterBalanceState.Status.NO_IRRIGATION_TRIGGER_ACROSS_GRID;
        } else {
            status = PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE;
        }

        return new Result(
                depletionMin,
                depletionMax,
                input.tawMm.minimum,
                input.tawMm.maximum,
                rawMin,
                rawMax,
                status
        );
    }

    private static Range requireRange(Range value, String name) {
        if (value == null) {
            throw new IllegalArgumentException(name + " is required.");
        }
        return value;
    }

    private static void requireNonNegative(Range range, String name) {
        if (range.minimum < 0.0) {
            throw new IllegalArgumentException(name + " cannot be negative.");
        }
    }

    private static void requireFinite(double value, String name) {
        if (Double.isNaN(value) || Double.isInfinite(value)) {
            throw new IllegalArgumentException(name + " must be finite.");
        }
    }
}
