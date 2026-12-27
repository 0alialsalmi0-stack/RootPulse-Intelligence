package com.rootpulse.intelligence.geo;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.util.ArrayList;
import java.util.List;

/**
 * Capture lineage for individual vertices of a farmer-confirmed plot boundary.
 *
 * This is collection provenance only. It does not certify that the boundary is
 * legally surveyed or field-verified, and a GPS accuracy value is retained only
 * when the Android Location actually declared one.
 */
public final class BoundaryVertexProvenance {
    public static final String MAP_DRAWN = "MAP_DRAWN";
    public static final String MANUAL_COORDINATES = "MANUAL_COORDINATES";
    public static final String GPS_WALK = "GPS_WALK";
    public static final String MAP_DRAGGED = "MAP_DRAGGED";
    public static final String GEOMETRIC_TRANSFORM = "GEOMETRIC_TRANSFORM";
    public static final String APPROXIMATE_SUGGESTION = "APPROXIMATE_SUGGESTION";
    public static final String LEGACY_UNKNOWN = "LEGACY_UNKNOWN";

    private BoundaryVertexProvenance() { }

    public static JsonObject capture(
            String source,
            String method,
            long capturedAtEpochMillis,
            Float gpsAccuracyMeters,
            String previousSource) {
        requireText(source, "source");
        requireText(method, "method");
        if (capturedAtEpochMillis < 0L) {
            throw new IllegalArgumentException("Capture time cannot be negative.");
        }
        if (gpsAccuracyMeters != null
                && (!finite(gpsAccuracyMeters) || gpsAccuracyMeters <= 0.0f)) {
            throw new IllegalArgumentException("GPS accuracy must be a positive finite value.");
        }

        JsonObject result = new JsonObject();
        result.addProperty("source", source);
        result.addProperty("method", method);
        if (capturedAtEpochMillis > 0L) {
            result.addProperty("captured_at_epoch_ms", capturedAtEpochMillis);
        }
        if (gpsAccuracyMeters != null) {
            result.addProperty("gps_accuracy_m", gpsAccuracyMeters.doubleValue());
        } else {
            result.add("gps_accuracy_m", JsonNull.INSTANCE);
        }
        if (previousSource != null && !previousSource.trim().isEmpty()) {
            result.addProperty("previous_source", previousSource);
        }
        return result;
    }

    public static JsonObject legacyUnknown() {
        return capture(LEGACY_UNKNOWN, "NOT_RECORDED", 0L, null, null);
    }

    /**
     * Matches provenance to a normalized vertex list. PlotGeometry.normalize
     * removes adjacent vertices less than one metre apart and a repeated
     * closing vertex; those removed vertices must not shift later provenance.
     */
    public static JsonArray align(
            List<GeoPoint> rawPoints,
            List<JsonObject> rawProvenance,
            List<GeoPoint> normalizedPoints) {
        if (rawPoints == null || rawProvenance == null || normalizedPoints == null
                || rawPoints.size() != rawProvenance.size()) {
            throw new IllegalArgumentException("Boundary points and provenance must have matching lengths.");
        }
        JsonArray aligned = new JsonArray();
        int searchFrom = 0;
        for (int targetIndex = 0; targetIndex < normalizedPoints.size(); targetIndex++) {
            GeoPoint target = normalizedPoints.get(targetIndex);
            int match = -1;
            for (int candidate = searchFrom; candidate < rawPoints.size(); candidate++) {
                GeoPoint raw = rawPoints.get(candidate);
                if (raw != null && raw.distanceToAsDouble(target) < 0.01) {
                    match = candidate;
                    break;
                }
            }
            JsonObject item = match >= 0 && rawProvenance.get(match) != null
                    ? rawProvenance.get(match).deepCopy()
                    : legacyUnknown();
            item.addProperty("vertex_index", targetIndex);
            aligned.add(item);
            if (match >= 0) searchFrom = match + 1;
        }
        return aligned;
    }

