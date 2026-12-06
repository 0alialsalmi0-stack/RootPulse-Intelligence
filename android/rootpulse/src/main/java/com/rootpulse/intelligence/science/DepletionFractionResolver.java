package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.CropReferenceRecord;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.ReferenceParameter;

/**
 * Resolves the FAO reference depletion fraction for actual ETc.
 * The catalog value is p at ETc approximately 5 mm/day, not a fixed p.
 */
public final class DepletionFractionResolver {

    private DepletionFractionResolver() {
    }

    public static ResolvedDepletionFraction resolve(
            CropReferenceRecord crop,
            double actualEtcMmPerDay,
            Double selectedReferenceP
    ) {
        if (crop == null) {
            throw new IllegalArgumentException("Crop reference is required.");
        }
        if (!Double.isFinite(actualEtcMmPerDay)
                || actualEtcMmPerDay < 0.0) {
            throw new IllegalArgumentException(
                    "Actual ETc must be a finite non-negative value in mm/day."
            );
        }

        ReferenceParameter parameter =
                crop.getDepletionFractionAtEtc5();

        if (parameter == null) {
            throw new IllegalArgumentException(
                    "Reference depletion fraction p is not available for this crop."
            );
        }

        final double referenceP;
        if (parameter.hasSingleValue()) {
            referenceP = parameter.getValue();
            if (selectedReferenceP != null
                    && Math.abs(selectedReferenceP - referenceP) > 1e-9) {
                throw new IllegalArgumentException(
                        "Published p reference cannot be overridden."
                );
            }
        } else {
            if (selectedReferenceP == null
                    || !Double.isFinite(selectedReferenceP)) {
                throw new IllegalArgumentException(
                        "A range or conditional p value requires explicit selection."
                );
            }
            if (parameter.getRange() != null) {
                if (selectedReferenceP < parameter.getRange().getMinimum()
                        || selectedReferenceP > parameter.getRange().getMaximum()) {
                    throw new IllegalArgumentException(
                            "Selected p is outside the published range."
                    );
                }
            } else if (parameter.getValues() != null
                    && !parameter.getValues().contains(selectedReferenceP)) {
                throw new IllegalArgumentException(
                        "Selected p is not a published alternative."
                );
            }
            referenceP = selectedReferenceP;
        }

        if (referenceP < 0.1 || referenceP > 0.8) {
            throw new IllegalArgumentException(
                    "Reference p must be within FAO limits 0.1–0.8."
            );
        }

        double unboundedP = referenceP
                + 0.04 * (5.0 - actualEtcMmPerDay);
        double adjustedP = Math.max(0.1, Math.min(0.8, unboundedP));

        return new ResolvedDepletionFraction(
                crop.getCode(),
                referenceP,
                actualEtcMmPerDay,
                unboundedP,
                adjustedP,
                adjustedP != unboundedP
        );
    }

    public static final class ResolvedDepletionFraction {
        private final String cropCode;
        private final double referencePAtEtc5;
        private final double actualEtcMmPerDay;
        private final double unboundedP;
        private final double adjustedP;
        private final boolean wasClamped;

        private ResolvedDepletionFraction(
                String cropCode,
                double referencePAtEtc5,
                double actualEtcMmPerDay,
                double unboundedP,
                double adjustedP,
                boolean wasClamped
        ) {
            this.cropCode = cropCode;
            this.referencePAtEtc5 = referencePAtEtc5;
            this.actualEtcMmPerDay = actualEtcMmPerDay;
            this.unboundedP = unboundedP;
            this.adjustedP = adjustedP;
            this.wasClamped = wasClamped;
        }

        public String getCropCode() { return cropCode; }
        public double getReferencePAtEtc5() { return referencePAtEtc5; }
        public double getActualEtcMmPerDay() { return actualEtcMmPerDay; }
        public double getUnboundedP() { return unboundedP; }
        public double getAdjustedP() { return adjustedP; }
        public boolean wasClamped() { return wasClamped; }
    }
}
