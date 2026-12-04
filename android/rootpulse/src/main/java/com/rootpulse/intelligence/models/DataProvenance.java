
package com.rootpulse.intelligence.models;

import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.Locale;
import java.util.TimeZone;

/**
 * Data lineage and provenance metadata for RootPulse.
 *
 * Tracks where each input came from, how it was obtained,
 * its temporal and spatial characteristics, and its quality status.
 *
 * This class stores metadata only. It does not invent,
 * interpolate, or validate the scientific accuracy of measurements.
 */
public final class DataProvenance {

    public enum SourceType {
        SATELLITE,
        OPEN_WEATHER_DATA,
        OPEN_HYDROLOGICAL_DATA,
        PUBLISHED_SCIENTIFIC_REFERENCE,
        FIELD_MEASUREMENT,
        LABORATORY_MEASUREMENT,
        USER_CONFIGURED_CONSTANT,
        MODEL_DERIVED,
        UNKNOWN
    }

    public enum QualityStatus {
        QUALITY_CONTROLLED,
        PRELIMINARY,
        ESTIMATED,
        UNVERIFIED,
        MISSING
    }

    private final String variableCode;
    private final SourceType sourceType;
    private final QualityStatus qualityStatus;

    private final String sourceName;
    private final String sourceReference;
    private final String acquisitionDate;

    private final Double spatialResolutionMeters;
    private final String temporalResolution;
    private final String processingLevel;
    private final String units;
    private final String notes;

    public DataProvenance(
            String variableCode,
            SourceType sourceType,
            QualityStatus qualityStatus,
            String sourceName,
            String sourceReference,
            String acquisitionDate,
            Double spatialResolutionMeters,
            String temporalResolution,
            String processingLevel,
            String units,
            String notes
    ) {
        if (variableCode == null || variableCode.trim().isEmpty()) {
            throw new IllegalArgumentException(
                    "Variable code is required."
            );
        }

        if (sourceType == null || qualityStatus == null) {
            throw new IllegalArgumentException(
                    "Source type and quality status are required."
            );
        }

        String cleanSource = clean(sourceName);
        String cleanReference = clean(sourceReference);
        String cleanDate = clean(acquisitionDate);

        if (sourceType == SourceType.UNKNOWN
                && qualityStatus != QualityStatus.MISSING
                && qualityStatus != QualityStatus.UNVERIFIED) {
            throw new IllegalArgumentException(
                    "Unknown sources cannot be marked as verified."
            );
        }

        if (sourceType != SourceType.UNKNOWN
                && cleanSource.isEmpty()) {
            throw new IllegalArgumentException(
                    "A source name is required."
            );
        }

        if (!cleanDate.isEmpty()) {
            validateDate(cleanDate);
        }

        if (spatialResolutionMeters != null
                && (!finite(spatialResolutionMeters)
                || spatialResolutionMeters <= 0.0)) {
            throw new IllegalArgumentException(
                    "Spatial resolution must be positive."
            );
        }

        if (sourceType == SourceType.SATELLITE
                && spatialResolutionMeters == null) {
            throw new IllegalArgumentException(
                    "Satellite data requires documented spatial resolution."
            );
        }

        if (qualityStatus == QualityStatus.MISSING
                && sourceType != SourceType.UNKNOWN) {
            throw new IllegalArgumentException(
                    "Missing data must use UNKNOWN source type."
            );
        }

        this.variableCode = variableCode.trim();
        this.sourceType = sourceType;
        this.qualityStatus = qualityStatus;
        this.sourceName = cleanSource;
        this.sourceReference = cleanReference;
        this.acquisitionDate = cleanDate;
        this.spatialResolutionMeters = spatialResolutionMeters;
        this.temporalResolution = clean(temporalResolution);
        this.processingLevel = clean(processingLevel);
        this.units = clean(units);
        this.notes = clean(notes);
    }

    public String getVariableCode() {
        return variableCode;
    }

    public SourceType getSourceType() {
        return sourceType;
    }

    public QualityStatus getQualityStatus() {
        return qualityStatus;
    }

    public String getSourceName() {
        return sourceName;
    }

    public String getSourceReference() {
        return sourceReference;
    }

    public String getAcquisitionDate() {
        return acquisitionDate;
    }

    public Double getSpatialResolutionMeters() {
        return spatialResolutionMeters;
    }

    public String getTemporalResolution() {
        return temporalResolution;
    }

    public String getProcessingLevel() {
        return processingLevel;
    }

    public String getUnits() {
        return units;
    }

    public String getNotes() {
        return notes;
    }

    public boolean hasTraceableSource() {
        return sourceType != SourceType.UNKNOWN
                && !sourceName.isEmpty();
    }

    public boolean isQualityControlled() {
        return qualityStatus == QualityStatus.QUALITY_CONTROLLED;
    }

    public boolean isEstimated() {
        return qualityStatus == QualityStatus.ESTIMATED;
    }

    public boolean isMissing() {
        return qualityStatus == QualityStatus.MISSING;
    }

    public boolean isSatelliteData() {
        return sourceType == SourceType.SATELLITE;
    }

    public boolean isPublishedReference() {
        return sourceType
                == SourceType.PUBLISHED_SCIENTIFIC_REFERENCE;
    }

    public boolean isFieldMeasurement() {
        return sourceType == SourceType.FIELD_MEASUREMENT
                || sourceType == SourceType.LABORATORY_MEASUREMENT;
    }

    private static void validateDate(String value) {

        if (value.length() != 10) {
            throw new IllegalArgumentException(
                    "Acquisition date must use ISO format YYYY-MM-DD."
            );
        }

        SimpleDateFormat formatter =
                new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);

        formatter.setLenient(false);
        formatter.setTimeZone(TimeZone.getTimeZone("UTC"));

        ParsePosition position = new ParsePosition(0);

        if (formatter.parse(value, position) == null
                || position.getIndex() != value.length()) {
            throw new IllegalArgumentException(
                    "Acquisition date must use ISO format YYYY-MM-DD."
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
