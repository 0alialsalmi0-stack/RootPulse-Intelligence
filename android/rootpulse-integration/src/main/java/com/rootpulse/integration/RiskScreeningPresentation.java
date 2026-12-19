package com.rootpulse.integration;

import com.google.gson.JsonObject;

/**
 * Safe presentation states for weather and flash-flood screening.
 * A missing/unconfigured threshold is never presented as "no hazard".
 */
public final class RiskScreeningPresentation {
    public enum State {
        ALERTS_FOUND,
        NO_CONFIGURED_THRESHOLD_TRIGGERED,
        RAINFALL_TRIGGER_EXCEEDED,
        NOT_ASSESSED,
        PARTIALLY_ASSESSED,
        INVALID_RESPONSE
    }

    private final State state;
    private final String messageArabic;
    private final int alertCount;
    private final int assessedRuleCount;
    private final int notAssessedRuleCount;

    private RiskScreeningPresentation(
            State state, String messageArabic, int alertCount,
            int assessedRuleCount, int notAssessedRuleCount) {
        this.state = state;
        this.messageArabic = messageArabic;
        this.alertCount = alertCount;
        this.assessedRuleCount = assessedRuleCount;
        this.notAssessedRuleCount = notAssessedRuleCount;
    }

    public static RiskScreeningPresentation fromWeatherHazards(JsonObject response) {
        JsonObject data = dataObject(response);
        if (data == null) return invalid();
        String status = string(data, "status");
        int alerts = integer(data, "alert_count", -1);
        int assessed = integer(data, "assessed_rule_count", -1);
        int notAssessed = integer(data, "not_assessed_rule_count", -1);
        if (alerts < 0 || assessed < 0 || notAssessed < 0) return invalid();

        if ("ALERTS_FOUND".equals(status)
                || "ALERTS_FOUND_PARTIAL_ASSESSMENT".equals(status)) {
            if (alerts == 0 || !data.has("alerts") || !data.get("alerts").isJsonArray()
                    || data.getAsJsonArray("alerts").size() == 0) return invalid();
            return new RiskScreeningPresentation(
                    State.ALERTS_FOUND,
                    "رُصد تجاوز لعتبة طقس موثقة ضمن نطاق القواعد المهيأة. هذا فحص معلوماتي وليس إنذار طوارئ رسميًا.",
                    alerts, assessed, notAssessed);
        }
        if ("NO_CONFIGURED_THRESHOLD_TRIGGERED".equals(status)) {
            return new RiskScreeningPresentation(
                    State.NO_CONFIGURED_THRESHOLD_TRIGGERED,
                    "لم تُسجل تجاوزات للعتبات المهيأة في القواعد التي أمكن تقييمها؛ هذا لا يثبت غياب جميع الأخطار.",
                    0, assessed, notAssessed);
        }
        if ("NOT_ASSESSED".equals(status) || "NO_THRESHOLD_RULES_CONFIGURED".equals(status)) {
            return new RiskScreeningPresentation(
                    State.NOT_ASSESSED,
                    "لم يكتمل تقييم الأخطار: لا توجد قواعد مناسبة أو لا تكفي الأدلة.",
                    0, assessed, notAssessed);
        }
        if ("PARTIALLY_ASSESSED".equals(status)) {
            return new RiskScreeningPresentation(
                    State.PARTIALLY_ASSESSED,
                    "تم تقييم بعض القواعد فقط؛ توجد أخطار لم تُقيّم بسبب نقص الأدلة.",
                    alerts, assessed, notAssessed);
        }
        return invalid();
    }

    public static RiskScreeningPresentation fromFlashFloodScreen(JsonObject response) {
        JsonObject data = dataObject(response);
        if (data == null) return invalid();
        String status = string(data, "status");
        if ("SOURCE_BACKED_RAINFALL_TRIGGER_SCREEN".equals(status)) {
            JsonObject trigger = data.has("trigger") && data.get("trigger").isJsonObject()
                    ? data.getAsJsonObject("trigger") : null;
            if (trigger == null || !bool(trigger, "exceeded")) return invalid();
            return new RiskScreeningPresentation(
                    State.RAINFALL_TRIGGER_EXCEEDED,
                    "تم تجاوز محفز مطري محلي موثق للحوض. هذا فحص للمطر وليس إنذارًا رسميًا، ولا يحسب التصريف أو احتمال الفيضان أو عمق الغمر.",
                    0, 1, 0);
        }
        if ("NO_CONFIGURED_TRIGGER_EXCEEDED".equals(status)) {
            return new RiskScreeningPresentation(
                    State.NO_CONFIGURED_THRESHOLD_TRIGGERED,
                    "لم يتجاوز المطر المحفز المحلي المحدد؛ لا يعني ذلك استبعاد حدوث فيضان.",
                    0, 1, 0);
        }
        if (status.startsWith("NOT_ASSESSED")) {
            return new RiskScreeningPresentation(
                    State.NOT_ASSESSED,
                    "لم يمكن تقييم محفز السيول بسبب نقص التغطية أو غياب قاعدة محلية موثقة أو عدم تطابق نطاقها.",
                    0, 0, 1);
        }
        return invalid();
    }

    private static JsonObject dataObject(JsonObject response) {
        if (response == null) return null;
        if (response.has("data") && response.get("data").isJsonObject()) {
            return response.getAsJsonObject("data");
        }
        return response;
    }

    private static String string(JsonObject object, String key) {
        if (!object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()) return "";
        try { return object.get(key).getAsString(); }
        catch (RuntimeException ignored) { return ""; }
    }

    private static int integer(JsonObject object, String key, int fallback) {
        if (!object.has(key) || object.get(key).isJsonNull()) return fallback;
        try { return object.get(key).getAsInt(); }
        catch (RuntimeException ignored) { return fallback; }
    }

    private static boolean bool(JsonObject object, String key) {
        if (!object.has(key) || object.get(key).isJsonNull()) return false;
        try { return object.get(key).getAsBoolean(); }
        catch (RuntimeException ignored) { return false; }
    }

    private static RiskScreeningPresentation invalid() {
        return new RiskScreeningPresentation(
                State.INVALID_RESPONSE,
                "استجابة تقييم الأخطار غير مكتملة أو غير متسقة؛ لم يتم إصدار حالة خطر.",
                0, 0, 0);
    }

    public State getState() { return state; }
    public String getMessageArabic() { return messageArabic; }
    public int getAlertCount() { return alertCount; }
    public int getAssessedRuleCount() { return assessedRuleCount; }
    public int getNotAssessedRuleCount() { return notAssessedRuleCount; }
}
