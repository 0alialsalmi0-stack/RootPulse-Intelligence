
package com.rootpulse.intelligence.models;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Scientific crop profile for RootPulse Intelligence.
 *
 * Stores crop-specific parameters separately from calculation engines.
 *
 * All coefficients and durations must be explicitly supplied.
 * No crop constants are invented or silently defaulted.
 *
 * Units:
 * Kc: dimensionless
 * Root depth: meters
 * Depletion fraction p: dimensionless
 * Growth stage duration: days
 */
public final class CropProfile {

    public enum GrowthStage {
        INITIAL,
        DEVELOPMENT,
        MID_SEASON,
        LATE_SEASON
    }

    public enum CropCategory {
        FIELD_CROP,
        VEGETABLE,
        FRUIT_TREE,
        DATE_PALM,
        FORAGE,
        OTHER
    }

    private final String cropCode;
    private final String cropName;
    private final CropCategory category;
    private final String cultivar;

    private final double kcInitial;
    private final double kcMid;
    private final double kcEnd;

    private final int initialDays;
    private final int developmentDays;
    private final int midSeasonDays;
    private final int lateSeasonDays;

    private final double rootDepthMeters;
    private final double depletionFraction;

    private final Map<String, DataProvenance> provenance;
    private final String agronomicNotes;

    public CropProfile(
            String cropCode,
            String cropName,
            CropCategory category,
            String cultivar,
            double kcInitial,
            double kcMid,
            double kcEnd,
            int initialDays,
            int developmentDays,
            int midSeasonDays,
            int lateSeasonDays,
            double rootDepthMeters,
            double depletionFraction,
            List<DataProvenance> provenanceRecords,
            String agronomicNotes
    ) {
        requireText(cropCode, "Crop code");
        requireText(cropName, "Crop name");

        if (category == null) {
            throw new IllegalArgumentException(
                    "Crop category is required."
            );
        }

        validateKc(kcInitial, "Initial Kc");
        validateKc(kcMid, "Mid-season Kc");
        validateKc(kcEnd, "End-season Kc");

        validateDuration(initialDays, "Initial stage");
        validateDuration(developmentDays, "Development stage");
        validateDuration(midSeasonDays, "Mid-season");
        validateDuration(lateSeasonDays, "Late-season");

        long totalDays = (long) initialDays
                + developmentDays
                + midSeasonDays
                + lateSeasonDays;

        if (totalDays > 2000L) {
            throw new IllegalArgumentException(
                    "Total crop season exceeds supported limits."
            );
        }

        if (!finite(rootDepthMeters)
                || rootDepthMeters <= 0.0
                || rootDepthMeters > 10.0) {
            throw new IllegalArgumentException(
                    "Root depth must be greater than 0 and at most 10 meters."
            );
        }

        if (!finite(depletionFraction)
                || depletionFraction <= 0.0
                || depletionFraction > 1.0) {
            throw new IllegalArgumentException(
                    "Depletion fraction must be greater than 0 and at most 1."
            );
        }

        Map<String, DataProvenance> indexed =
                indexProvenance(provenanceRecords);

        String prefix = "CROP."
                + cropCode.trim().toUpperCase()
                + ".";

        requireProvenance(
                indexed,
                prefix + "KC_INITIAL"
        );

        requireProvenance(
                indexed,
                prefix + "KC_MID"
        );

        requireProvenance(
                indexed,
                prefix + "KC_END"
        );

        requireProvenance(
                indexed,
                prefix + "INITIAL_DAYS"
        );

        requireProvenance(
                indexed,
                prefix + "DEVELOPMENT_DAYS"
        );

        requireProvenance(
                indexed,
                prefix + "MID_SEASON_DAYS"
        );

        requireProvenance(
                indexed,
                prefix + "LATE_SEASON_DAYS"
        );

        requireProvenance(
                indexed,
                prefix + "ROOT_DEPTH"
        );

        requireProvenance(
                indexed,
                prefix + "DEPLETION_FRACTION"
        );

        this.cropCode = cropCode.trim().toUpperCase();
        this.cropName = cropName.trim();
        this.category = category;
        this.cultivar = clean(cultivar);

        this.kcInitial = kcInitial;
        this.kcMid = kcMid;
        this.kcEnd = kcEnd;

        this.initialDays = initialDays;
        this.developmentDays = developmentDays;
        this.midSeasonDays = midSeasonDays;
        this.lateSeasonDays = lateSeasonDays;

        this.rootDepthMeters = rootDepthMeters;
        this.depletionFraction = depletionFraction;

        this.provenance = Collections.unmodifiableMap(
                new HashMap<>(indexed)
        );

        this.agronomicNotes = clean(agronomicNotes);
    }

