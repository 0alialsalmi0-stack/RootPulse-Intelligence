
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.IrrigationProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Integrated irrigation assessment for one agricultural plot.
 *
 * Connects:
 * - Soil hydraulic properties
 * - Irrigation system configuration
 * - Root-zone water balance
 * - Gross irrigation volume
 * - Irrigation operating duration when flow is known
 *
 * Units:
 * - Soil water content: m3/m3
 * - Root depth: m
 * - Water depths: mm
 * - Area: hectares
 * - Flow: m3/hour
 *
 * This engine does not invent missing field parameters.
 */
public final class PlotIrrigationAssessment {

    public enum Status {
        DATA_INCOMPLETE,
        NO_IRRIGATION_REQUIRED,
        IRRIGATION_VOLUME_AVAILABLE,
        IRRIGATION_VOLUME_UNAVAILABLE
    }

    private PlotIrrigationAssessment() {
    }

    public static final class Input {

        public final SoilProfile soilProfile;
        public final IrrigationProfile irrigationProfile;

        public final double rootDepthMeters;
        public final double depletionFraction;
        public final double previousDepletionMm;

        public final double cropEvapotranspirationMm;
        public final double effectiveRainfallMm;
        public final double netIrrigationAppliedMm;

        public final double fieldAreaHectares;

        public Input(
                SoilProfile soilProfile,
                IrrigationProfile irrigationProfile,
                double rootDepthMeters,
                double depletionFraction,
                double previousDepletionMm,
                double cropEvapotranspirationMm,
                double effectiveRainfallMm,
                double netIrrigationAppliedMm,
                double fieldAreaHectares
        ) {
            this.soilProfile = soilProfile;
            this.irrigationProfile = irrigationProfile;
            this.rootDepthMeters = rootDepthMeters;
            this.depletionFraction = depletionFraction;
            this.previousDepletionMm = previousDepletionMm;
            this.cropEvapotranspirationMm =
                    cropEvapotranspirationMm;
            this.effectiveRainfallMm = effectiveRainfallMm;
            this.netIrrigationAppliedMm =
                    netIrrigationAppliedMm;
            this.fieldAreaHectares = fieldAreaHectares;
        }
    }

    public static final class Result {

        public final Status status;

        public final RootZoneWaterBalance.Result waterBalance;

        /**
         * Null when gross irrigation cannot be calculated.
         */
        public final IrrigationCalculator.Result irrigation;

        public final List<String> warnings;

        private Result(
                Status status,
                RootZoneWaterBalance.Result waterBalance,
                IrrigationCalculator.Result irrigation,
                List<String> warnings
        ) {
            this.status = status;
            this.waterBalance = waterBalance;
            this.irrigation = irrigation;

            this.warnings = Collections.unmodifiableList(
                    new ArrayList<>(warnings)
            );
        }

        public boolean hasWaterBalance() {
            return waterBalance != null;
        }

        public boolean hasIrrigationVolume() {
            return irrigation != null;
        }

        public boolean hasOperatingDuration() {
            return irrigation != null
                    && irrigation.durationAvailable;
        }
    }

