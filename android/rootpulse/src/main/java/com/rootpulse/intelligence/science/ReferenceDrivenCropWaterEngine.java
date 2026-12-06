package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.CropReferenceRecord;
import com.rootpulse.intelligence.models.SoilProfile;

/**
 * Connects the evidence-preserving crop reference catalog to the daily
 * root-zone water balance.
 *
 * This class calculates a scientific assessment, not an operational
 * irrigation recommendation. It never derives effective rainfall,
 * assumes a root depth, or converts depth to pump runtime.
 */
public final class ReferenceDrivenCropWaterEngine {

    private ReferenceDrivenCropWaterEngine() {
    }

    public static final class Input {
        public final CropReferenceRecord crop;
        public final String managementScenarioId;
        public final CropCoefficientResolver.GrowthStage growthStage;
        public final Double selectedKc;
        public final Double selectedCropHeightMeters;
        public final double et0MmPerDay;
        public final double windSpeedAt2mMetersPerSecond;
        public final double minimumRelativeHumidityPercent;
        public final Double selectedReferenceP;
        public final double selectedRootDepthMeters;
        public final String rootDepthEvidence;
        public final SoilProfile soil;
        public final double previousDepletionMm;
        public final double effectiveRainfallMm;
        public final double netIrrigationMm;

        public Input(
                CropReferenceRecord crop,
                String managementScenarioId,
                CropCoefficientResolver.GrowthStage growthStage,
                Double selectedKc,
                Double selectedCropHeightMeters,
                double et0MmPerDay,
                double windSpeedAt2mMetersPerSecond,
                double minimumRelativeHumidityPercent,
                Double selectedReferenceP,
                double selectedRootDepthMeters,
                String rootDepthEvidence,
                SoilProfile soil,
                double previousDepletionMm,
                double effectiveRainfallMm,
                double netIrrigationMm
        ) {
            this.crop = crop;
            this.managementScenarioId = managementScenarioId;
            this.growthStage = growthStage;
            this.selectedKc = selectedKc;
            this.selectedCropHeightMeters = selectedCropHeightMeters;
            this.et0MmPerDay = et0MmPerDay;
            this.windSpeedAt2mMetersPerSecond =
                    windSpeedAt2mMetersPerSecond;
            this.minimumRelativeHumidityPercent =
                    minimumRelativeHumidityPercent;
            this.selectedReferenceP = selectedReferenceP;
            this.selectedRootDepthMeters = selectedRootDepthMeters;
            this.rootDepthEvidence = rootDepthEvidence;
            this.soil = soil;
            this.previousDepletionMm = previousDepletionMm;
            this.effectiveRainfallMm = effectiveRainfallMm;
            this.netIrrigationMm = netIrrigationMm;
        }
    }

    public static final class Assessment {
        public final String cropCode;
        public final String managementScenarioId;
        public final double et0MmPerDay;
        public final CropCoefficientResolver.ResolvedCoefficient coefficient;
        public final double etcMmPerDay;
        public final DepletionFractionResolver.ResolvedDepletionFraction depletionFraction;
        public final double rootDepthMeters;
        public final String rootDepthEvidence;
        public final String soilParameterSource;
        public final SoilProfile.ParameterQuality fieldCapacityQuality;
        public final SoilProfile.ParameterQuality wiltingPointQuality;
        public final RootZoneWaterBalance.Result waterBalance;

        private Assessment(
                Input input,
                CropCoefficientResolver.ResolvedCoefficient coefficient,
                double etcMmPerDay,
                DepletionFractionResolver.ResolvedDepletionFraction depletionFraction,
                RootZoneWaterBalance.Result waterBalance
        ) {
            this.cropCode = input.crop.getCode();
            this.managementScenarioId = coefficient.getManagementScenarioId();
            this.et0MmPerDay = input.et0MmPerDay;
            this.coefficient = coefficient;
            this.etcMmPerDay = etcMmPerDay;
            this.depletionFraction = depletionFraction;
            this.rootDepthMeters = input.selectedRootDepthMeters;
            this.rootDepthEvidence = input.rootDepthEvidence.trim();
            this.soilParameterSource = input.soil.getParameterSource();
            this.fieldCapacityQuality = input.soil.getFieldCapacityQuality();
            this.wiltingPointQuality = input.soil.getWiltingPointQuality();
            this.waterBalance = waterBalance;
        }

