
package com.rootpulse.intelligence.models;

/**
 * Soil hydraulic and physical properties for one agricultural plot.
 *
 * Water content: m3/m3
 * Infiltration: mm/hour
 * Bulk density: g/cm3
 *
 * No default or assumed soil values are used.
 */
public final class SoilProfile {

    public enum SoilType {
        SAND,
        LOAMY_SAND,
        SANDY_LOAM,
        LOAM,
        SILT_LOAM,
        SILT,
        SILTY_CLAY_LOAM,
        CLAY_LOAM,
        SANDY_CLAY,
        SILTY_CLAY,
        CLAY,
        OTHER,
        UNKNOWN
    }

    public enum ParameterQuality {
        USER_ENTERED_UNVERIFIED,
        FIELD_MEASURED,
        LABORATORY_MEASURED,
        PUBLISHED_REFERENCE,
        ENGINEERING_ESTIMATE,
        UNKNOWN
    }

    private final String plotId;
    private final SoilType soilType;

    private final Double fieldCapacity;
    private final Double wiltingPoint;
    private final Double infiltrationRateMmPerHour;
    private final Double bulkDensityGPerCm3;

    private final ParameterQuality fieldCapacityQuality;
    private final ParameterQuality wiltingPointQuality;
    private final ParameterQuality infiltrationQuality;
    private final ParameterQuality bulkDensityQuality;

    private final String parameterSource;
    private final String notes;

    public SoilProfile(
            String plotId,
            SoilType soilType,
            Double fieldCapacity,
            Double wiltingPoint,
            Double infiltrationRateMmPerHour,
            Double bulkDensityGPerCm3,
            ParameterQuality fieldCapacityQuality,
            ParameterQuality wiltingPointQuality,
            ParameterQuality infiltrationQuality,
            ParameterQuality bulkDensityQuality,
            String parameterSource,
            String notes
    ) {
        if (plotId == null || plotId.trim().isEmpty()) {
            throw new IllegalArgumentException("Plot ID is required.");
        }

        if (soilType == null) {
            throw new IllegalArgumentException("Soil type is required.");
        }

        requireQuality(fieldCapacityQuality, "Field capacity quality");
        requireQuality(wiltingPointQuality, "Wilting point quality");
        requireQuality(infiltrationQuality, "Infiltration quality");
        requireQuality(bulkDensityQuality, "Bulk density quality");

        validateWaterContent(
                fieldCapacity,
                fieldCapacityQuality,
                "Field capacity"
        );

        validateWaterContent(
                wiltingPoint,
                wiltingPointQuality,
                "Wilting point"
        );

        validateOptionalPositive(
                infiltrationRateMmPerHour,
                infiltrationQuality,
                "Infiltration rate"
        );

        validateOptionalRange(
                bulkDensityGPerCm3,
                0.1,
                3.0,
                bulkDensityQuality,
                "Bulk density"
        );

        if ((fieldCapacity == null) != (wiltingPoint == null)) {
            throw new IllegalArgumentException(
                    "Field capacity and wilting point must both be provided or both be unknown."
            );
        }

        if (fieldCapacity != null && fieldCapacity <= wiltingPoint) {
            throw new IllegalArgumentException(
                    "Field capacity must exceed wilting point."
            );
        }

        String cleanSource = parameterSource == null
                ? ""
                : parameterSource.trim();

        if (hasAnyKnownParameter(
                fieldCapacity,
                wiltingPoint,
                infiltrationRateMmPerHour,
                bulkDensityGPerCm3
        ) && cleanSource.isEmpty()) {
            throw new IllegalArgumentException(
                    "A source is required when parameter values are supplied."
            );
        }

        this.plotId = plotId.trim();
        this.soilType = soilType;
        this.fieldCapacity = fieldCapacity;
        this.wiltingPoint = wiltingPoint;
        this.infiltrationRateMmPerHour = infiltrationRateMmPerHour;
        this.bulkDensityGPerCm3 = bulkDensityGPerCm3;

        this.fieldCapacityQuality = fieldCapacityQuality;
        this.wiltingPointQuality = wiltingPointQuality;
        this.infiltrationQuality = infiltrationQuality;
        this.bulkDensityQuality = bulkDensityQuality;

        this.parameterSource = cleanSource;
        this.notes = notes == null ? "" : notes.trim();
    }

