package com.rootpulse.integration;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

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
    private final List<String> alertSummariesArabic;

    private RiskScreeningPresentation(
            State state, String messageArabic, int alertCount,
            int assessedRuleCount, int notAssessedRuleCount,
            List<String> alertSummaries) {
        this.state = state;
        this.messageArabic = messageArabic;
        this.alertCount = alertCount;
        this.assessedRuleCount = assessedRuleCount;
        this.notAssessedRuleCount = notAssessedRuleCount;
        this.alertSummariesArabic = Collections.unmodifiableList(alertSummaries);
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
            List<String> summaries = alertSummaries(data);
            if (alerts == 0 || summaries.size() != alerts) return invalid();
            return new RiskScreeningPresentation(
                    State.ALERTS_FOUND,
                    "رُصد تجاوز لعتبة طقس موثقة ضمن نطاق القواعد المهيأة. هذا فحص معلوماتي وليس إنذار طوارئ رسميًا.",
                    alerts, assessed, notAssessed, summaries);
        }
        if ("NO_CONFIGURED_THRESHOLD_TRIGGERED".equals(status)) {
            return new RiskScreeningPresentation(
                    State.NO_CONFIGURED_THRESHOLD_TRIGGERED,
                    "لم تُسجل تجاوزات للعتبات المهيأة في القواعد التي أمكن تقييمها؛ هذا لا يثبت غياب جميع الأخطار.",
                    0, assessed, notAssessed, new ArrayList<>());
        }
        if ("NOT_ASSESSED".equals(status) || "NO_THRESHOLD_RULES_CONFIGURED".equals(status)) {
            return new RiskScreeningPresentation(
                    State.NOT_ASSESSED,
                    "لم يكتمل تقييم الأخطار: لا توجد قواعد مناسبة أو لا تكفي الأدلة.",
                    0, assessed, notAssessed, new ArrayList<>());
        }
        if ("PARTIALLY_ASSESSED".equals(status)) {
            return new RiskScreeningPresentation(
                    State.PARTIALLY_ASSESSED,
                    "تم تقييم بعض القواعد فقط؛ توجد أخطار لم تُقيّم بسبب نقص الأدلة.",
                    alerts, assessed, notAssessed, new ArrayList<>());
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
                    0, 1, 0, new ArrayList<>());
        }
        if ("NO_CONFIGURED_TRIGGER_EXCEEDED".equals(status)) {
            return new RiskScreeningPresentation(
                    State.NO_CONFIGURED_THRESHOLD_TRIGGERED,
                    "لم يتجاوز المطر المحفز المحلي المحدد؛ لا يعني ذلك استبعاد حدوث فيضان.",
                    0, 1, 0, new ArrayList<>());
        }
        if (status.startsWith("NOT_ASSESSED")) {
            return new RiskScreeningPresentation(
                    State.NOT_ASSESSED,
                    "لم يمكن تقييم محفز السيول بسبب نقص التغطية أو غياب قاعدة محلية موثقة أو عدم تطابق نطاقها.",
                    0, 0, 1, new ArrayList<>());
        }
        return invalid();
    }

    private static List<String> alertSummaries(JsonObject data) {
        List<String> summaries = new ArrayList<>();
        if (!data.has("alerts") || !data.get("alerts").isJsonArray()) return summaries;
        JsonArray alerts = data.getAsJsonArray("alerts");
        for (JsonElement element : alerts) {
            if (element == null || !element.isJsonObject()) return new ArrayList<>();
            JsonObject alert = element.getAsJsonObject();
            String hazard = hazardArabic(string(alert, "hazard_type"));
            String severity = severityArabic(string(alert, "severity"));
            String start = string(alert, "start_date");
            String end = string(alert, "end_date");
            String ruleId = string(alert, "rule_id");
            String variable = string(alert, "variable");
            String operator = string(alert, "operator");
            String observed = string(alert,
                    "lte".equals(operator) ? "observed_minimum" : "observed_maximum");
            String threshold = string(alert, "threshold");
            String unit = string(alert, "unit");
            String source = string(alert, "weather_source_id");
            if (hazard.isEmpty() || start.isEmpty() || end.isEmpty()
                    || observed.isEmpty() || threshold.isEmpty() || unit.isEmpty()) {
                return new ArrayList<>();
            }
            summaries.add(hazard + " — " + severity + " — " + start + " إلى " + end
                    + " — المرصود " + observed + " " + unit
                    + " مقابل العتبة " + threshold + " " + unit
                    + (ruleId.isEmpty() ? "" : " — القاعدة " + ruleId)
                    + (variable.isEmpty() ? "" : " — المتغير " + variable)
                    + (source.isEmpty() ? "" : " — المصدر " + source));
        }
        return summaries;
    }

    private static String hazardArabic(String value) {
        switch (value) {
            case "HEAT_STRESS_SCREEN": return "إجهاد حراري";
            case "FROST_SCREEN": return "خطر صقيع";
            case "HEAVY_RAIN_SCREEN": return "أمطار غزيرة";
            case "HIGH_WIND_SCREEN": return "رياح قوية";
            default: return "";
        }
    }

    private static String severityArabic(String value) {
        switch (value) {
            case "INFO": return "معلوماتي";
            case "WATCH": return "مراقبة";
            case "WARNING": return "تحذير";
            default: return "غير مصنف";
        }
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
                0, 0, 0, new ArrayList<>());
    }

    public State getState() { return state; }
    public String getMessageArabic() { return messageArabic; }
    public int getAlertCount() { return alertCount; }
    public int getAssessedRuleCount() { return assessedRuleCount; }
    public int getNotAssessedRuleCount() { return notAssessedRuleCount; }
    public List<String> getAlertSummariesArabic() { return alertSummariesArabic; }
}
