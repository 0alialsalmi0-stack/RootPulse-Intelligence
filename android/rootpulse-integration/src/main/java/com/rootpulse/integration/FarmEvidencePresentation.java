package com.rootpulse.integration;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;

/** Presentation of collected/assessed evidence without converting it into irrigation instructions. */
public final class FarmEvidencePresentation {
    public enum State { COMPLETED, DEFERRED, PARTIAL, INVALID_RESPONSE }

    private final State state;
    private final String messageArabic;
    private final String assessmentMappingStatus;
    private final String deferredReason;
    private final List<String> sourceSummariesArabic;
    private final int mappedSourceCount;
    private final int retainedUnnormalizedCount;

    private FarmEvidencePresentation(
            State state, String messageArabic, String mappingStatus,
            String reason, List<String> sources, int mapped, int unnormalized) {
        this.state = state;
        this.messageArabic = messageArabic;
        this.assessmentMappingStatus = mappingStatus;
        this.deferredReason = reason;
        this.sourceSummariesArabic = Collections.unmodifiableList(sources);
        this.mappedSourceCount = mapped;
        this.retainedUnnormalizedCount = unnormalized;
    }

    public static FarmEvidencePresentation fromJson(JsonObject response) {
        JsonObject data = unwrap(response);
        if (data == null) return invalid();
        String assessmentStatus = string(data, "assessment_status");
        JsonObject mapping = data.has("assessment_mapping")
                && data.get("assessment_mapping").isJsonObject()
                ? data.getAsJsonObject("assessment_mapping") : null;
        JsonObject collection = data.has("collection")
                && data.get("collection").isJsonObject()
                ? data.getAsJsonObject("collection") : null;
        if (assessmentStatus.isEmpty() || mapping == null || collection == null) {
            return invalid();
        }

        String mappingStatus = string(mapping, "status");
        String reason = string(mapping, "reason");
        int mapped = arraySize(mapping.get("mapped_sources"));
        int unnormalized = arraySize(mapping.get("retained_but_not_normalized"));
        List<String> sources = sourceSummaries(collection.get("sources"));
        if (sources.isEmpty()) return invalid();

        if ("DEFERRED".equals(assessmentStatus) || "DEFERRED".equals(mappingStatus)) {
            return new FarmEvidencePresentation(
                    State.DEFERRED,
                    "تم جمع الأدلة المتاحة، لكن لم يمكن استكمال التقييم العلمي. لا توجد توصية ري تشغيلية.",
                    mappingStatus, reason, sources, mapped, unnormalized);
        }
        if (!"COMPLETED".equals(assessmentStatus)) return invalid();

        boolean unavailable = false;
        boolean partialSpatialSupport = false;
        JsonObject sourceObject = collection.getAsJsonObject("sources");
        for (Map.Entry<String, JsonElement> entry : sourceObject.entrySet()) {
            if (entry.getValue() != null && entry.getValue().isJsonObject()) {
                JsonObject source = entry.getValue().getAsJsonObject();
                String status = string(source, "status");
                if (!"AVAILABLE".equals(status)) unavailable = true;
                JsonObject polygon = source.has("polygon_evidence")
                        && source.get("polygon_evidence").isJsonObject()
                        ? source.getAsJsonObject("polygon_evidence") : null;
                if (polygon != null
                        && "PARTIAL_SPATIAL_SUPPORT".equals(
                                string(polygon, "spatial_support_status"))) {
                    partialSpatialSupport = true;
                }
            }
        }
        State state = unavailable || unnormalized > 0 || partialSpatialSupport
                ? State.PARTIAL : State.COMPLETED;
        String message = state == State.PARTIAL
                ? "اكتمل تقييم الأدلة القابلة للربط، لكن توجد مصادر غير متاحة أو أدلة ذات دعم مكاني جزئي أو منتجات لم تُطبع علميًا."
                : "اكتمل تقييم الأدلة المتاحة. هذا لا يمثل وحده اعتمادًا ميدانيًا أو توصية ري تشغيلية.";
        return new FarmEvidencePresentation(
                state, message, mappingStatus, reason, sources, mapped, unnormalized);
    }

