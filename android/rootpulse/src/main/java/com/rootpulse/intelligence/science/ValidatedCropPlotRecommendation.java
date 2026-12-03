package com.rootpulse.intelligence.science;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Evidence-gated recommendation layer for crop-based irrigation.
 *
 * Quantitative outputs are exposed only when the data-quality
 * policy permits a quantitative recommendation.
 *
 * Evidence quality does not prove local model calibration.
 */
public final class ValidatedCropPlotRecommendation {

    public enum DecisionStatus {
        BLOCKED_BY_DATA_QUALITY,
        ASSESSMENT_INCOMPLETE,
        NO_IRRIGATION_REQUIRED,
        QUANTITATIVE_IRRIGATION_AVAILABLE
    }

    public static final class Result {

        private final DecisionStatus status;
        private final RecommendationQuality.Result dataQuality;
        private final CropPlotIrrigationEngine.Result assessment;
        private final boolean quantitativeDecisionAllowed;
        private final List<String> warnings;

        private Result(
                DecisionStatus status,
                RecommendationQuality.Result dataQuality,
                CropPlotIrrigationEngine.Result assessment,
                boolean quantitativeDecisionAllowed,
                List<String> warnings
        ) {
            this.status = status;
            this.dataQuality = dataQuality;
            this.assessment = assessment;
            this.quantitativeDecisionAllowed =
                    quantitativeDecisionAllowed;
            this.warnings = Collections.unmodifiableList(
                    new ArrayList<>(warnings)
            );
        }

        public DecisionStatus getStatus() {
            return status;
        }

        public RecommendationQuality.Result getDataQuality() {
            return dataQuality;
        }

        public CropPlotIrrigationEngine.Result getAssessment() {
            return assessment;
        }

        public boolean isQuantitativeDecisionAllowed() {
            return quantitativeDecisionAllowed;
        }

        public boolean hasWaterBalance() {
            return assessment != null
                    && assessment.hasWaterBalance();
        }

        public boolean hasIrrigationVolume() {
            return quantitativeDecisionAllowed
                    && assessment != null
                    && assessment.hasIrrigationVolume();
        }

        public boolean hasOperatingDuration() {
            return quantitativeDecisionAllowed
                    && assessment != null
                    && assessment.hasOperatingDuration();
        }

        public List<String> getWarnings() {
            return warnings;
        }

        public double getGrossVolumeM3() {
            requireQuantitativeResult();
            return assessment.getGrossVolumeM3();
        }

        public double getDurationMinutes() {
            requireQuantitativeResult();

            if (!assessment.hasOperatingDuration()) {
                throw new IllegalStateException(
                        "Operating duration is unavailable."
                );
            }

            return assessment.getDurationMinutes();
        }

        private void requireQuantitativeResult() {
            if (!quantitativeDecisionAllowed
                    || assessment == null
                    || !assessment.hasIrrigationVolume()) {
                throw new IllegalStateException(
                        "A validated quantitative irrigation result "
                                + "is unavailable."
                );
            }
        }
    }

    private ValidatedCropPlotRecommendation() {
    }

    /**
     * Applies the evidence gate before running the crop irrigation engine.
     */
    public static Result evaluate(
            CropPlotIrrigationEngine.Input input,
            RecommendationQuality.Result quality
    ) {
        if (input == null) {
            throw new IllegalArgumentException(
                    "Crop irrigation input is required."
            );
        }

        if (quality == null) {
            throw new IllegalArgumentException(
                    "Data quality assessment is required."
            );
        }

        List<String> warnings = new ArrayList<>();
        warnings.addAll(quality.getWarnings());

        if (!quality.isCalculable()
                || !quality.isQuantitativeRecommendationAllowed()) {

            warnings.add(
                    "The crop irrigation calculation was blocked "
                    + "by the data-quality gate. No quantitative "
                    + "irrigation instruction may be issued."
            );

            return new Result(
                    DecisionStatus.BLOCKED_BY_DATA_QUALITY,
                    quality,
                    null,
                    false,
                    warnings
            );
        }

        CropPlotIrrigationEngine.Result assessment =
                CropPlotIrrigationEngine.calculate(input);

        warnings.addAll(assessment.warnings);

        if (assessment.status
                == CropPlotIrrigationEngine.Status.DATA_INCOMPLETE) {

            warnings.add(
                    "Required soil hydraulic data are unavailable. "
                    + "The root-zone assessment is incomplete."
            );

            return new Result(
                    DecisionStatus.ASSESSMENT_INCOMPLETE,
                    quality,
                    assessment,
                    false,
                    warnings
            );
        }

        if (assessment.status
                == CropPlotIrrigationEngine.Status.NO_IRRIGATION_REQUIRED) {

            warnings.add(
                    "The modeled root-zone balance does not currently "
                    + "require additional irrigation."
            );

            return new Result(
                    DecisionStatus.NO_IRRIGATION_REQUIRED,
                    quality,
                    assessment,
                    true,
                    warnings
            );
        }

        if (assessment.status
                == CropPlotIrrigationEngine.Status.IRRIGATION_VOLUME_UNAVAILABLE) {

            warnings.add(
                    "Irrigation volume cannot be calculated because "
                    + "application efficiency is unavailable."
            );

            return new Result(
                    DecisionStatus.ASSESSMENT_INCOMPLETE,
                    quality,
                    assessment,
                    false,
                    warnings
            );
        }

        if (assessment.status
                == CropPlotIrrigationEngine.Status.IRRIGATION_READY) {

            if (!assessment.hasIrrigationVolume()) {
                warnings.add(
                        "The engine returned an irrigation-ready status "
                        + "without a usable volume. Quantitative output "
                        + "has been blocked."
                );

                return new Result(
                        DecisionStatus.ASSESSMENT_INCOMPLETE,
                        quality,
                        assessment,
                        false,
                        warnings
                );
            }

            warnings.add(
                    "The quantitative result depends on the supplied "
                    + "crop, soil, weather and irrigation parameters. "
                    + "Local field validation is required."
            );

            if (!assessment.hasOperatingDuration()) {
                warnings.add(
                        "Operating duration is unavailable because "
                        + "a known total flow rate was not supplied."
                );
            }

            return new Result(
                    DecisionStatus.QUANTITATIVE_IRRIGATION_AVAILABLE,
                    quality,
                    assessment,
                    true,
                    warnings
            );
        }

        warnings.add(
                "Unsupported engine status. Quantitative output "
                + "has been blocked."
        );

        return new Result(
                DecisionStatus.ASSESSMENT_INCOMPLETE,
                quality,
                assessment,
                false,
                warnings
        );
    }
}