    public String getCropCode() {
        return cropCode;
    }

    public String getCropName() {
        return cropName;
    }

    public CropCategory getCategory() {
        return category;
    }

    public String getCultivar() {
        return cultivar;
    }

    public double getKcInitial() {
        return kcInitial;
    }

    public double getKcMid() {
        return kcMid;
    }

    public double getKcEnd() {
        return kcEnd;
    }

    public int getInitialDays() {
        return initialDays;
    }

    public int getDevelopmentDays() {
        return developmentDays;
    }

    public int getMidSeasonDays() {
        return midSeasonDays;
    }

    public int getLateSeasonDays() {
        return lateSeasonDays;
    }

    public int getTotalSeasonDays() {
        return initialDays
                + developmentDays
                + midSeasonDays
                + lateSeasonDays;
    }

    public double getRootDepthMeters() {
        return rootDepthMeters;
    }

    public double getDepletionFraction() {
        return depletionFraction;
    }

    public String getAgronomicNotes() {
        return agronomicNotes;
    }

    public Map<String, DataProvenance> getProvenance() {
        return provenance;
    }

    public DataProvenance getParameterProvenance(
            String variableCode
    ) {
        if (variableCode == null) {
            return null;
        }

        return provenance.get(
                variableCode.trim().toUpperCase()
        );
    }

    public List<DataProvenance> getAllProvenanceRecords() {
        return Collections.unmodifiableList(
                new ArrayList<>(provenance.values())
        );
    }

    /**
     * Returns whether every required crop parameter has a traceable
     * and quality-controlled source.
     *
     * This does not establish that the parameter is locally calibrated.
     */
    public boolean hasFullyControlledParameters() {
        for (DataProvenance record : provenance.values()) {
            if (record.getQualityStatus()
                    != DataProvenance.QualityStatus.QUALITY_CONTROLLED
                    || !record.hasTraceableSource()) {
                return false;
            }
        }

        return true;
    }

    /**
     * Returns true when at least one required parameter is estimated
     * or unverified.
     */
    public boolean hasWeakParameterEvidence() {
        for (DataProvenance record : provenance.values()) {
            DataProvenance.QualityStatus quality =
                    record.getQualityStatus();

            if (quality == DataProvenance.QualityStatus.ESTIMATED
                    || quality == DataProvenance.QualityStatus.UNVERIFIED
                    || quality == DataProvenance.QualityStatus.MISSING) {
                return true;
            }
        }

        return false;
    }

    private static Map<String, DataProvenance> indexProvenance(
            List<DataProvenance> records
    ) {
        if (records == null) {
            throw new IllegalArgumentException(
                    "Crop parameter provenance records are required."
            );
        }

        Map<String, DataProvenance> result = new HashMap<>();

        for (DataProvenance record : records) {
            if (record == null) {
                throw new IllegalArgumentException(
                        "Crop provenance record cannot be null."
                );
            }

            String code = record.getVariableCode()
                    .trim()
                    .toUpperCase();

            if (result.put(code, record) != null) {
                throw new IllegalArgumentException(
                        "Duplicate crop parameter provenance: " + code
                );
            }
        }

        return result;
    }

    private static void requireProvenance(
            Map<String, DataProvenance> records,
            String variableCode
    ) {
        DataProvenance record = records.get(variableCode);

        if (record == null) {
            throw new IllegalArgumentException(
                    "Missing scientific provenance for parameter: "
                    + variableCode
            );
        }

        if (!record.hasTraceableSource()
                || record.isMissing()) {
            throw new IllegalArgumentException(
                    "Crop parameter must have a traceable source: "
                    + variableCode
            );
        }
    }

    private static void validateKc(
            double value,
            String label
    ) {
        if (!finite(value) || value < 0.0 || value > 2.5) {
            throw new IllegalArgumentException(
                    label + " must be between 0 and 2.5."
            );
        }
    }

    private static void validateDuration(
            int days,
            String label
    ) {
        if (days <= 0) {
            throw new IllegalArgumentException(
                    label + " duration must be positive."
            );
        }
    }

    private static void requireText(
            String value,
            String label
    ) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException(
                    label + " is required."
            );
        }
    }

    private static String clean(String value) {
        return value == null ? "" : value.trim();
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
