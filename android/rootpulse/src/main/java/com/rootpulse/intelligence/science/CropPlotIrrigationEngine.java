
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.CropProfile;
import com.rootpulse.intelligence.models.IrrigationProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Integrated crop and plot irrigation engine.
 *
 * Combines:
 * - Crop-specific FAO-56 ETc
 * - Root-zone water balance
 * - Irrigation application efficiency
 * - Field area and gross water volume
 * - Operating duration when flow rate is known
 *
 * This is a calculation engine, not the final evidence gate.
 * Production recommendations must pass RecommendationQuality
 * and ValidatedPlotRecommendation.
 */
public final class CropPlotIrrigationEngine {

    public enum Status {
        DATA_INCOMPLETE,
        NO_IRRIGATION_REQUIRED,
        IRRIGATION_VOLUME_UNAVAILABLE,
        IRRIGATION_READY
    }

    private CropPlotIrrigationEngine() {
    }

    public static final class Input {

        public final CropProfile crop;
        public final SoilProfile soil;
        public final IrrigationProfile irrigation;

        public final double et0MmPerDay;
        public final int dayAfterPlanting;

        public final double previousDepletionMm;
        public final double effectiveRainfallMm;
        public final double netIrrigationAppliedMm;

        public final double fieldAreaHectares;

        public Input(
                CropProfile crop,
                SoilProfile soil,
                IrrigationProfile irrigation,
                double et0MmPerDay,
                int dayAfterPlanting,
                double previousDepletionMm,
                double effectiveRainfallMm,
                double netIrrigationAppliedMm,
                double fieldAreaHectares
        ) {
            this.crop = crop;
            this.soil = soil;
            this.irrigation = irrigation;
            this.et0MmPerDay = et0MmPerDay;
            this.dayAfterPlanting = dayAfterPlanting;
            this.previousDepletionMm = previousDepletionMm;
            this.effectiveRainfallMm = effectiveRainfallMm;
            this.netIrrigationAppliedMm = netIrrigationAppliedMm;
            this.fieldAreaHectares = fieldAreaHectares;
        }
    }

    public static final class Result {

        public final Status status;

        public final CropWaterRequirementEngine.Assessment
                cropAssessment;

        public final IrrigationCalculator.Result irrigationResult;

        public final List<String> warnings;

        private Result(
                Status status,
                CropWaterRequirementEngine.Assessment cropAssessment,
                IrrigationCalculator.Result irrigationResult,
                List<String> warnings
        ) {
            this.status = status;
            this.cropAssessment = cropAssessment;
            this.irrigationResult = irrigationResult;

            this.warnings = Collections.unmodifiableList(
                    new ArrayList<>(warnings)
            );
        }

        public boolean hasWaterBalance() {
            return cropAssessment != null;
        }

        public boolean hasIrrigationVolume() {
            return irrigationResult != null;
        }

        public boolean hasOperatingDuration() {
            return irrigationResult != null
                    && irrigationResult.durationAvailable;
        }

        public double getKc() {
            requireAssessment();
            return cropAssessment.getKc();
        }

        public double getEtcMmPerDay() {
            requireAssessment();
            return cropAssessment.getEtcMmPerDay();
        }

        public double getNetIrrigationDepthMm() {
            requireAssessment();
            return cropAssessment.getNetIrrigationToRefillMm();
        }

        public double getGrossVolumeM3() {
            requireIrrigation();
            return irrigationResult.grossVolumeM3;
        }

        public double getGrossVolumeLiters() {
            requireIrrigation();
            return irrigationResult.grossVolumeLiters;
        }

        public double getDurationMinutes() {
            requireIrrigation();

            if (!irrigationResult.durationAvailable) {
                throw new IllegalStateException(
                        "Operating duration is unavailable."
                );
            }

            return irrigationResult.durationMinutes;
        }

        private void requireAssessment() {
            if (cropAssessment == null) {
                throw new IllegalStateException(
                        "Crop water assessment is unavailable."
                );
            }
        }

        private void requireIrrigation() {
            if (irrigationResult == null) {
                throw new IllegalStateException(
                        "Gross irrigation calculation is unavailable."
                );
            }
        }
    }

