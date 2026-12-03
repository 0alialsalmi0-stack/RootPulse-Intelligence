
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.DataProvenance;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Evaluates evidence quality before RootPulse issues an irrigation
 * recommendation.
 *
 * Separates:
 * 1. Calculation eligibility.
 * 2. Input evidence quality.
 * 3. Permission to issue a quantitative recommendation.
 *
 * IMPORTANT:
 * Confidence classes are operational evidence classes.
 * They are NOT statistical probabilities or model accuracy scores.
 *
 * This class does not establish local model calibration.
 */
public final class RecommendationQuality {

    public enum ConfidenceClass {
        HIGH,
        MODERATE,
        LOW,
        INSUFFICIENT
    }

    public enum CalculationStatus {
        CALCULABLE,
        MISSING_CRITICAL_INPUTS
    }

    public static final class Result {

        private final CalculationStatus calculationStatus;
        private final ConfidenceClass confidenceClass;

        private final boolean quantitativeRecommendationAllowed;

        private final List<String> missingCriticalVariables;
        private final List<String> estimatedCriticalVariables;
        private final List<String> unverifiedCriticalVariables;
        private final List<String> missingSupportingVariables;
        private final List<String> warnings;

        private Result(
                CalculationStatus calculationStatus,
                ConfidenceClass confidenceClass,
                boolean quantitativeRecommendationAllowed,
                List<String> missingCriticalVariables,
                List<String> estimatedCriticalVariables,
                List<String> unverifiedCriticalVariables,
                List<String> missingSupportingVariables,
                List<String> warnings
        ) {
            this.calculationStatus = calculationStatus;
            this.confidenceClass = confidenceClass;
            this.quantitativeRecommendationAllowed =
                    quantitativeRecommendationAllowed;

            this.missingCriticalVariables = immutableCopy(
                    missingCriticalVariables
            );

            this.estimatedCriticalVariables = immutableCopy(
                    estimatedCriticalVariables
            );

            this.unverifiedCriticalVariables = immutableCopy(
                    unverifiedCriticalVariables
            );

            this.missingSupportingVariables = immutableCopy(
                    missingSupportingVariables
            );

            this.warnings = immutableCopy(warnings);
        }

        public CalculationStatus getCalculationStatus() {
            return calculationStatus;
        }

        public ConfidenceClass getConfidenceClass() {
            return confidenceClass;
        }

        public boolean isCalculable() {
            return calculationStatus == CalculationStatus.CALCULABLE;
        }

        public boolean isQuantitativeRecommendationAllowed() {
            return quantitativeRecommendationAllowed;
        }

        public List<String> getMissingCriticalVariables() {
            return missingCriticalVariables;
        }

        public List<String> getEstimatedCriticalVariables() {
            return estimatedCriticalVariables;
        }

        public List<String> getUnverifiedCriticalVariables() {
            return unverifiedCriticalVariables;
        }

        public List<String> getMissingSupportingVariables() {
            return missingSupportingVariables;
        }

        public List<String> getWarnings() {
            return warnings;
        }

        private static List<String> immutableCopy(List<String> values) {
            return Collections.unmodifiableList(
                    new ArrayList<>(values)
            );
        }
    }

    private RecommendationQuality() {
    }

