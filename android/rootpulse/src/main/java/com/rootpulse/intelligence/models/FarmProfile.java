package com.rootpulse.intelligence.models;

import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;

/**
 * Offline-first identity and setup data for one agricultural plot/farm.
 *
 * Optional soil and irrigation parameters remain null until supplied.
 * Null is never converted to zero or an estimated default.
 */
public final class FarmProfile {

    public static final String LOCATION_UNKNOWN = "UNKNOWN";
    public static final String LOCATION_MANUAL = "MANUAL";
    public static final String LOCATION_GPS = "GPS";
    public static final String LOCATION_DEVICE = "DEVICE";
    /** Weather anchor derived from the centroid of a farmer-confirmed plot polygon. */
    public static final String LOCATION_BOUNDARY_CENTROID = "BOUNDARY_CENTROID";

    private final String farmId;
    private final String name;
    private final Double latitude;
    private final Double longitude;
    private final Double areaHectares;
    private final String cropCode;
    private final String cultivar;
    private final String plantingDateIso;
    private final String soilType;
    private final Double fieldCapacity;
    private final Double wiltingPoint;
    private final String soilParameterSource;
    private final String soilParameterQuality;
    private final String irrigationMethod;
    private final String waterSource;
    private final Double flowRateM3PerHour;
    private final Double applicationEfficiency;
    private final String locationSource;
    private final long createdAtEpochMillis;

    public FarmProfile(
            String farmId,
            String name,
            Double latitude,
            Double longitude,
            Double areaHectares,
            String cropCode,
            String cultivar,
            String plantingDateIso,
            String soilType,
            Double fieldCapacity,
            Double wiltingPoint,
            String soilParameterSource,
            String soilParameterQuality,
            String irrigationMethod,
            Double flowRateM3PerHour,
            Double applicationEfficiency,
            String locationSource,
            long createdAtEpochMillis
    ) {
        this(farmId, name, latitude, longitude, areaHectares, cropCode, cultivar,
                plantingDateIso, soilType, fieldCapacity, wiltingPoint,
                soilParameterSource, soilParameterQuality, irrigationMethod, "",
                flowRateM3PerHour, applicationEfficiency, locationSource,
                createdAtEpochMillis);
    }

