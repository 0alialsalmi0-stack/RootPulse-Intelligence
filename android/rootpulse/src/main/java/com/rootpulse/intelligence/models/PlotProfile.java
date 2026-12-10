package com.rootpulse.intelligence.models;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;

/**
 * Offline-first field/plot record. Geometry is WGS84 GeoJSON Polygon or
 * MultiPolygon. Soil values entered by a user remain unverified.
 */
public final class PlotProfile {
    private final String plotId;
    private final String farmId;
    private final String name;
    private final String geometryGeoJson;
    private final double areaHectares;
    private final String cropCode;
    private final String cultivar;
    private final String plantingDateIso;
    private final String cropStageCode;
    private final String soilType;
    private final Double fieldCapacity;
    private final Double wiltingPoint;
    private final String soilParameterSource;
    private final String soilParameterQuality;
    private final String irrigationMethod;
    private final Double flowRateM3PerHour;
    private final Double applicationEfficiency;
    private final long createdAtEpochMillis;
    private final long updatedAtEpochMillis;

    public PlotProfile(
            String plotId,
            String farmId,
            String name,
            String geometryGeoJson,
            double areaHectares,
            String cropCode,
            String cultivar,
            String plantingDateIso,
            String cropStageCode,
            String soilType,
            Double fieldCapacity,
            Double wiltingPoint,
            String soilParameterSource,
            String soilParameterQuality,
            String irrigationMethod,
            Double flowRateM3PerHour,
            Double applicationEfficiency,
            long createdAtEpochMillis,
            long updatedAtEpochMillis
    ) {
        requireText(plotId, "Plot ID");
        requireText(farmId, "Farm ID");
        requireText(name, "Plot name");
        requireText(cropCode, "Crop code");
        if (name.trim().length() > 100) {
            throw new IllegalArgumentException("Plot name is too long.");
        }
        if (!finite(areaHectares) || areaHectares <= 0 || areaHectares > 100000) {
            throw new IllegalArgumentException("Plot area must be positive and at most 100000 hectares.");
        }
        validateGeometry(geometryGeoJson);
        validateDate(plantingDateIso);
        validateSoil(fieldCapacity, wiltingPoint, soilParameterSource, soilParameterQuality);
        validateOptionalPositive(flowRateM3PerHour, "Flow rate");
        if (applicationEfficiency != null
                && (!finite(applicationEfficiency)
                || applicationEfficiency <= 0 || applicationEfficiency > 1)) {
            throw new IllegalArgumentException("Application efficiency must be in (0, 1].");
        }
        if (createdAtEpochMillis <= 0 || updatedAtEpochMillis < createdAtEpochMillis) {
            throw new IllegalArgumentException("Plot timestamps are invalid.");
        }

        this.plotId = plotId.trim();
        this.farmId = farmId.trim();
        this.name = name.trim();
        this.geometryGeoJson = geometryGeoJson.trim();
        this.areaHectares = areaHectares;
        this.cropCode = cropCode.trim().toUpperCase(Locale.ROOT);
        this.cultivar = clean(cultivar);
        this.plantingDateIso = clean(plantingDateIso);
        this.cropStageCode = clean(cropStageCode);
        this.soilType = clean(soilType);
        this.fieldCapacity = fieldCapacity;
        this.wiltingPoint = wiltingPoint;
        this.soilParameterSource = clean(soilParameterSource);
        this.soilParameterQuality = clean(soilParameterQuality);
        this.irrigationMethod = clean(irrigationMethod);
        this.flowRateM3PerHour = flowRateM3PerHour;
        this.applicationEfficiency = applicationEfficiency;
        this.createdAtEpochMillis = createdAtEpochMillis;
        this.updatedAtEpochMillis = updatedAtEpochMillis;
    }

    public static PlotProfile create(
            String farmId, String name, String geometryGeoJson,
            double areaHectares, String cropCode, String cultivar,
            String plantingDateIso, String cropStageCode, String soilType,
            Double fieldCapacity, Double wiltingPoint, String soilParameterSource,
            String irrigationMethod, Double flowRateM3PerHour,
            Double applicationEfficiency
    ) {
        long now = System.currentTimeMillis();
        return new PlotProfile(
                UUID.randomUUID().toString(), farmId, name, geometryGeoJson,
                areaHectares, cropCode, cultivar, plantingDateIso, cropStageCode,
                soilType, fieldCapacity, wiltingPoint, soilParameterSource,
                fieldCapacity == null ? "UNKNOWN" : "USER_ENTERED_UNVERIFIED",
                irrigationMethod, flowRateM3PerHour, applicationEfficiency,
                now, now
        );
    }

