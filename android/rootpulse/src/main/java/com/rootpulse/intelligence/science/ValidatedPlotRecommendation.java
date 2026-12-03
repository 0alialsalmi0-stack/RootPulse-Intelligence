
package com.rootpulse.intelligence.science;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Final evidence-gated irrigation decision engine for one plot.
 *
 * Execution sequence:
 *
 * 1. Check data quality and evidence eligibility.
 * 2. Block calculations when critical evidence is insufficient.
 * 3. Run the integrated plot irrigation assessment.
 * 4. Classify the decision outcome.
 * 5. Expose quantitative results only when permitted.
 *
 * This class does not claim local calibration or statistical accuracy.
 */
public final class ValidatedPlotRecommendation {

    public enum DecisionStatus {
        BLOCKED_BY_DATA_QUALITY,
        ASSESSMENT_INCOMPLETE,
        NO_IRRIGATION_REQUIRED,
        QUANTITATIVE_IRRIGATION_AVAILABLE
    }

    public static final class Result {

        private final DecisionStatus decisionStatus;

        private final RecommendationQuality.Result dataQuality;

        private final PlotIrrigationAssessment.Result assessment;

        private final boolean quantitativeDecisionAllowed;

        private final List<String> warnings;

        private Result(
                DecisionStatus decisionStatus,
                RecommendationQuality.Result dataQuality,
                PlotIrrigationAssessment.Result assessment,
                boolean quantitativeDecisionAllowed,
                List<String> warnings
        ) {
            this.decisionStatus = decisionStatus;
            this.dataQuality = dataQuality;
            this.assessment = assessment;
            this.quantitativeDecisionAllowed =
                    quantitativeDecisionAllowed;

            this.warnings = Collections.unmodifiableList(
                    new ArrayList<>(warnings)
            );
        }

        public DecisionStatus getDecisionStatus() {
            return decisionStatus;
        }

        public RecommendationQuality.Result getDataQuality() {
            return dataQuality;
        }

        /**
         * Null when quality gating prevented the calculation.
         */
        public PlotIrrigationAssessment.Result getAssessment() {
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
    }

    private ValidatedPlotRecommendation() {
    }

    /**
     * Executes an evidence-gated assessment for one agricultural plot.
     *
     * The caller must first assess provenance records through
     * RecommendationQuality.assess().
     *
     * No irrigation calculation is executed when critical evidence
     * is missing, estimated, or unverified under the quality policy.
     */
    public static Result evaluate(
            PlotIrrigationAssessment.Input input,
            RecommendationQuality.Result quality
    ) {
        if (input == null) {
            throw new IllegalArgumentException(
                    "Plot assessment input is required."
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
                    "The irrigation assessment was blocked by the "
                    + "data-quality gate. No quantitative irrigation "
                    + "instruction may be issued."
            );

            return new Result(
                    DecisionStatus.BLOCKED_BY_DATA_QUALITY,
                    quality,
                    null,
                    false,
                    warnings
            );
        }

        PlotIrrigationAssessment.Result assessment =
                PlotIrrigationAssessment.calculate(input);

        warnings.addAll(assessment.warnings);

        if (assessment.status
                == PlotIrrigationAssessment.Status.DATA_INCOMPLETE) {

            warnings.add(
                    "The root-zone water balance could not be completed. "
                    + "Required soil hydraulic properties are unavailable."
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
                == PlotIrrigationAssessment.Status.IRRIGATION_VOLUME_UNAVAILABLE) {

            warnings.add(
                    "A quantitative irrigation volume cannot be issued "
                    + "because irrigation application efficiency is unknown."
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
                == PlotIrrigationAssessment.Status.NO_IRRIGATION_REQUIRED) {

            warnings.add(
                    "The current modeled root-zone balance does not "
                    + "require additional irrigation to reach the "
                    + "selected management threshold."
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
                == PlotIrrigationAssessment.Status.IRRIGATION_VOLUME_AVAILABLE) {

            warnings.add(
                    "The calculated irrigation volume is conditional "
                    + "on the validity of the supplied soil, crop, "
                    + "rainfall, irrigation-efficiency and water-balance inputs."
            );

            if (!assessment.hasOperatingDuration()) {
                warnings.add(
                        "Operating duration is unavailable because "
                        + "a verified total flow rate was not supplied."
                );
            }

            warnings.add(
                    "This result is not a substitute for field validation. "
                    + "RootPulse has not been locally calibrated for "
                    + "Hadramout through field trials."
            );

            return new Result(
                    DecisionStatus.QUANTITATIVE_IRRIGATION_AVAILABLE,
                    quality,
                    assessment,
                    true,
                    warnings
            );
        }

        warnings.add(
                "The assessment returned an unsupported status. "
                + "No quantitative recommendation was issued."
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
