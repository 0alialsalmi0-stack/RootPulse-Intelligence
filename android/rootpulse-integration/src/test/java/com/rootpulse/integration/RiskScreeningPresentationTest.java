package com.rootpulse.integration;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.Test;

import static org.junit.Assert.*;

public final class RiskScreeningPresentationTest {
    @Test
    public void missingWeatherRulesAreNotReportedAsNoHazard() {
        JsonObject response = JsonParser.parseString(
                "{\"status\":\"NO_THRESHOLD_RULES_CONFIGURED\","
                + "\"alert_count\":0,\"assessed_rule_count\":0,"
                + "\"not_assessed_rule_count\":0,\"alerts\":[]}").getAsJsonObject();
        RiskScreeningPresentation view =
                RiskScreeningPresentation.fromWeatherHazards(response);
        assertEquals(RiskScreeningPresentation.State.NOT_ASSESSED, view.getState());
    }

    @Test
    public void configuredWeatherThresholdResultIsPresentedPrecisely() {
        JsonObject noTrigger = JsonParser.parseString(
                "{\"status\":\"NO_CONFIGURED_THRESHOLD_TRIGGERED\","
                + "\"alert_count\":0,\"assessed_rule_count\":2,"
                + "\"not_assessed_rule_count\":0,\"alerts\":[]}").getAsJsonObject();
        assertEquals(RiskScreeningPresentation.State.NO_CONFIGURED_THRESHOLD_TRIGGERED,
                RiskScreeningPresentation.fromWeatherHazards(noTrigger).getState());

        JsonObject alert = JsonParser.parseString(
                "{\"status\":\"ALERTS_FOUND_PARTIAL_ASSESSMENT\","
                + "\"alert_count\":1,\"assessed_rule_count\":1,"
                + "\"not_assessed_rule_count\":1,\"alerts\":[{\"alert_id\":\"A1\","
                + "\"hazard_type\":\"HEAT_STRESS_SCREEN\",\"severity\":\"WARNING\","
                + "\"start_date\":\"2026-07-01\",\"end_date\":\"2026-07-02\","
                + "\"rule_id\":\"HEAT-01\",\"variable\":\"temperature_2m_max\","
                + "\"operator\":\"gte\",\"observed_maximum\":39.0,"
                + "\"threshold\":37.0,\"unit\":\"C\","
                + "\"weather_source_id\":\"NASA_POWER\"}]}").getAsJsonObject();
        RiskScreeningPresentation view =
                RiskScreeningPresentation.fromWeatherHazards(alert);
        assertEquals(RiskScreeningPresentation.State.ALERTS_FOUND, view.getState());
        assertEquals(1, view.getAlertCount());
        assertEquals(1, view.getNotAssessedRuleCount());
        assertEquals(1, view.getAlertSummariesArabic().size());
        assertTrue(view.getAlertSummariesArabic().get(0).contains("إجهاد حراري"));
        assertTrue(view.getAlertSummariesArabic().get(0).contains("39.0"));
    }

    @Test
    public void missingFlashFloodTriggerRemainsNotAssessed() {
        JsonObject response = JsonParser.parseString(
                "{\"status\":\"NOT_ASSESSED_NO_LOCAL_TRIGGER_RULE\","
                + "\"trigger\":null,\"operational_warning\":false}").getAsJsonObject();
        assertEquals(RiskScreeningPresentation.State.NOT_ASSESSED,
                RiskScreeningPresentation.fromFlashFloodScreen(response).getState());
    }

    @Test
    public void flashFloodTriggerIsOnlyPresentedAsRainfallTriggerScreen() {
        JsonObject response = JsonParser.parseString(
                "{\"status\":\"SOURCE_BACKED_RAINFALL_TRIGGER_SCREEN\","
                + "\"trigger\":{\"exceeded\":true},"
                + "\"discharge_m3_s\":null,\"flood_probability\":null,"
                + "\"inundation_depth_m\":null,\"operational_warning\":false}").getAsJsonObject();
        RiskScreeningPresentation view =
                RiskScreeningPresentation.fromFlashFloodScreen(response);
        assertEquals(RiskScreeningPresentation.State.RAINFALL_TRIGGER_EXCEEDED,
                view.getState());
        assertTrue(view.getMessageArabic().contains("ليس إنذارًا رسميًا"));
    }

    @Test
    public void contradictoryFlashFloodTriggerFailsClosed() {
        JsonObject response = JsonParser.parseString(
                "{\"status\":\"SOURCE_BACKED_RAINFALL_TRIGGER_SCREEN\","
                + "\"trigger\":{\"exceeded\":false}}").getAsJsonObject();
        assertEquals(RiskScreeningPresentation.State.INVALID_RESPONSE,
                RiskScreeningPresentation.fromFlashFloodScreen(response).getState());
    }
}
