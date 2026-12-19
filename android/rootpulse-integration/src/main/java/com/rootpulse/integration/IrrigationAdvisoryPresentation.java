package com.rootpulse.integration;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Fail-closed presentation model for the daily irrigation advisory response.
 * Quantities are exposed only for an explicitly released IRRIGATION_REQUIRED result.
 */
public final class IrrigationAdvisoryPresentation {
    public enum Status {
        IRRIGATION_REQUIRED,
        NO_IRRIGATION_REQUIRED,
        BLOCKED_BY_EVIDENCE,
        NOT_ASSESSED,
        INVALID_RESPONSE
    }

    private final Status status;
    private final String statusArabic;
    private final String instructionArabic;
    private final List<String> blockingReasonsArabic;
    private final Double grossDepthMm;
    private final Double grossVolumeM3;
    private final Double runtimeHours;

    private IrrigationAdvisoryPresentation(
            Status status, String statusArabic, String instructionArabic,
            List<String> reasons, Double depth, Double volume, Double runtime) {
        this.status = status;
        this.statusArabic = statusArabic;
        this.instructionArabic = instructionArabic;
        this.blockingReasonsArabic = Collections.unmodifiableList(reasons);
        this.grossDepthMm = depth;
        this.grossVolumeM3 = volume;
        this.runtimeHours = runtime;
    }

    public static IrrigationAdvisoryPresentation fromJson(JsonObject response) {
        if (response == null) return invalid();
        JsonObject data = response.has("data") && response.get("data").isJsonObject()
                ? response.getAsJsonObject("data") : response;
        String rawStatus = string(data, "recommendation_status");
        boolean allowed = bool(data, "operational_recommendation_allowed");
        boolean released = bool(data, "quantitative_irrigation_outputs_released");
        String label = string(data, "recommendation_status_ar");
        String instruction = string(data, "instruction");
        List<String> reasons = strings(data.get("blocking_reasons_ar"));

        if ("BLOCKED_BY_EVIDENCE".equals(rawStatus) || !allowed || !released) {
            if (reasons.isEmpty()) reasons.add("الأدلة غير كافية لاعتماد تعليمات ري تشغيلية.");
            return new IrrigationAdvisoryPresentation(
                    "BLOCKED_BY_EVIDENCE".equals(rawStatus)
                            ? Status.BLOCKED_BY_EVIDENCE : Status.NOT_ASSESSED,
                    label.isEmpty() ? "لا يمكن اعتماد توصية الري" : label,
                    "", reasons, null, null, null);
        }

        if ("NO_IRRIGATION_REQUIRED".equals(rawStatus)) {
            return new IrrigationAdvisoryPresentation(
                    Status.NO_IRRIGATION_REQUIRED,
                    label.isEmpty() ? "لا يلزم بدء الري اليوم" : label,
                    instruction, new ArrayList<>(), null, null, null);
        }

        if (!"IRRIGATION_REQUIRED".equals(rawStatus)) return invalid();

        JsonObject irrigation = data.has("irrigation") && data.get("irrigation").isJsonObject()
                ? data.getAsJsonObject("irrigation") : null;
        if (irrigation == null) return invalid();
        Double depth = finiteNonNegative(irrigation, "gross_application_depth_mm");
        Double volume = finiteNonNegative(irrigation, "gross_volume_m3");
        if (depth == null || volume == null) return invalid();

        Double runtime = null;
        if (bool(irrigation, "runtime_available")) {
            runtime = finiteNonNegative(irrigation, "runtime_hours");
            if (runtime == null) return invalid();
        }
        return new IrrigationAdvisoryPresentation(
                Status.IRRIGATION_REQUIRED,
                label.isEmpty() ? "الري مطلوب" : label,
                instruction, new ArrayList<>(), depth, volume, runtime);
    }

    private static IrrigationAdvisoryPresentation invalid() {
        return new IrrigationAdvisoryPresentation(
                Status.INVALID_RESPONSE,
                "تعذر التحقق من استجابة الري",
                "لم يتم عرض أي تعليمات أو كميات بسبب عدم اتساق الاستجابة.",
                Collections.singletonList("استجابة المحرك غير مكتملة أو غير متسقة."),
                null, null, null);
    }

    private static String string(JsonObject object, String key) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()) return "";
        try { return object.get(key).getAsString(); }
        catch (RuntimeException ignored) { return ""; }
    }

    private static boolean bool(JsonObject object, String key) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()) return false;
        try { return object.get(key).getAsBoolean(); }
        catch (RuntimeException ignored) { return false; }
    }

    private static Double finiteNonNegative(JsonObject object, String key) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()) return null;
        try {
            double value = object.get(key).getAsDouble();
            return Double.isFinite(value) && value >= 0.0 ? value : null;
        } catch (RuntimeException ignored) {
            return null;
        }
    }

    private static List<String> strings(JsonElement element) {
        List<String> result = new ArrayList<>();
        if (!(element instanceof JsonArray)) return result;
        for (JsonElement item : (JsonArray) element) {
            if (item != null && item.isJsonPrimitive()) {
                String value = item.getAsString().trim();
                if (!value.isEmpty()) result.add(value);
            }
        }
        return result;
    }

    public Status getStatus() { return status; }
    public String getStatusArabic() { return statusArabic; }
    public String getInstructionArabic() { return instructionArabic; }
    public List<String> getBlockingReasonsArabic() { return blockingReasonsArabic; }
    public Double getGrossDepthMm() { return grossDepthMm; }
    public Double getGrossVolumeM3() { return grossVolumeM3; }
    public Double getRuntimeHours() { return runtimeHours; }
}