    public FarmProfile(
            String farmId,
            String name,
            Double latitude,
            Double longitude,
            Double areaHectares,
            String cropCode,
            String cultivar,
            String plantingDateIso,
            String soilType,
            Double fieldCapacity,
            Double wiltingPoint,
            String soilParameterSource,
            String soilParameterQuality,
            String irrigationMethod,
            String waterSource,
            Double flowRateM3PerHour,
            Double applicationEfficiency,
            String locationSource,
            long createdAtEpochMillis
    ) {
        requireText(farmId, "Farm ID");
        requireText(name, "Farm name");
        requireText(cropCode, "Crop code");

        if (name.trim().length() > 100) {
            throw new IllegalArgumentException("Farm name is too long.");
        }
        // Farm area is derived from saved plot boundaries where available.
        // It remains unknown until a valid polygon exists; zero is never a proxy.
        if (areaHectares != null && (!finite(areaHectares)
                || areaHectares <= 0.0 || areaHectares > 100000.0)) {
            throw new IllegalArgumentException(
                    "Farm area must be positive and at most 100000 hectares when supplied."
            );
        }

        boolean hasLatitude = latitude != null;
        boolean hasLongitude = longitude != null;
        if (hasLatitude != hasLongitude) {
            throw new IllegalArgumentException(
                    "Latitude and longitude must both be provided or both be unknown."
            );
        }
        if (hasLatitude) {
            if (!finite(latitude) || latitude < -90.0 || latitude > 90.0
                    || !finite(longitude) || longitude < -180.0 || longitude > 180.0) {
                throw new IllegalArgumentException(
                        "Farm coordinates must be valid WGS84 latitude/longitude."
                );
            }
        }

        String cleanLocationSource = clean(locationSource);
        if (!hasLatitude) {
            if (!LOCATION_UNKNOWN.equals(cleanLocationSource)) {
                throw new IllegalArgumentException(
                        "Location source must be UNKNOWN when coordinates are absent."
                );
            }
        } else if (!LOCATION_MANUAL.equals(cleanLocationSource)
                && !LOCATION_GPS.equals(cleanLocationSource)
                && !LOCATION_DEVICE.equals(cleanLocationSource)
                && !LOCATION_BOUNDARY_CENTROID.equals(cleanLocationSource)) {
            throw new IllegalArgumentException(
                    "Coordinates require MANUAL, GPS, or DEVICE location provenance."
            );
        }

        validateSoilWaterContent(fieldCapacity, wiltingPoint);
        String cleanSoilSource = clean(soilParameterSource);
        if (fieldCapacity == null && !cleanSoilSource.isEmpty()) {
            throw new IllegalArgumentException(
                    "Soil parameter source must be empty when FC/WP are unknown."
            );
        }
        if (fieldCapacity != null && cleanSoilSource.isEmpty()) {
            throw new IllegalArgumentException(
                    "A source description is required when FC/WP are entered."
            );
        }
        String cleanSoilQuality = clean(soilParameterQuality);
        String expectedSoilQuality = fieldCapacity == null
                ? "UNKNOWN"
                : "USER_ENTERED_UNVERIFIED";
        if (!expectedSoilQuality.equals(cleanSoilQuality)) {
            throw new IllegalArgumentException(
                    "Soil quality must remain " + expectedSoilQuality
                            + " until a separate verification workflow exists."
            );
        }
        validateOptionalPositive(flowRateM3PerHour, "Flow rate");
        if (applicationEfficiency != null
                && (!finite(applicationEfficiency)
                || applicationEfficiency <= 0.0
                || applicationEfficiency > 1.0)) {
            throw new IllegalArgumentException(
                    "Application efficiency must be in the range (0, 1]."
            );
        }

        String cleanDate = clean(plantingDateIso);
        if (!cleanDate.isEmpty()) {
            validateIsoDate(cleanDate);
        }
        if (createdAtEpochMillis <= 0L) {
            throw new IllegalArgumentException(
                    "Creation timestamp must be positive."
            );
        }

        this.farmId = farmId.trim();
        this.name = name.trim();
        this.latitude = latitude;
        this.longitude = longitude;
        this.areaHectares = areaHectares;
        this.cropCode = cropCode.trim().toUpperCase(Locale.ROOT);
        this.cultivar = clean(cultivar);
        this.plantingDateIso = cleanDate;
        this.soilType = clean(soilType);
        this.fieldCapacity = fieldCapacity;
        this.wiltingPoint = wiltingPoint;
        this.soilParameterSource = cleanSoilSource;
        this.soilParameterQuality = cleanSoilQuality;
        this.irrigationMethod = clean(irrigationMethod);
        this.waterSource = clean(waterSource);
        this.flowRateM3PerHour = flowRateM3PerHour;
        this.applicationEfficiency = applicationEfficiency;
        this.locationSource = cleanLocationSource;
        this.createdAtEpochMillis = createdAtEpochMillis;
    }

    public static FarmProfile create(
            String name,
            Double latitude,
            Double longitude,
            Double areaHectares,
            String cropCode,
            String cultivar,
            String plantingDateIso,
            String soilType,
            Double fieldCapacity,
            Double wiltingPoint,
            String soilParameterSource,
            String irrigationMethod,
            Double flowRateM3PerHour,
            Double applicationEfficiency,
            String locationSource
    ) {
        return create(name, latitude, longitude, areaHectares, cropCode, cultivar,
                plantingDateIso, soilType, fieldCapacity, wiltingPoint,
                soilParameterSource, irrigationMethod, "", flowRateM3PerHour,
                applicationEfficiency, locationSource);
    }