    /**
     * Calculates crop water requirements and irrigation delivery.
     *
     * effectiveRainfallMm is rainfall already entering the
     * modeled root zone.
     *
     * netIrrigationAppliedMm is water already entering the
     * root zone, not gross water withdrawn from the source.
     */
    public static Result calculate(Input input) {

        validate(input);

        List<String> warnings = new ArrayList<>();

        if (!input.soil.getPlotId().equals(
                input.irrigation.getPlotId())) {
            throw new IllegalArgumentException(
                    "Soil and irrigation profiles must belong "
                            + "to the same plot."
            );
        }

        if (!input.soil.hasKnownWaterRetention()) {
            warnings.add(
                    "Field capacity or wilting point is unavailable. "
                    + "Root-zone water balance was not calculated."
            );

            return new Result(
                    Status.DATA_INCOMPLETE,
                    null,
                    null,
                    warnings
            );
        }

        CropWaterRequirementEngine.Assessment assessment =
                CropWaterRequirementEngine.assess(
                        input.crop,
                        input.soil,
                        input.et0MmPerDay,
                        input.dayAfterPlanting,
                        input.previousDepletionMm,
                        input.effectiveRainfallMm,
                        input.netIrrigationAppliedMm
                );

        double netDepth =
                assessment.getNetIrrigationToRefillMm();

        if (!assessment.isIrrigationRequired()
                || netDepth <= 0.0) {

            warnings.add(
                    "The modeled root-zone balance does not "
                    + "currently require additional irrigation."
            );

            return new Result(
                    Status.NO_IRRIGATION_REQUIRED,
                    assessment,
                    null,
                    warnings
            );
        }

        if (!input.irrigation.hasValidEfficiency()) {
            warnings.add(
                    "Application efficiency is unavailable. "
                    + "Gross water volume and operating time "
                    + "were not calculated."
            );

            return new Result(
                    Status.IRRIGATION_VOLUME_UNAVAILABLE,
                    assessment,
                    null,
                    warnings
            );
        }

        double flowRate =
                input.irrigation.hasKnownFlowRate()
                        ? input.irrigation
                                .getTotalFlowRateM3PerHour()
                        : 0.0;

        IrrigationCalculator.Result irrigationResult =
                IrrigationCalculator.calculate(
                        new IrrigationCalculator.Input(
                                netDepth,
                                input.fieldAreaHectares,
                                input.irrigation
                                        .getApplicationEfficiency(),
                                flowRate
                        )
                );

        if (!input.irrigation.hasKnownFlowRate()) {
            warnings.add(
                    "Flow rate is unavailable. Gross water volume "
                    + "is calculated, but operating duration is not."
            );
        }

        if (input.soil.getInfiltrationRateMmPerHour() == null) {
            warnings.add(
                    "Soil infiltration rate is unavailable. "
                    + "Application intensity and runoff risk "
                    + "were not assessed."
            );
        }

        if (input.soil.getBulkDensityGPerCm3() == null) {
            warnings.add(
                    "Soil bulk density is unavailable. "
                    + "Bulk-density-based assessment is not available."
            );
        }

        warnings.add(
                "Results depend on the validity of supplied inputs. "
                + "Local field validation is still required."
        );

        return new Result(
                Status.IRRIGATION_READY,
                assessment,
                irrigationResult,
                warnings
        );
    }

    private static void validate(Input input) {

        if (input == null) {
            throw new IllegalArgumentException(
                    "Engine input is required."
            );
        }

        if (input.crop == null
                || input.soil == null
                || input.irrigation == null) {
            throw new IllegalArgumentException(
                    "Crop, soil and irrigation profiles are required."
            );
        }

        if (!finite(input.et0MmPerDay)
                || input.et0MmPerDay < 0.0) {
            throw new IllegalArgumentException(
                    "ET0 must be finite and non-negative."
            );
        }

        if (input.dayAfterPlanting < 1
                || input.dayAfterPlanting
                > input.crop.getTotalSeasonDays()) {
            throw new IllegalArgumentException(
                    "Crop age is outside the registered crop season."
            );
        }

        requireNonNegative(
                input.previousDepletionMm,
                "Previous depletion"
        );

        requireNonNegative(
                input.effectiveRainfallMm,
                "Effective rainfall"
        );

        requireNonNegative(
                input.netIrrigationAppliedMm,
                "Net irrigation applied"
        );

        if (!finite(input.fieldAreaHectares)
                || input.fieldAreaHectares <= 0.0
                || input.fieldAreaHectares > 100000.0) {
            throw new IllegalArgumentException(
                    "Field area must be positive and within supported limits."
            );
        }
    }

    private static void requireNonNegative(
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