    private static void validateSoil(
            Double fc, Double wp, String source, String quality
    ) {
        String cleanSource = clean(source);
        String cleanQuality = clean(quality);
        if ((fc == null) != (wp == null)) {
            throw new IllegalArgumentException("FC and WP must both be supplied or both be unknown.");
        }
        if (fc == null) {
            if (!cleanSource.isEmpty() || !"UNKNOWN".equals(cleanQuality)) {
                throw new IllegalArgumentException("Unknown FC/WP must have empty source and UNKNOWN quality.");
            }
            return;
        }
        if (!finite(fc) || !finite(wp) || wp < 0 || fc > 1 || fc <= wp) {
            throw new IllegalArgumentException("Soil water content must satisfy 0 <= WP < FC <= 1.");
        }
        if (cleanSource.isEmpty() || !"USER_ENTERED_UNVERIFIED".equals(cleanQuality)) {
            throw new IllegalArgumentException("User-entered soil values must have a source and remain unverified.");
        }
    }

    private static void validateGeometry(String json) {
        if (json == null || json.trim().isEmpty()) {
            throw new IllegalArgumentException("WGS84 GeoJSON Polygon or MultiPolygon is required.");
        }
        try {
            JsonObject root = JsonParser.parseString(json).getAsJsonObject();
            String type = root.get("type").getAsString();
            JsonArray coordinates = root.getAsJsonArray("coordinates");
            if ("Polygon".equals(type)) {
                validatePolygonCoordinates(coordinates);
            } else if ("MultiPolygon".equals(type)) {
                if (coordinates == null || coordinates.size() == 0) {
                    throw new IllegalArgumentException("MultiPolygon has no polygon coordinates.");
                }
                for (JsonElement polygon : coordinates) {
                    validatePolygonCoordinates(polygon.getAsJsonArray());
                }
            } else {
                throw new IllegalArgumentException("Only Polygon and MultiPolygon geometries are supported.");
            }
        } catch (IllegalArgumentException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new IllegalArgumentException("Malformed GeoJSON geometry.", ex);
        }
    }

    private static void validatePolygonCoordinates(JsonArray rings) {
        if (rings == null || rings.size() == 0) {
            throw new IllegalArgumentException("Polygon must contain an exterior ring.");
        }
        for (JsonElement ringElement : rings) {
            JsonArray ring = ringElement.getAsJsonArray();
            if (ring.size() < 4) {
                throw new IllegalArgumentException("Each polygon ring must contain at least four positions.");
            }
            double firstLon = Double.NaN;
            double firstLat = Double.NaN;
            double lastLon = Double.NaN;
            double lastLat = Double.NaN;
            for (int i = 0; i < ring.size(); i++) {
                JsonArray position = ring.get(i).getAsJsonArray();
                if (position.size() < 2) {
                    throw new IllegalArgumentException("GeoJSON position requires longitude and latitude.");
                }
                double lon = position.get(0).getAsDouble();
                double lat = position.get(1).getAsDouble();
                if (!finite(lon) || !finite(lat) || lon < -180 || lon > 180 || lat < -90 || lat > 90) {
                    throw new IllegalArgumentException("GeoJSON coordinates must be finite WGS84 longitude/latitude.");
                }
                if (i == 0) {
                    firstLon = lon;
                    firstLat = lat;
                }
                lastLon = lon;
                lastLat = lat;
            }
            if (Math.abs(firstLon - lastLon) > 1e-9 || Math.abs(firstLat - lastLat) > 1e-9) {
                throw new IllegalArgumentException("Polygon rings must be closed.");
            }
        }
    }

    private static void validateDate(String value) {
        String clean = clean(value);
        if (clean.isEmpty()) return;
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        format.setLenient(false);
        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(clean, position);
        if (parsed == null || position.getIndex() != clean.length()) {
            throw new IllegalArgumentException("Planting date must use yyyy-MM-dd.");
        }
    }

    private static void validateOptionalPositive(Double value, String label) {
        if (value != null && (!finite(value) || value <= 0 || value > 1000000)) {
            throw new IllegalArgumentException(label + " must be positive when supplied.");
        }
    }

    private static void requireText(String value, String label) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException(label + " is required.");
        }
    }

    private static String clean(String value) { return value == null ? "" : value.trim(); }
    private static boolean finite(double value) { return !Double.isNaN(value) && !Double.isInfinite(value); }

    public String getPlotId() { return plotId; }
    public String getFarmId() { return farmId; }
    public String getName() { return name; }
    public String getGeometryGeoJson() { return geometryGeoJson; }
    public double getAreaHectares() { return areaHectares; }
    public String getCropCode() { return cropCode; }
    public String getCultivar() { return cultivar; }
    public String getPlantingDateIso() { return plantingDateIso; }
    public String getCropStageCode() { return cropStageCode; }
    public String getSoilType() { return soilType; }
    public Double getFieldCapacity() { return fieldCapacity; }
    public Double getWiltingPoint() { return wiltingPoint; }
    public String getSoilParameterSource() { return soilParameterSource; }
    public String getSoilParameterQuality() { return soilParameterQuality; }
    public String getIrrigationMethod() { return irrigationMethod; }
    public Double getFlowRateM3PerHour() { return flowRateM3PerHour; }
    public Double getApplicationEfficiency() { return applicationEfficiency; }
    public long getCreatedAtEpochMillis() { return createdAtEpochMillis; }
    public long getUpdatedAtEpochMillis() { return updatedAtEpochMillis; }
}