        /**
         * Reference catalog values are not locally calibrated.
         * This engine intentionally never grants operational approval.
         */
        public boolean isOperationalRecommendationAllowed() {
            return false;
        }
    }

    public static Assessment assess(Input input) {
        validate(input);

        CropCoefficientResolver.ResolvedCoefficient coefficient =
                CropCoefficientResolver.resolve(
                        input.crop,
                        input.managementScenarioId,
                        input.growthStage,
                        input.selectedKc,
                        input.selectedCropHeightMeters,
                        input.windSpeedAt2mMetersPerSecond,
                        input.minimumRelativeHumidityPercent
                );

        double etc = coefficient.getAdjustedKc()
                * input.et0MmPerDay;

        if (!Double.isFinite(etc) || etc < 0.0) {
            throw new IllegalArgumentException(
                    "Calculated ETc is outside the valid range."
            );
        }

        DepletionFractionResolver.ResolvedDepletionFraction depletion =
                DepletionFractionResolver.resolve(
                        input.crop,
                        etc,
                        input.selectedReferenceP
                );

        validateRootDepth(input);

        RootZoneWaterBalance.Result balance =
                RootZoneWaterBalance.calculate(
                        new RootZoneWaterBalance.Input(
                                input.soil.getFieldCapacity(),
                                input.soil.getWiltingPoint(),
                                input.selectedRootDepthMeters,
                                depletion.getAdjustedP(),
                                input.previousDepletionMm,
                                etc,
                                input.effectiveRainfallMm,
                                input.netIrrigationMm
                        )
                );

        return new Assessment(
                input,
                coefficient,
                etc,
                depletion,
                balance
        );
    }

    private static void validate(Input input) {
        if (input == null) {
            throw new IllegalArgumentException(
                    "Reference-driven crop water input is required."
            );
        }
        if (input.crop == null) {
            throw new IllegalArgumentException("Crop reference is required.");
        }
        if (input.soil == null) {
            throw new IllegalArgumentException("Soil profile is required.");
        }
        if (!input.soil.hasKnownWaterRetention()
                || input.soil.getFieldCapacity() == null
                || input.soil.getWiltingPoint() == null) {
            throw new IllegalArgumentException(
                    "Measured or explicitly sourced field capacity and wilting point are required."
            );
        }
        requireFiniteNonNegative(input.et0MmPerDay, "ET0");
        requireFiniteNonNegative(
                input.windSpeedAt2mMetersPerSecond,
                "Wind speed at 2 m"
        );
        if (!Double.isFinite(input.minimumRelativeHumidityPercent)
                || input.minimumRelativeHumidityPercent < 0.0
                || input.minimumRelativeHumidityPercent > 100.0) {
            throw new IllegalArgumentException(
                    "RHmin must be between 0 and 100 percent."
            );
        }
        requireFiniteNonNegative(
                input.previousDepletionMm,
                "Previous depletion"
        );
        requireFiniteNonNegative(
                input.effectiveRainfallMm,
                "Effective rainfall"
        );
        requireFiniteNonNegative(
                input.netIrrigationMm,
                "Net irrigation"
        );
    }

    private static void validateRootDepth(Input input) {
        double selected = input.selectedRootDepthMeters;

        if (!Double.isFinite(selected)
                || selected <= 0.0
                || selected > 10.0) {
            throw new IllegalArgumentException(
                    "A selected effective root depth between 0 and 10 m is required."
            );
        }

        if (input.rootDepthEvidence == null
                || input.rootDepthEvidence.trim().isEmpty()) {
            throw new IllegalArgumentException(
                    "Root-depth selection requires evidence/provenance."
            );
        }

        if (input.crop.getRootDepthMeters() != null) {
            if (selected < input.crop.getRootDepthMeters().getMinimum()
                    || selected > input.crop.getRootDepthMeters().getMaximum()) {
                throw new IllegalArgumentException(
                        "Selected root depth is outside the published crop reference range."
                );
            }
        } else if (!input.rootDepthEvidence.trim().toLowerCase()
                .contains("measured")) {
            throw new IllegalArgumentException(
                    "This crop has no published root-depth range; a measured effective root depth is required."
            );
        }
    }

    private static void requireFiniteNonNegative(
            double value,
            String label
    ) {
        if (!Double.isFinite(value) || value < 0.0) {
            throw new IllegalArgumentException(
                    label + " must be finite and non-negative."
            );
        }
    }
}