    public String getPlotId() {
        return plotId;
    }

    public SoilType getSoilType() {
        return soilType;
    }

    public Double getFieldCapacity() {
        return fieldCapacity;
    }

    public Double getWiltingPoint() {
        return wiltingPoint;
    }

    public Double getInfiltrationRateMmPerHour() {
        return infiltrationRateMmPerHour;
    }

    public Double getBulkDensityGPerCm3() {
        return bulkDensityGPerCm3;
    }

    public ParameterQuality getFieldCapacityQuality() {
        return fieldCapacityQuality;
    }

    public ParameterQuality getWiltingPointQuality() {
        return wiltingPointQuality;
    }

    public ParameterQuality getInfiltrationQuality() {
        return infiltrationQuality;
    }

    public ParameterQuality getBulkDensityQuality() {
        return bulkDensityQuality;
    }

    public String getParameterSource() {
        return parameterSource;
    }

    public String getNotes() {
        return notes;
    }

    /**
     * Available water capacity in m3/m3.
     * Returns null when the required values are unknown.
     */
    public Double getAvailableWaterCapacity() {
        if (fieldCapacity == null || wiltingPoint == null) {
            return null;
        }

        return fieldCapacity - wiltingPoint;
    }

    public boolean hasKnownWaterRetention() {
        return fieldCapacity != null
                && wiltingPoint != null
                && fieldCapacityQuality != ParameterQuality.UNKNOWN
                && wiltingPointQuality != ParameterQuality.UNKNOWN;
    }

    public boolean hasKnownInfiltrationRate() {
        return infiltrationRateMmPerHour != null
                && infiltrationQuality != ParameterQuality.UNKNOWN;
    }

    public boolean hasKnownBulkDensity() {
        return bulkDensityGPerCm3 != null
                && bulkDensityQuality != ParameterQuality.UNKNOWN;
    }

    private static void requireQuality(
            ParameterQuality quality,
            String label
    ) {
        if (quality == null) {
            throw new IllegalArgumentException(label + " is required.");
        }
    }

    private static void validateWaterContent(
            Double value,
            ParameterQuality quality,
            String label
    ) {
        if (value == null) {
            if (quality != ParameterQuality.UNKNOWN) {
                throw new IllegalArgumentException(
                        label + " is missing but its quality is not UNKNOWN."
                );
            }
            return;
        }

        if (!finite(value)
                || value < 0.0
                || value > 1.0
                || quality == ParameterQuality.UNKNOWN) {
            throw new IllegalArgumentException(
                    label + " must be between 0 and 1 with known quality."
            );
        }
    }

    private static void validateOptionalPositive(
            Double value,
            ParameterQuality quality,
            String label
    ) {
        if (value == null) {
            if (quality != ParameterQuality.UNKNOWN) {
                throw new IllegalArgumentException(
                        label + " is missing but its quality is not UNKNOWN."
                );
            }
            return;
        }

        if (!finite(value)
                || value <= 0.0
                || quality == ParameterQuality.UNKNOWN) {
            throw new IllegalArgumentException(
                    label + " must be positive with known quality."
            );
        }
    }

    private static void validateOptionalRange(
            Double value,
            double minimum,
            double maximum,
            ParameterQuality quality,
            String label
    ) {
        if (value == null) {
            if (quality != ParameterQuality.UNKNOWN) {
                throw new IllegalArgumentException(
                        label + " is missing but its quality is not UNKNOWN."
                );
            }
            return;
        }

        if (!finite(value)
                || value < minimum
                || value > maximum
                || quality == ParameterQuality.UNKNOWN) {
            throw new IllegalArgumentException(
                    label + " is outside the accepted range."
            );
        }
    }

    private static boolean hasAnyKnownParameter(
            Double fieldCapacity,
            Double wiltingPoint,
            Double infiltrationRate,
            Double bulkDensity
    ) {
        return fieldCapacity != null
                || wiltingPoint != null
                || infiltrationRate != null
                || bulkDensity != null;
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