    /**
     * Performs an integrated assessment for one plot.
     *
     * Missing soil retention data prevents water-balance
     * calculation. Missing irrigation efficiency prevents
     * gross irrigation volume calculation.
     */
    public static Result calculate(Input input) {

        validateInput(input);

        List<String> warnings = new ArrayList<>();

        SoilProfile soil = input.soilProfile;
        IrrigationProfile irrigationProfile =
                input.irrigationProfile;

        if (!soil.getPlotId().equals(
                irrigationProfile.getPlotId())) {
            throw new IllegalArgumentException(
                    "Soil and irrigation profiles must belong to the same plot."
            );
        }

        if (!soil.hasKnownWaterRetention()) {
            warnings.add(
                    "Field capacity or wilting point is unknown. "
                    + "Root-zone water balance cannot be calculated."
            );

            return new Result(
                    Status.DATA_INCOMPLETE,
                    null,
                    null,
                    warnings
            );
        }

        RootZoneWaterBalance.Input balanceInput =
                new RootZoneWaterBalance.Input(
                        soil.getFieldCapacity(),
                        soil.getWiltingPoint(),
                        input.rootDepthMeters,
                        input.depletionFraction,
                        input.previousDepletionMm,
                        input.cropEvapotranspirationMm,
                        input.effectiveRainfallMm,
                        input.netIrrigationAppliedMm
                );

        RootZoneWaterBalance.Result balance =
                RootZoneWaterBalance.calculate(balanceInput);

        double netRecommendedDepth =
                balance.netIrrigationToRefillMm;

        if (netRecommendedDepth <= 0.0) {

            warnings.add(
                    "No additional net irrigation depth is required "
                    + "to return depletion to the selected RAW threshold."
            );

            return new Result(
                    Status.NO_IRRIGATION_REQUIRED,
                    balance,
                    null,
                    warnings
            );
        }

        if (!irrigationProfile.hasValidEfficiency()) {

            warnings.add(
                    "Irrigation application efficiency is unknown. "
                    + "Gross water volume and operating time were not calculated."
            );

            return new Result(
                    Status.IRRIGATION_VOLUME_UNAVAILABLE,
                    balance,
                    null,
                    warnings
            );
        }

        double flowRate =
                irrigationProfile.hasKnownFlowRate()
                        ? irrigationProfile.getTotalFlowRateM3PerHour()
                        : 0.0;

        IrrigationCalculator.Input irrigationInput =
                new IrrigationCalculator.Input(
                        netRecommendedDepth,
                        input.fieldAreaHectares,
                        irrigationProfile.getApplicationEfficiency(),
                        flowRate
                );

        IrrigationCalculator.Result irrigation =
                IrrigationCalculator.calculate(irrigationInput);

        if (!irrigationProfile.hasKnownFlowRate()) {
            warnings.add(
                    "Flow rate is unknown. Water volume is available, "
                    + "but operating duration cannot be calculated."
            );
        }

        if (soil.getInfiltrationRateMmPerHour() == null) {
            warnings.add(
                    "Soil infiltration rate is unknown. "
                    + "Application intensity and runoff risk were not assessed."
            );
        }

        if (soil.getBulkDensityGPerCm3() == null) {
            warnings.add(
                    "Soil bulk density is unknown. "
                    + "Bulk-density-based soil assessment is unavailable."
            );
        }

        return new Result(
                Status.IRRIGATION_VOLUME_AVAILABLE,
                balance,
                irrigation,
                warnings
        );
    }

    private static void validateInput(Input input) {

        if (input == null) {
            throw new IllegalArgumentException(
                    "Assessment input is required."
            );
        }

        if (input.soilProfile == null) {
            throw new IllegalArgumentException(
                    "Soil profile is required."
            );
        }

        if (input.irrigationProfile == null) {
            throw new IllegalArgumentException(
                    "Irrigation profile is required."
            );
        }

        requireFinitePositive(
                input.rootDepthMeters,
                "Root depth"
        );

        if (input.rootDepthMeters > 5.0) {
            throw new IllegalArgumentException(
                    "Root depth exceeds the supported limit of 5 meters."
            );
        }

        if (!finite(input.depletionFraction)
                || input.depletionFraction <= 0.0
                || input.depletionFraction > 1.0) {
            throw new IllegalArgumentException(
                    "Depletion fraction must be greater than 0 and at most 1."
            );
        }

        requireFiniteNonNegative(
                input.previousDepletionMm,
                "Previous depletion"
        );

        requireFiniteNonNegative(
                input.cropEvapotranspirationMm,
                "Crop evapotranspiration"
        );

        requireFiniteNonNegative(
                input.effectiveRainfallMm,
                "Effective rainfall"
        );

        requireFiniteNonNegative(
                input.netIrrigationAppliedMm,
                "Net irrigation already applied"
        );

        requireFinitePositive(
                input.fieldAreaHectares,
                "Field area"
        );
    }

    private static void requireFinitePositive(
            double value,
            String label
    ) {
        if (!finite(value) || value <= 0.0) {
            throw new IllegalArgumentException(
                    label + " must be a finite positive value."
            );
        }
    }

    private static void requireFiniteNonNegative(
            double value,
            String label
    ) {
        if (!finite(value) || value < 0.0) {
            throw new IllegalArgumentException(
                    label + " must be finite and non-negative."
            );
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
