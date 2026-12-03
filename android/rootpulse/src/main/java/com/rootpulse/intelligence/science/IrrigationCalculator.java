
package com.rootpulse.intelligence.science;

/**
 * Converts net irrigation depth into gross water volume
 * and irrigation operating time.
 *
 * Units:
 * Area: hectares
 * Water depth: mm
 * Volume: cubic meters and liters
 * Flow rate: cubic meters/hour
 * Duration: hours
 */
public final class IrrigationCalculator {

    private IrrigationCalculator() {
    }

    public static final class Input {

        public final double netIrrigationDepthMm;
        public final double fieldAreaHectares;
        public final double applicationEfficiency;
        public final double totalFlowRateM3PerHour;

        public Input(
                double netIrrigationDepthMm,
                double fieldAreaHectares,
                double applicationEfficiency,
                double totalFlowRateM3PerHour
        ) {
            this.netIrrigationDepthMm = netIrrigationDepthMm;
            this.fieldAreaHectares = fieldAreaHectares;
            this.applicationEfficiency = applicationEfficiency;
            this.totalFlowRateM3PerHour =
                    totalFlowRateM3PerHour;
        }
    }

    public static final class Result {

        public final double netVolumeM3;
        public final double grossVolumeM3;
        public final double grossVolumeLiters;
        public final double grossIrrigationDepthMm;
        public final double applicationEfficiencyPercent;
        public final double durationHours;
        public final double durationMinutes;
        public final boolean durationAvailable;

        private Result(
                double netVolumeM3,
                double grossVolumeM3,
                double grossVolumeLiters,
                double grossIrrigationDepthMm,
                double applicationEfficiencyPercent,
                double durationHours,
                double durationMinutes,
                boolean durationAvailable
        ) {
            this.netVolumeM3 = netVolumeM3;
            this.grossVolumeM3 = grossVolumeM3;
            this.grossVolumeLiters = grossVolumeLiters;
            this.grossIrrigationDepthMm = grossIrrigationDepthMm;
            this.applicationEfficiencyPercent =
                    applicationEfficiencyPercent;
            this.durationHours = durationHours;
            this.durationMinutes = durationMinutes;
            this.durationAvailable = durationAvailable;
        }
    }

    /**
     * Calculates gross irrigation volume and, when possible,
     * the required operating duration.
     *
     * A flow rate of zero means that duration is unavailable.
     */
    public static Result calculate(Input input) {

        validate(input);

        // 1 mm over 1 hectare = 10 cubic meters.
        double netVolumeM3 =
                input.netIrrigationDepthMm
                * input.fieldAreaHectares
                * 10.0;

        // Gross volume accounts for application losses.
        double grossVolumeM3 =
                netVolumeM3 / input.applicationEfficiency;

        double grossVolumeLiters =
                grossVolumeM3 * 1000.0;

        double grossDepthMm =
                input.netIrrigationDepthMm
                / input.applicationEfficiency;

        boolean durationAvailable =
                input.totalFlowRateM3PerHour > 0.0;

        double durationHours = -1.0;
        double durationMinutes = -1.0;

        if (durationAvailable) {
            durationHours =
                    grossVolumeM3 / input.totalFlowRateM3PerHour;

            durationMinutes = durationHours * 60.0;
        }

        return new Result(
                netVolumeM3,
                grossVolumeM3,
                grossVolumeLiters,
                grossDepthMm,
                input.applicationEfficiency * 100.0,
                durationHours,
                durationMinutes,
                durationAvailable
        );
    }

    private static void validate(Input input) {

        if (input == null) {
            throw new IllegalArgumentException(
                    "Irrigation input is required."
            );
        }

        if (!finite(input.netIrrigationDepthMm)
                || input.netIrrigationDepthMm < 0.0
                || input.netIrrigationDepthMm > 500.0) {
            throw new IllegalArgumentException(
                    "Invalid net irrigation depth."
            );
        }

        if (!finite(input.fieldAreaHectares)
                || input.fieldAreaHectares <= 0.0
                || input.fieldAreaHectares > 100000.0) {
            throw new IllegalArgumentException(
                    "Invalid field area."
            );
        }

        if (!finite(input.applicationEfficiency)
                || input.applicationEfficiency <= 0.0
                || input.applicationEfficiency > 1.0) {
            throw new IllegalArgumentException(
                    "Application efficiency must be greater than 0 and at most 1."
            );
        }

        if (!finite(input.totalFlowRateM3PerHour)
                || input.totalFlowRateM3PerHour < 0.0
                || input.totalFlowRateM3PerHour > 1000000.0) {
            throw new IllegalArgumentException(
                    "Invalid total flow rate."
            );
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
