package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.CropReferenceRecord;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.ManagementScenario;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.NumericRange;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.ReferenceParameter;

import java.util.List;

/**
 * Resolves a published single crop coefficient without inventing defaults.
 *
 * For Kc_mid and Kc_end, the FAO56 climate correction is applied only when
 * measured/reference RHmin, wind speed at 2 m, and crop height are supplied.
 * Ranges and conditional values require an explicit selection.
 */
public final class CropCoefficientResolver {

    private CropCoefficientResolver() {
    }

    public enum GrowthStage {
        INITIAL,
        MID,
        END
    }

    public static ResolvedCoefficient resolve(
            CropReferenceRecord crop,
            String managementScenarioId,
            GrowthStage stage,
            Double selectedKc,
            Double selectedCropHeightMeters,
            Double windSpeedAt2mMetersPerSecond,
            Double minimumRelativeHumidityPercent
    ) {
        if (crop == null) {
            throw new IllegalArgumentException("Crop reference is required.");
        }
        if (stage == null) {
            throw new IllegalArgumentException("Growth stage is required.");
        }

        ManagementScenario scenario = findScenario(
                crop,
                managementScenarioId
        );

        ReferenceParameter coefficient = getCoefficient(
                crop,
                scenario,
                stage
        );

        double baseKc = resolveParameterValue(
                coefficient,
                selectedKc,
                "Kc " + stage.name()
        );

        Double heightMeters = null;
        double adjustment = 0.0;
        double adjustedKc = baseKc;

        if (stage != GrowthStage.INITIAL) {
            heightMeters = resolveCropHeight(
                    crop,
                    scenario,
                    selectedCropHeightMeters
            );

            requireFinite(
                    windSpeedAt2mMetersPerSecond,
                    "Wind speed at 2 m is required for Kc climate correction."
            );
            requireFinite(
                    minimumRelativeHumidityPercent,
                    "Minimum relative humidity is required for Kc climate correction."
            );

            double wind = windSpeedAt2mMetersPerSecond;
            double rhMin = minimumRelativeHumidityPercent;

            if (wind < 0.0) {
                throw new IllegalArgumentException(
                        "Wind speed cannot be negative."
                );
            }
            if (rhMin < 0.0 || rhMin > 100.0) {
                throw new IllegalArgumentException(
                        "RHmin must be between 0 and 100 percent."
                );
            }

            adjustment = (
                    0.04 * (wind - 2.0)
                            - 0.004 * (rhMin - 45.0)
            ) * Math.pow(heightMeters / 3.0, 0.3);

            adjustedKc = baseKc + adjustment;

            if (!Double.isFinite(adjustedKc) || adjustedKc < 0.0) {
                throw new IllegalArgumentException(
                        "Climate-adjusted Kc is outside the valid physical range."
                );
            }
        }

        String sourceId = scenario != null
                ? scenario.getSourceId()
                : firstSourceId(crop.getSourceIds());

        return new ResolvedCoefficient(
                crop.getCode(),
                scenario == null ? "" : scenario.getId(),
                stage,
                baseKc,
                adjustment,
                adjustedKc,
                heightMeters,
                sourceId,
                stage == GrowthStage.INITIAL
                        ? "Kc_ini is retained as a wetting-management-sensitive reference."
                        : "Kc_mid/Kc_end adjusted using RHmin, u2 at 2 m and crop height."
        );
    }

    private static ManagementScenario findScenario(
            CropReferenceRecord crop,
            String scenarioId
    ) {
        List<ManagementScenario> scenarios =
                crop.getManagementScenarios();

        if (scenarioId == null || scenarioId.trim().isEmpty()) {
            if (scenarios != null && !scenarios.isEmpty()) {
                throw new IllegalArgumentException(
                        "This crop requires an explicit management scenario."
                );
            }
            return null;
        }

        if (scenarios == null || scenarios.isEmpty()) {
            throw new IllegalArgumentException(
                    "The crop has no management scenarios."
            );
        }

        for (ManagementScenario scenario : scenarios) {
            if (scenario.getId().equals(scenarioId.trim())) {
                return scenario;
            }
        }

        throw new IllegalArgumentException(
                "Unknown management scenario: " + scenarioId
        );
    }

    private static ReferenceParameter getCoefficient(
            CropReferenceRecord crop,
            ManagementScenario scenario,
            GrowthStage stage
    ) {
        if (scenario != null) {
            switch (stage) {
                case INITIAL:
                    return scenario.getKcInitial();
                case MID:
                    return scenario.getKcMid();
                case END:
                    return scenario.getKcEnd();
                default:
                    throw new IllegalArgumentException("Unsupported growth stage.");
            }
        }

        switch (stage) {
            case INITIAL:
                return crop.getKcInitial();
            case MID:
                return crop.getKcMid();
            case END:
                return crop.getKcEnd();
            default:
                throw new IllegalArgumentException("Unsupported growth stage.");
        }
    }

