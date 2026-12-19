package com.rootpulse.integration;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Non-diagnostic presentation for crop/pathogen-specific surveillance endpoints.
 * A referral trigger is never represented as confirmed infestation or pesticide advice.
 */
public final class CropHealthPresentation {
    public enum State {
        REFERRAL_REQUIRED,
        SURVEILLANCE_CONTEXT,
        DIFFERENTIAL_CONTEXT,
        NOT_ASSESSED,
        OUTSIDE_REFERENCE_SCOPE,
        INVALID_RESPONSE
    }

    private final State state;
    private final String messageArabic;
    private final String sourceStatus;
    private final List<String> limitationsArabic;

    private CropHealthPresentation(
            State state, String messageArabic, String sourceStatus,
            List<String> limitations) {
        this.state = state;
        this.messageArabic = messageArabic;
        this.sourceStatus = sourceStatus;
        this.limitationsArabic = Collections.unmodifiableList(limitations);
    }

    public static CropHealthPresentation fromJson(JsonObject response) {
        if (response == null) return invalid();
        JsonObject data = response.has("data") && response.get("data").isJsonObject()
                ? response.getAsJsonObject("data") : response;
        String status = string(data, "status");
        if (status.isEmpty()) return invalid();
        List<String> limitations = strings(data.get("limitations"));

        if (bool(data, "referral_required")
                || "REFERRAL_REQUIRED".equals(status)
                || "CONFIRMED_CAUSE_REQUIRES_PLANT_PROTECTION_FOLLOWUP".equals(status)
                || "VERIFIED_PEST_OBSERVATION_REQUIRES_REFERRAL".equals(status)) {
            return new CropHealthPresentation(
                    State.REFERRAL_REQUIRED,
                    "توجد إشارة مراقبة تستلزم فحصًا من مختص حماية نباتية. هذه النتيجة لا تثبت انتشار الإصابة ولا تقدم توصية مبيد.",
                    status, limitations);
        }
        if (status.startsWith("NOT_ASSESSED")) {
            return new CropHealthPresentation(
                    State.NOT_ASSESSED,
                    "لم يمكن تقييم حالة صحة المحصول بسبب نقص التأكيد أو الأدلة المطلوبة.",
                    status, limitations);
        }
        if (status.startsWith("OUTSIDE_")) {
            return new CropHealthPresentation(
                    State.OUTSIDE_REFERENCE_SCOPE,
                    "المزرعة أو الملاحظة خارج النطاق الجغرافي أو العلمي للمرجع؛ لا يجوز تعميم النتيجة.",
                    status, limitations);
        }
        if ("NON_PEST_AGRONOMIC_DIFFERENTIAL".equals(status)) {
            return new CropHealthPresentation(
                    State.DIFFERENTIAL_CONTEXT,
                    "تشير المقارنة المرجعية إلى احتمال غير آفتِي؛ يلزم فحص زراعي مختص ولا يعد ذلك تشخيصًا نهائيًا.",
                    status, limitations);
        }
        if (status.contains("SURVEILLANCE")
                || "NO_CAPTURE_RECORDED".equals(status)
                || "NO_VERIFIED_SURVEILLANCE_TRIGGER".equals(status)
                || "EARLY_STAGE_SURVEILLANCE_WINDOW_REPORTED".equals(status)
                || "OUTSIDE_PUBLISHED_EARLY_STAGE_WINDOW".equals(status)) {
            return new CropHealthPresentation(
                    State.SURVEILLANCE_CONTEXT,
                    "هذه نتيجة سياق مراقبة مرتبطة بالمحصول والمرجع المحلي، وليست إثباتًا لوجود الإصابة أو نفيًا لها.",
                    status, limitations);
        }
        return new CropHealthPresentation(
                State.SURVEILLANCE_CONTEXT,
                "معلومة متابعة مرجعية للمحصول؛ لا تستخدم كتأكيد مرض أو آفة دون فحص مستقل.",
                status, limitations);
    }

    private static String string(JsonObject object, String key) {
        if (!object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()) return "";
        try { return object.get(key).getAsString(); }
        catch (RuntimeException ignored) { return ""; }
    }

    private static boolean bool(JsonObject object, String key) {
        if (!object.has(key) || object.get(key).isJsonNull()) return false;
        try { return object.get(key).getAsBoolean(); }
        catch (RuntimeException ignored) { return false; }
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

    private static CropHealthPresentation invalid() {
        return new CropHealthPresentation(
                State.INVALID_RESPONSE,
                "استجابة مراقبة صحة المحصول غير مكتملة؛ لم يتم إصدار تشخيص.",
                "", new ArrayList<>());
    }

    public State getState() { return state; }
    public String getMessageArabic() { return messageArabic; }
    public String getSourceStatus() { return sourceStatus; }
    public List<String> getLimitationsArabic() { return limitationsArabic; }
}