    private static List<String> sourceSummaries(JsonElement element) {
        List<String> result = new ArrayList<>();
        if (!(element instanceof JsonObject)) return result;
        JsonObject sources = (JsonObject) element;
        for (Map.Entry<String, JsonElement> entry : sources.entrySet()) {
            if (entry.getValue() == null || !entry.getValue().isJsonObject()) continue;
            JsonObject source = entry.getValue().getAsJsonObject();
            String status = string(source, "status");
            String sourceId = string(source, "source_id");
            String provider = string(source, "provider");
            if (provider.isEmpty()) provider = entry.getKey();
            String label;
            switch (status) {
                case "AVAILABLE": label = "متاح"; break;
                case "UNAVAILABLE": label = "غير متاح"; break;
                case "PARTIAL": label = "دعم جزئي"; break;
                case "STALE": label = "قديم"; break;
                case "NOT_CONFIGURED": label = "غير مهيأ"; break;
                default: label = status.isEmpty() ? "غير محدد" : status;
            }
            StringBuilder summary = new StringBuilder(provider)
                    .append(": ").append(label);
            appendIfPresent(summary, "source_id", source, "source_id");
            appendIfPresent(summary, "dataset", source, "dataset");
            appendIfPresent(summary, "evidence_class", source, "evidence_class");
            appendIfPresent(summary, "acquired_at", source, "acquired_at");
            appendIfPresent(summary, "spatial_resolution", source, "spatial_resolution");
            appendIfPresent(summary, "temporal_resolution", source, "temporal_resolution");
            appendIfPresent(summary, "units", source, "units");
            appendIfPresent(summary, "coverage", source, "coverage");
            JsonObject scene = source.has("scene_metadata")
                    && source.get("scene_metadata").isJsonObject()
                    ? source.getAsJsonObject("scene_metadata") : null;
            if (scene != null) {
                appendIfPresent(summary, "acquired_at", scene, "acquired_at");
                appendIfPresent(summary, "collection", scene, "collection");
                appendIfPresent(summary, "cloud_cover_percent", scene, "cloud_cover_percent");
            }
            JsonObject polygonEvidence = source.has("polygon_evidence")
                    && source.get("polygon_evidence").isJsonObject()
                    ? source.getAsJsonObject("polygon_evidence") : null;
            if (polygonEvidence != null) {
                summary.append(" | polygon_support: ")
                        .append(string(polygonEvidence, "spatial_support_status"));
                appendIfPresent(summary, "spatial_method", polygonEvidence, "spatial_method");
                appendIfPresent(summary, "cell_centres_in_polygon",
                        polygonEvidence, "expected_cell_centres_in_polygon");
                appendIfPresent(summary, "root_zone_valid_fraction",
                        polygonEvidence, "root_zone_valid_fraction");
                appendIfPresent(summary, "surface_valid_fraction",
                        polygonEvidence, "surface_valid_fraction");
                appendIfPresent(summary, "root_zone_sample_mean_m3_m3",
                        polygonEvidence, "root_zone_mean_m3_m3");
                appendIfPresent(summary, "surface_sample_mean_m3_m3",
                        polygonEvidence, "surface_mean_m3_m3");
                summary.append(" | operational_recommendation_allowed: ");
                if (polygonEvidence.has("operational_recommendation_allowed")
                        && polygonEvidence.get("operational_recommendation_allowed").isJsonPrimitive()) {
                    summary.append(polygonEvidence.get("operational_recommendation_allowed").getAsBoolean());
                } else {
                    summary.append("غير محدد");
                }
                appendIfPresent(summary, "spatial_limitation", polygonEvidence, "limitation");
            }
            result.add(summary.toString());
        }
        return result;
    }

    private static void appendIfPresent(
            StringBuilder target, String label, JsonObject source, String key) {
        if (source == null || !source.has(key) || source.get(key).isJsonNull()) return;
        JsonElement value = source.get(key);
        if (!value.isJsonPrimitive() && !value.isJsonObject()
                && !value.isJsonArray()) return;
        String rendered = value.isJsonPrimitive()
                ? value.getAsString() : value.toString();
        if (rendered == null || rendered.trim().isEmpty()) return;
        target.append(" | ").append(label).append(": ").append(rendered);
    }

    private static JsonObject unwrap(JsonObject response) {
        if (response == null) return null;
        if (response.has("data") && response.get("data").isJsonObject()) {
            return response.getAsJsonObject("data");
        }
        return response;
    }

    private static String string(JsonObject object, String key) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()) return "";
        try { return object.get(key).getAsString(); }
        catch (RuntimeException ignored) { return ""; }
    }

    private static int arraySize(JsonElement element) {
        return element instanceof JsonArray ? ((JsonArray) element).size() : 0;
    }

    private static FarmEvidencePresentation invalid() {
        return new FarmEvidencePresentation(
                State.INVALID_RESPONSE,
                "استجابة أدلة المزرعة غير مكتملة؛ لم يتم إصدار تعليمات تشغيلية.",
                "", "", new ArrayList<>(), 0, 0);
    }

    public State getState() { return state; }
    public String getMessageArabic() { return messageArabic; }
    public String getAssessmentMappingStatus() { return assessmentMappingStatus; }
    public String getDeferredReason() { return deferredReason; }
    public List<String> getSourceSummariesArabic() { return sourceSummariesArabic; }
    public int getMappedSourceCount() { return mappedSourceCount; }
    public int getRetainedUnnormalizedCount() { return retainedUnnormalizedCount; }
}
