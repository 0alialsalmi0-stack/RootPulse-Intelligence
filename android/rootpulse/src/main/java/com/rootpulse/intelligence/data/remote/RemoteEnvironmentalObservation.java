package com.rootpulse.intelligence.data.remote;

import com.rootpulse.intelligence.models.DataProvenance;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

/**
 * Normalized observation produced by a remote environmental data source.
 *
 * Supports satellite, open weather, hydrological and model-derived data.
 *
 * This class stores observations and provenance only.
 * It does not convert satellite indices into root-zone soil moisture.
 * It does not infer missing values or manufacture local measurements.
 */
public final class RemoteEnvironmentalObservation {

    private static final Pattern VARIABLE_CODE_PATTERN =
            Pattern.compile("[A-Z][A-Z0-9_.-]{1,79}");

    private static final Pattern DATE_PATTERN =
            Pattern.compile("\\d{4}-\\d{2}-\\d{2}");

    public enum MeasurementDomain {
        WEATHER,
        VEGETATION,
        SURFACE_MOISTURE_INDICATOR,
        LAND_SURFACE,
        EVAPOTRANSPIRATION,
        PRECIPITATION,
        TERRAIN,
        SOIL_PROPERTY,
        HYDROLOGY,
        OTHER
    }

    public enum ProcessingStatus {
        RAW_SOURCE_VALUE,
        QUALITY_FILTERED,
        ATMOSPHERICALLY_CORRECTED,
        SPATIALLY_AGGREGATED,
        TEMPORALLY_AGGREGATED,
        MODEL_DERIVED
    }

    public enum QualityFlag {
        CLOUD_CONTAMINATED,
        CLOUD_SHADOW,
        HIGH_AEROSOL,
        SNOW_OR_ICE,
        LOW_SIGNAL,
        INVALID_PIXEL,
        TEMPORAL_GAP,
        SPATIAL_GAP,
        OUTLIER,
        MODEL_ESTIMATE,
        PRELIMINARY_PRODUCT,
        QUALITY_CHECK_PASSED
    }

    private final String observationId;
    private final String areaId;
    private final String variableCode;
    private final MeasurementDomain domain;
    private final double value;
    private final String units;
    private final String observationDate;
    private final String spatialReferenceId;
    private final ProcessingStatus processingStatus;
    private final List<QualityFlag> qualityFlags;
    private final DataProvenance provenance;

    public RemoteEnvironmentalObservation(
            String observationId,
            String areaId,
            String variableCode,
            MeasurementDomain domain,
            double value,
            String units,
            String observationDate,
            String spatialReferenceId,
            ProcessingStatus processingStatus,
            List<QualityFlag> qualityFlags,
            DataProvenance provenance
    ) {
        requireText(observationId, "Observation ID");
        requireText(areaId, "Area ID");
        requireText(variableCode, "Variable code");
        requireText(units, "Units");
        requireText(observationDate, "Observation date");
        requireText(spatialReferenceId, "Spatial reference ID");

        if (!VARIABLE_CODE_PATTERN.matcher(
                variableCode.trim().toUpperCase(Locale.ROOT)
        ).matches()) {
            throw new IllegalArgumentException(
                    "Variable code must use uppercase letters, digits, "
                            + "dots, underscores or hyphens."
            );
        }

        if (!DATE_PATTERN.matcher(observationDate.trim()).matches()) {
            throw new IllegalArgumentException(
                    "Observation date must use YYYY-MM-DD."
            );
        }

        if (!finite(value)) {
            throw new IllegalArgumentException(
                    "Observation value must be finite."
            );
        }

        if (domain == null) {
            throw new IllegalArgumentException(
                    "Measurement domain is required."
            );
        }

        if (processingStatus == null) {
            throw new IllegalArgumentException(
                    "Processing status is required."
            );
        }

        if (provenance == null) {
            throw new IllegalArgumentException(
                    "Data provenance is required."
            );
        }

        if (!variableCode.trim().equalsIgnoreCase(
                provenance.getVariableCode()
        )) {
            throw new IllegalArgumentException(
                    "Observation variable code must match provenance."
            );
        }

        if (!observationDate.trim().equals(
                provenance.getAcquisitionDate()
        )) {
            throw new IllegalArgumentException(
                    "Observation date must match provenance acquisition date."
            );
        }

        validateSourceDomain(provenance, domain);
        validateProcessingStatus(provenance, processingStatus);

        List<QualityFlag> copiedFlags = new ArrayList<>();

        if (qualityFlags != null) {
            for (QualityFlag flag : qualityFlags) {
                if (flag == null) {
                    throw new IllegalArgumentException(
                            "Quality flags cannot contain null."
                    );
                }

                if (!copiedFlags.contains(flag)) {
                    copiedFlags.add(flag);
                }
            }
        }

        if (copiedFlags.contains(QualityFlag.QUALITY_CHECK_PASSED)
                && hasBlockingQualityFlag(copiedFlags)) {
            throw new IllegalArgumentException(
                    "An observation with blocking quality flags "
                            + "cannot be marked as quality-check passed."
            );
        }

        this.observationId = observationId.trim();
        this.areaId = areaId.trim();
        this.variableCode =
                variableCode.trim().toUpperCase(Locale.ROOT);
        this.domain = domain;
        this.value = value;
        this.units = units.trim();
        this.observationDate = observationDate.trim();
        this.spatialReferenceId = spatialReferenceId.trim();
        this.processingStatus = processingStatus;
        this.qualityFlags = Collections.unmodifiableList(copiedFlags);
        this.provenance = provenance;
    }