    private static double resolveParameterValue(
            ReferenceParameter parameter,
            Double selectedValue,
            String label
    ) {
        if (parameter == null) {
            throw new IllegalArgumentException(
                    label + " is not available for this crop/scenario."
            );
        }

        requireOperationalReferenceKind(parameter, label);

        if (parameter.hasSingleValue()) {
            double value = parameter.getValue();
            if (selectedValue != null
                    && Math.abs(selectedValue - value) > 1e-9) {
                throw new IllegalArgumentException(
                        label + " is a published single value and cannot be overridden here."
                );
            }
            return value;
        }

        if (selectedValue == null || !Double.isFinite(selectedValue)) {
            throw new IllegalArgumentException(
                    label + " is conditional or a range; an explicit value is required."
            );
        }

        NumericRange range = parameter.getRange();
        if (range != null) {
            if (selectedValue < range.getMinimum()
                    || selectedValue > range.getMaximum()) {
                throw new IllegalArgumentException(
                        label + " selection is outside the published range."
                );
            }
            return selectedValue;
        }

        List<Double> values = parameter.getValues();
        if (values != null && !values.isEmpty()) {
            for (Double value : values) {
                if (Math.abs(selectedValue - value) <= 1e-9) {
                    return selectedValue;
                }
            }
            throw new IllegalArgumentException(
                    label + " selection is not one of the published alternatives."
            );
        }

        throw new IllegalArgumentException(
                label + " has no resolvable numeric reference."
        );
    }

    private static void requireOperationalReferenceKind(
            ReferenceParameter parameter,
            String label
    ) {
        String kind = parameter.getKind();
        if (kind == null) {
            return;
        }

        String normalized = kind.trim().toUpperCase(java.util.Locale.ROOT);
        if (normalized.isEmpty()) {
            return;
        }

        if (normalized.contains("PENDING")
                || normalized.contains("DRAFT")
                || normalized.contains("UNPUBLISHED")
                || normalized.contains("UNVERIFIED")
                || normalized.contains("NOT_VALIDATED")) {
            throw new IllegalArgumentException(
                    label + " reference is not validated for operational use: "
                            + kind
            );
        }
    }

    private static double resolveCropHeight(
            CropReferenceRecord crop,
            ManagementScenario scenario,
            Double selectedHeight
    ) {
        NumericRange range;
        Double fixedValue = null;

        if (scenario != null) {
            range = scenario.getCropHeightMeters();
        } else {
            ReferenceParameter parameter = crop.getCropHeightMeters();
            if (parameter == null) {
                throw new IllegalArgumentException(
                        "Crop height is required for climate correction."
                );
            }
            fixedValue = parameter.getValue();
            range = parameter.getRange();
        }

        if (range != null) {
            if (selectedHeight == null || !Double.isFinite(selectedHeight)) {
                throw new IllegalArgumentException(
                        "Select an observed crop height within the published range."
                );
            }
            if (selectedHeight < range.getMinimum()
                    || selectedHeight > range.getMaximum()) {
                throw new IllegalArgumentException(
                        "Observed crop height is outside the reference range."
                );
            }
            if (selectedHeight <= 0.0) {
                throw new IllegalArgumentException(
                        "Crop height must be greater than zero."
                );
            }
            return selectedHeight;
        }

        if (fixedValue != null && Double.isFinite(fixedValue)
                && fixedValue > 0.0) {
            if (selectedHeight != null
                    && Math.abs(selectedHeight - fixedValue) > 1e-9) {
                throw new IllegalArgumentException(
                        "Crop height conflicts with the fixed reference height."
                );
            }
            return fixedValue;
        }

        throw new IllegalArgumentException(
                "No defensible crop height is available for climate correction."
        );
    }

    private static String firstSourceId(List<String> sourceIds) {
        return sourceIds == null || sourceIds.isEmpty()
                ? ""
                : sourceIds.get(0);
    }

    private static void requireFinite(Double value, String message) {
        if (value == null || !Double.isFinite(value)) {
            throw new IllegalArgumentException(message);
        }
    }

    public static final class ResolvedCoefficient {
        private final String cropCode;
        private final String managementScenarioId;
        private final GrowthStage stage;
        private final double baseKc;
        private final double climateAdjustment;
        private final double adjustedKc;
        private final Double cropHeightMeters;
        private final String sourceId;
        private final String methodNote;

        private ResolvedCoefficient(
                String cropCode,
                String managementScenarioId,
                GrowthStage stage,
                double baseKc,
                double climateAdjustment,
                double adjustedKc,
                Double cropHeightMeters,
                String sourceId,
                String methodNote
        ) {
            this.cropCode = cropCode;
            this.managementScenarioId = managementScenarioId;
            this.stage = stage;
            this.baseKc = baseKc;
            this.climateAdjustment = climateAdjustment;
            this.adjustedKc = adjustedKc;
            this.cropHeightMeters = cropHeightMeters;
            this.sourceId = sourceId;
            this.methodNote = methodNote;
        }

        public String getCropCode() { return cropCode; }
        public String getManagementScenarioId() { return managementScenarioId; }
        public GrowthStage getStage() { return stage; }
        public double getBaseKc() { return baseKc; }
        public double getClimateAdjustment() { return climateAdjustment; }
        public double getAdjustedKc() { return adjustedKc; }
        public Double getCropHeightMeters() { return cropHeightMeters; }
        public String getSourceId() { return sourceId; }
        public String getMethodNote() { return methodNote; }
    }
}