    public static List<JsonObject> fromGeoJson(JsonObject geometry, int expectedVertices) {
        if (expectedVertices < 0) {
            throw new IllegalArgumentException("Expected vertex count cannot be negative.");
        }
        try {
            if (geometry != null && geometry.has("rootpulse_provenance")
                    && geometry.get("rootpulse_provenance").isJsonObject()) {
                JsonObject record = geometry.getAsJsonObject("rootpulse_provenance");
                if (record.has("schema_version")
                        && record.get("schema_version").getAsInt() == 1
                        && record.has("vertices")
                        && record.get("vertices").isJsonArray()) {
                    JsonArray values = record.getAsJsonArray("vertices");
                    if (values.size() == expectedVertices) {
                        List<JsonObject> result = new ArrayList<>();
                        for (int i = 0; i < values.size(); i++) {
                            JsonElement element = values.get(i);
                            if (!element.isJsonObject()
                                    || !isValidRecord(element.getAsJsonObject(), i)) {
                                return unknownVertices(expectedVertices);
                            }
                            result.add(element.getAsJsonObject().deepCopy());
                        }
                        return result;
                    }
                }
            }
        } catch (RuntimeException malformedProvenance) {
            // A malformed foreign member must never invalidate otherwise-valid geometry.
        }
        return unknownVertices(expectedVertices);
    }

    public static List<JsonObject> fromJsonArray(String json, int expectedVertices) {
        if (json != null && !json.trim().isEmpty()) {
            try {
                JsonElement parsed = JsonParser.parseString(json);
                if (parsed.isJsonArray()) {
                    JsonArray values = parsed.getAsJsonArray();
                    if (values.size() == expectedVertices) {
                        List<JsonObject> result = new ArrayList<>();
                        boolean valid = true;
                        for (int i = 0; i < values.size(); i++) {
                            JsonElement element = values.get(i);
                            if (!element.isJsonObject()
                                    || !isValidRecord(element.getAsJsonObject(), i)) {
                                valid = false;
                                break;
                            }
                            result.add(element.getAsJsonObject().deepCopy());
                        }
                        if (valid) return result;
                    }
                }
            } catch (RuntimeException ignored) {
                // A malformed saved-state sidecar falls back to honest unknown provenance.
            }
        }
        return unknownVertices(expectedVertices);
    }

    private static boolean isValidRecord(JsonObject item, int expectedIndex) {
        if (item == null || !item.has("source")
                || !item.get("source").isJsonPrimitive()
                || !item.getAsJsonPrimitive("source").isString()
                || item.get("source").getAsString().trim().isEmpty()) {
            return false;
        }
        if (item.has("method") && (!item.get("method").isJsonPrimitive()
                || !item.getAsJsonPrimitive("method").isString()
                || item.get("method").getAsString().trim().isEmpty())) {
            return false;
        }
        if (item.has("captured_at_epoch_ms")) {
            JsonElement time = item.get("captured_at_epoch_ms");
            if (!time.isJsonPrimitive() || !time.getAsJsonPrimitive().isNumber()
                    || time.getAsLong() <= 0L) return false;
        }
        if (item.has("gps_accuracy_m") && !item.get("gps_accuracy_m").isJsonNull()) {
            JsonElement accuracy = item.get("gps_accuracy_m");
            if (!accuracy.isJsonPrimitive() || !accuracy.getAsJsonPrimitive().isNumber()) {
                return false;
            }
            double value = accuracy.getAsDouble();
            if (!finite(value) || value <= 0.0) return false;
        }
        if (item.has("vertex_index")) {
            JsonElement index = item.get("vertex_index");
            if (!index.isJsonPrimitive() || !index.getAsJsonPrimitive().isNumber()
                    || index.getAsInt() != expectedIndex) return false;
        }
        return true;
    }

    public static List<JsonObject> unknownVertices(int count) {
        if (count < 0) throw new IllegalArgumentException("Vertex count cannot be negative.");
        List<JsonObject> result = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            JsonObject item = legacyUnknown();
            item.addProperty("vertex_index", i);
            result.add(item);
        }
        return result;
    }

    public static JsonObject toGeoJsonMember(JsonArray vertices) {
        if (vertices == null) throw new IllegalArgumentException("Vertex provenance is required.");
        JsonObject root = new JsonObject();
        root.addProperty("schema_version", 1);
        root.add("vertices", vertices.deepCopy());
        return root;
    }

    private static void requireText(String value, String label) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException(label + " is required.");
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value) && !Double.isInfinite(value);
    }
}