    private static void validateSourceDomain(
            DataProvenance provenance,
            MeasurementDomain domain
    ) {
        DataProvenance.SourceType source =
                provenance.getSourceType();

        if (source == DataProvenance.SourceType.SATELLITE
                && domain == MeasurementDomain.WEATHER) {
            throw new IllegalArgumentException(
                    "Satellite source cannot be classified as "
                            + "a direct weather observation."
            );
        }

        if (source == DataProvenance.SourceType.OPEN_WEATHER_DATA
                && (domain == MeasurementDomain.VEGETATION
                || domain == MeasurementDomain.TERRAIN)) {
            throw new IllegalArgumentException(
                    "Weather source cannot be classified as "
                            + "vegetation or terrain observation."
            );
        }

        if (source == DataProvenance.SourceType.FIELD_MEASUREMENT
                && provenance.isSatelliteData()) {
            throw new IllegalArgumentException(
                    "Field measurement cannot be satellite data."
            );
        }
    }

    private static void validateProcessingStatus(
            DataProvenance provenance,
            ProcessingStatus status
    ) {
        if (status == ProcessingStatus.MODEL_DERIVED
                && provenance.getSourceType()
                != DataProvenance.SourceType.MODEL_DERIVED) {
            throw new IllegalArgumentException(
                    "MODEL_DERIVED processing requires MODEL_DERIVED provenance."
            );
        }

        if (provenance.getSourceType()
                == DataProvenance.SourceType.MODEL_DERIVED
                && status != ProcessingStatus.MODEL_DERIVED) {
            throw new IllegalArgumentException(
                    "Model-derived provenance requires MODEL_DERIVED status."
            );
        }
    }

    private static boolean hasBlockingQualityFlag(
            List<QualityFlag> flags
    ) {
        for (QualityFlag flag : flags) {
            switch (flag) {
                case CLOUD_CONTAMINATED:
                case CLOUD_SHADOW:
                case HIGH_AEROSOL:
                case SNOW_OR_ICE:
                case LOW_SIGNAL:
                case INVALID_PIXEL:
                case TEMPORAL_GAP:
                case SPATIAL_GAP:
                case OUTLIER:
                    return true;

                default:
                    break;
            }
        }

        return false;
    }

    public boolean isQualityCheckPassed() {
        return qualityFlags.contains(
                QualityFlag.QUALITY_CHECK_PASSED
        ) && !hasBlockingQualityFlag(qualityFlags);
    }

    public boolean isSatelliteObservation() {
        return provenance.isSatelliteData();
    }

    public boolean isWeatherObservation() {
        return provenance.getSourceType()
                == DataProvenance.SourceType.OPEN_WEATHER_DATA;
    }

    public boolean isModelEstimate() {
        return provenance.getSourceType()
                == DataProvenance.SourceType.MODEL_DERIVED
                || provenance.isEstimated()
                || qualityFlags.contains(QualityFlag.MODEL_ESTIMATE);
    }

    public boolean hasTraceableSource() {
        return provenance.hasTraceableSource()
                && !provenance.isMissing();
    }

    public String getObservationId() {
        return observationId;
    }

    public String getAreaId() {
        return areaId;
    }

    public String getVariableCode() {
        return variableCode;
    }

    public MeasurementDomain getDomain() {
        return domain;
    }

    public double getValue() {
        return value;
    }

    public String getUnits() {
        return units;
    }

    public String getObservationDate() {
        return observationDate;
    }

    public String getSpatialReferenceId() {
        return spatialReferenceId;
    }

    public ProcessingStatus getProcessingStatus() {
        return processingStatus;
    }

    public List<QualityFlag> getQualityFlags() {
        return qualityFlags;
    }

    public DataProvenance getProvenance() {
        return provenance;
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

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