    /**
     * Evaluates data evidence for one calculation or recommendation.
     *
     * Critical variables:
     * Inputs without which the requested calculation must not proceed.
     *
     * Supporting variables:
     * Inputs that improve interpretation but are not mandatory
     * for the specific calculation.
     *
     * Every variable code must match DataProvenance.variableCode.
     */
    public static Result assess(
            Collection<String> criticalVariableCodes,
            Collection<String> supportingVariableCodes,
            Collection<DataProvenance> provenanceRecords
    ) {
        validateCollections(
                criticalVariableCodes,
                supportingVariableCodes,
                provenanceRecords
        );

        Set<String> critical = normalizeCodes(
                criticalVariableCodes,
                "Critical"
        );

        Set<String> supporting = normalizeCodes(
                supportingVariableCodes,
                "Supporting"
        );

        if (critical.isEmpty()) {
            throw new IllegalArgumentException(
                    "At least one critical variable is required."
            );
        }

        Set<String> overlap = new HashSet<>(critical);
        overlap.retainAll(supporting);

        if (!overlap.isEmpty()) {
            throw new IllegalArgumentException(
                    "A variable cannot be both critical and supporting: "
                    + overlap
            );
        }

        Map<String, DataProvenance> records =
                indexRecords(provenanceRecords);

        List<String> missingCritical = new ArrayList<>();
        List<String> estimatedCritical = new ArrayList<>();
        List<String> unverifiedCritical = new ArrayList<>();
        List<String> missingSupporting = new ArrayList<>();
        List<String> warnings = new ArrayList<>();

        boolean criticalEvidenceFullyControlled = true;
        boolean supportingEvidenceFullyControlled = true;
        boolean criticalEvidenceWeak = false;

        for (String code : critical) {
            DataProvenance record = records.get(code);

            if (record == null || record.isMissing()) {
                missingCritical.add(code);
                criticalEvidenceFullyControlled = false;
                continue;
            }

            if (!record.hasTraceableSource()) {
                unverifiedCritical.add(code);
                criticalEvidenceFullyControlled = false;
                criticalEvidenceWeak = true;
                continue;
            }

            DataProvenance.QualityStatus quality =
                    record.getQualityStatus();

            if (quality == DataProvenance.QualityStatus.ESTIMATED) {
                estimatedCritical.add(code);
                criticalEvidenceFullyControlled = false;
                criticalEvidenceWeak = true;
            } else if (quality == DataProvenance.QualityStatus.UNVERIFIED) {
                unverifiedCritical.add(code);
                criticalEvidenceFullyControlled = false;
                criticalEvidenceWeak = true;
            } else if (quality == DataProvenance.QualityStatus.PRELIMINARY) {
                criticalEvidenceFullyControlled = false;
            } else if (quality
                    != DataProvenance.QualityStatus.QUALITY_CONTROLLED) {
                criticalEvidenceFullyControlled = false;
            }
        }

        for (String code : supporting) {
            DataProvenance record = records.get(code);

            if (record == null || record.isMissing()) {
                missingSupporting.add(code);
                supportingEvidenceFullyControlled = false;
                continue;
            }

            if (!record.hasTraceableSource()
                    || record.getQualityStatus()
                    != DataProvenance.QualityStatus.QUALITY_CONTROLLED) {
                supportingEvidenceFullyControlled = false;
            }
        }

        if (!missingCritical.isEmpty()) {
            warnings.add(
                    "Critical inputs are missing. The requested "
                    + "calculation must not proceed."
            );
        }

        if (!estimatedCritical.isEmpty()) {
            warnings.add(
                    "One or more critical inputs are estimates. "
                    + "A quantitative irrigation decision is not permitted."
            );
        }

        if (!unverifiedCritical.isEmpty()) {
            warnings.add(
                    "One or more critical inputs have no verifiable source. "
                    + "A quantitative irrigation decision is not permitted."
            );
        }

        if (!missingSupporting.isEmpty()) {
            warnings.add(
                    "Supporting data are incomplete. "
                    + "Interpretation is limited."
            );
        }

        boolean calculable = missingCritical.isEmpty();

        ConfidenceClass confidence;

        if (!calculable) {
            confidence = ConfidenceClass.INSUFFICIENT;
        } else if (criticalEvidenceWeak) {
            confidence = ConfidenceClass.LOW;
        } else if (criticalEvidenceFullyControlled
                && supportingEvidenceFullyControlled) {
            confidence = ConfidenceClass.HIGH;
        } else {
            confidence = ConfidenceClass.MODERATE;
        }

        boolean quantitativeAllowed =
                calculable
                && (confidence == ConfidenceClass.HIGH
                || confidence == ConfidenceClass.MODERATE);

        if (confidence == ConfidenceClass.MODERATE) {
            warnings.add(
                    "Calculation is possible, but some evidence is "
                    + "preliminary or supporting data are incomplete. "
                    + "Display the limitations with the result."
            );
        }

        if (confidence == ConfidenceClass.LOW) {
            warnings.add(
                    "The calculation may be explored for analysis only. "
                    + "Do not issue a quantitative irrigation instruction."
            );
        }

        if (confidence == ConfidenceClass.HIGH
                || confidence == ConfidenceClass.MODERATE) {
            warnings.add(
                    "Evidence quality does not prove model accuracy "
                    + "or local calibration. Field validation remains necessary."
            );
        }

        return new Result(
                calculable
                        ? CalculationStatus.CALCULABLE
                        : CalculationStatus.MISSING_CRITICAL_INPUTS,
                confidence,
                quantitativeAllowed,
                missingCritical,
                estimatedCritical,
                unverifiedCritical,
                missingSupporting,
                warnings
        );
    }

    private static void validateCollections(
            Collection<String> critical,
            Collection<String> supporting,
            Collection<DataProvenance> records
    ) {
        if (critical == null) {
            throw new IllegalArgumentException(
                    "Critical variable list is required."
            );
        }

        if (supporting == null) {
            throw new IllegalArgumentException(
                    "Supporting variable list is required."
            );
        }

        if (records == null) {
            throw new IllegalArgumentException(
                    "Provenance records are required."
            );
        }
    }

    private static Set<String> normalizeCodes(
            Collection<String> values,
            String label
    ) {
        Set<String> result = new HashSet<>();

        for (String value : values) {
            if (value == null || value.trim().isEmpty()) {
                throw new IllegalArgumentException(
                        label + " variable code cannot be empty."
                );
            }

            String code = value.trim().toUpperCase(Locale.ROOT);

            if (!result.add(code)) {
                throw new IllegalArgumentException(
                        "Duplicate " + label
                        + " variable code: " + code
                );
            }
        }

        return result;
    }

    private static Map<String, DataProvenance> indexRecords(
            Collection<DataProvenance> provenanceRecords
    ) {
        Map<String, DataProvenance> result = new HashMap<>();

        for (DataProvenance record : provenanceRecords) {
            if (record == null) {
                throw new IllegalArgumentException(
                        "Provenance record cannot be null."
                );
            }

            String code = record.getVariableCode()
                    .trim()
                    .toUpperCase(Locale.ROOT);

            if (result.put(code, record) != null) {
                throw new IllegalArgumentException(
                        "Duplicate provenance record for variable: "
                        + code
                );
            }
        }

        return result;
    }
}
