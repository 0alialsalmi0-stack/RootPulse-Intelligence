package com.rootpulse.integration;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;

/**
 * Farmer-facing presentation for a persisted, crop-independent evidence snapshot.
 * This is intentionally separate from FarmEvidencePresentation, which represents
 * the later crop-specific assessment contract.
 */
public final class EvidenceSnapshotPresentation {
    public enum State { COMPLETE, PARTIAL, FAILED, SKIPPED, INVALID_RESPONSE }

    private final State state;
    private final String snapshotId;
    private final String assessmentDate;
    private final String errorCode;
    private final String messageArabic;
    private final List<String> sourceSummariesArabic;

    private EvidenceSnapshotPresentation(
            State state, String snapshotId, String assessmentDate,
            String errorCode, String messageArabic, List<String> sources) {
        this.state = state;
        this.snapshotId = snapshotId;
        this.assessmentDate = assessmentDate;
        this.errorCode = errorCode;
        this.messageArabic = messageArabic;
        this.sourceSummariesArabic = Collections.unmodifiableList(sources);
    }

    public static EvidenceSnapshotPresentation fromJson(JsonObject response) {
        if (response == null) return invalid();
        String snapshotId = string(response, "snapshot_id");
        String status = string(response, "status");
        JsonObject sourceStatuses = object(response, "source_statuses");
        if (snapshotId.isEmpty() || sourceStatuses == null) return invalid();
        if (!"POSTGRESQL".equals(string(response, "persistence"))) return invalid();
        JsonElement recommendationFlag = response.get("operational_recommendation_allowed");
        if (recommendationFlag == null || !recommendationFlag.isJsonPrimitive()
                || !recommendationFlag.getAsJsonPrimitive().isBoolean()
                || recommendationFlag.getAsBoolean()) {
            return invalid();
        }

        State state;
        String message;
        switch (status) {
            case "COMPLETE":
                state = State.COMPLETE;
                message = "اكتمل جمع الأدلة المتاحة وحُفظ سجلها لهذه القطعة.";
                break;
            case "PARTIAL":
                state = State.PARTIAL;
                message = "حُفظت مجموعة أدلة جزئية؛ بعض المصادر لم توفر بيانات صالحة أو لم تغطِّ القطعة.";
                break;
            case "FAILED":
                state = State.FAILED;
                message = "لم تتوفر أدلة صالحة في هذه المحاولة. حُفظ سجل المحاولة وحالة المصادر.";
                break;
            case "SKIPPED":
                state = State.SKIPPED;
                message = "تم تجاوز جمع الأدلة في هذه المحاولة.";
                break;
            default:
                return invalid();
        }

        List<String> summaries = new ArrayList<>();
        for (Map.Entry<String, JsonElement> entry : sourceStatuses.entrySet()) {
            JsonElement value = entry.getValue();
            if (value == null || !value.isJsonPrimitive()
                    || !value.getAsJsonPrimitive().isString()) {
                return invalid();
            }
            summaries.add(sourceLabelArabic(entry.getKey()) + ": "
                    + statusArabic(value.getAsString()));
        }
        String errorCode = string(response, "error_code");
        if (!errorCode.matches("[A-Z0-9_]{0,80}")) errorCode = "";
        return new EvidenceSnapshotPresentation(
                state,
                snapshotId,
                string(response, "assessment_date"),
                errorCode,
                message,
                summaries);
    }

    private static String sourceLabelArabic(String key) {
        switch (key) {
            case "weather": return "الطقس";
            case "historical_weather": return "الطقس التاريخي";
            case "chirps": return "الأمطار التاريخية";
            case "sentinel2": return "Sentinel-2";
            case "sentinel1": return "Sentinel-1";
            case "smap": return "SMAP";
            case "wapor": return "WaPOR";
            case "soilgrids": return "SoilGrids";
            case "terrain": return "التضاريس";
            case "copernicus_swi": return "Copernicus SWI";
            case "gpm_imerg": return "GPM IMERG";
            default: return key;
        }
    }

    public static String statusArabic(String status) {
        switch (status) {
            case "AVAILABLE": return "متاح";
            case "PARTIAL": return "متاح جزئياً";
            case "UNAVAILABLE": return "غير متاح";
            case "NO_VALID_DATA": return "لا توجد بيانات صالحة";
            case "NOT_CONFIGURED": return "غير مهيأ";
            case "STALE": return "بيانات قديمة";
            case "FAILED": return "فشل";
            case "COMPLETE": return "مكتمل";
            case "SKIPPED": return "تم التجاوز";
            case "RUNNING": return "قيد التنفيذ";
            case "UNKNOWN": return "غير محدد";
            default: return status == null || status.trim().isEmpty()
                    ? "غير محدد" : status;
        }
    }

    private static JsonObject object(JsonObject parent, String key) {
        if (parent == null || !parent.has(key) || !parent.get(key).isJsonObject()) {
            return null;
        }
        return parent.getAsJsonObject(key);
    }

    private static String string(JsonObject object, String key) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()) return "";
        try {
            return object.get(key).getAsString();
        } catch (RuntimeException ignored) {
            return "";
        }
    }

    private static EvidenceSnapshotPresentation invalid() {
        return new EvidenceSnapshotPresentation(
                State.INVALID_RESPONSE, "", "", "",
                "استجابة جمع الأدلة غير مكتملة؛ لم يتم اعتبارها نتيجة ناجحة.",
                new ArrayList<>());
    }

    public State getState() { return state; }
    public String getSnapshotId() { return snapshotId; }
    public String getAssessmentDate() { return assessmentDate; }
    public String getErrorCode() { return errorCode; }
    public String getMessageArabic() { return messageArabic; }
    public List<String> getSourceSummariesArabic() { return sourceSummariesArabic; }
}