    public static FarmProfile create(
            String name,
            Double latitude,
            Double longitude,
            Double areaHectares,
            String cropCode,
            String cultivar,
            String plantingDateIso,
            String soilType,
            Double fieldCapacity,
            Double wiltingPoint,
            String soilParameterSource,
            String irrigationMethod,
            String waterSource,
            Double flowRateM3PerHour,
            Double applicationEfficiency,
            String locationSource
    ) {
        return new FarmProfile(
                UUID.randomUUID().toString(),
                name,
                latitude,
                longitude,
                areaHectares,
                cropCode,
                cultivar,
                plantingDateIso,
                soilType,
                fieldCapacity,
                wiltingPoint,
                soilParameterSource,
                fieldCapacity == null
                        ? "UNKNOWN"
                        : "USER_ENTERED_UNVERIFIED",
                irrigationMethod,
                waterSource,
                flowRateM3PerHour,
                applicationEfficiency,
                locationSource,
                System.currentTimeMillis()
        );
    }

    private static void validateSoilWaterContent(
            Double fieldCapacity,
            Double wiltingPoint
    ) {
        if ((fieldCapacity == null) != (wiltingPoint == null)) {
            throw new IllegalArgumentException(
                    "Field capacity and wilting point must both be provided or both be unknown."
            );
        }
        if (fieldCapacity == null) {
            return;
        }
        if (!finite(fieldCapacity) || !finite(wiltingPoint)
                || wiltingPoint < 0.0
                || fieldCapacity > 1.0
                || fieldCapacity <= wiltingPoint) {
            throw new IllegalArgumentException(
                    "Soil water contents must satisfy 0 <= WP < FC <= 1."
            );
        }
    }

    private static void validateOptionalPositive(
            Double value,
            String label
    ) {
        if (value != null && (!finite(value) || value <= 0.0 || value > 1000000.0)) {
            throw new IllegalArgumentException(
                    label + " must be positive when supplied."
            );
        }
    }

    private static void validateIsoDate(String value) {
        SimpleDateFormat format = new SimpleDateFormat(
                "yyyy-MM-dd",
                Locale.ROOT
        );
        format.setLenient(false);
        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(value, position);
        if (parsed == null || position.getIndex() != value.length()) {
            throw new IllegalArgumentException(
                    "Planting date must use ISO format yyyy-MM-dd."
            );
        }
    }

    private static void requireText(String value, String label) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException(label + " is required.");
        }
    }

    private static String clean(String value) {
        return value == null ? "" : value.trim();
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value) && !Double.isInfinite(value);
    }

    /**
     * Returns a copy with a new geographic anchor while preserving all farm metadata.
     * This is used when the farmer saves the first verified parcel boundary.
     */
    public FarmProfile withLocation(Double newLatitude, Double newLongitude, String source) {
        return new FarmProfile(
                farmId, name, newLatitude, newLongitude, areaHectares, cropCode,
                cultivar, plantingDateIso, soilType, fieldCapacity, wiltingPoint,
                soilParameterSource, soilParameterQuality, irrigationMethod,
                waterSource, flowRateM3PerHour, applicationEfficiency, source,
                createdAtEpochMillis
        );
    }

    public String getFarmId() { return farmId; }
    public String getName() { return name; }
    public Double getLatitude() { return latitude; }
    public Double getLongitude() { return longitude; }
    public Double getAreaHectares() { return areaHectares; }
    public String getCropCode() { return cropCode; }
    public String getCultivar() { return cultivar; }
    public String getPlantingDateIso() { return plantingDateIso; }
    public String getSoilType() { return soilType; }
    public Double getFieldCapacity() { return fieldCapacity; }
    public Double getWiltingPoint() { return wiltingPoint; }
    public String getSoilParameterSource() { return soilParameterSource; }
    public String getSoilParameterQuality() { return soilParameterQuality; }
    public String getIrrigationMethod() { return irrigationMethod; }
    public String getWaterSource() { return waterSource; }
    public Double getFlowRateM3PerHour() { return flowRateM3PerHour; }
    public Double getApplicationEfficiency() { return applicationEfficiency; }
    public String getLocationSource() { return locationSource; }
    public long getCreatedAtEpochMillis() { return createdAtEpochMillis; }
}
