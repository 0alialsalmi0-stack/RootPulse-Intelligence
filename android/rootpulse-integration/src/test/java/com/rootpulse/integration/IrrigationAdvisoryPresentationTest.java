package com.rootpulse.integration;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.Test;

import static org.junit.Assert.*;

public final class IrrigationAdvisoryPresentationTest {
    @Test
    public void blockedResponseNeverExposesQuantitiesEvenIfPayloadContainsThem() {
        JsonObject response = JsonParser.parseString(
                "{\"data\":{\"recommendation_status\":\"BLOCKED_BY_EVIDENCE\","
                + "\"operational_recommendation_allowed\":false,"
                + "\"quantitative_irrigation_outputs_released\":false,"
                + "\"blocking_reasons_ar\":[\"التربة غير مقاسة\"],"
                + "\"irrigation\":{\"gross_application_depth_mm\":18.0,"
                + "\"gross_volume_m3\":120.0,\"runtime_available\":true,"
                + "\"runtime_hours\":2.5}}}}").getAsJsonObject();

        IrrigationAdvisoryPresentation view =
                IrrigationAdvisoryPresentation.fromJson(response);
        assertEquals(IrrigationAdvisoryPresentation.Status.BLOCKED_BY_EVIDENCE,
                view.getStatus());
        assertNull(view.getGrossDepthMm());
        assertNull(view.getGrossVolumeM3());
        assertNull(view.getRuntimeHours());
        assertEquals(1, view.getBlockingReasonsArabic().size());
    }

    @Test
    public void irrigationQuantitiesRequireBothReleaseFlagsAndValidValues() {
        JsonObject response = JsonParser.parseString(
                "{\"recommendation_status\":\"IRRIGATION_REQUIRED\","
                + "\"operational_recommendation_allowed\":true,"
                + "\"quantitative_irrigation_outputs_released\":true,"
                + "\"irrigation\":{\"gross_application_depth_mm\":12.5,"
                + "\"gross_volume_m3\":35.0,\"runtime_available\":true,"
                + "\"runtime_hours\":1.25}}").getAsJsonObject();

        IrrigationAdvisoryPresentation view =
                IrrigationAdvisoryPresentation.fromJson(response);
        assertEquals(IrrigationAdvisoryPresentation.Status.IRRIGATION_REQUIRED,
                view.getStatus());
        assertEquals(Double.valueOf(12.5), view.getGrossDepthMm());
        assertEquals(Double.valueOf(35.0), view.getGrossVolumeM3());
        assertEquals(Double.valueOf(1.25), view.getRuntimeHours());
    }

    @Test
    public void noIrrigationResultDoesNotExposeRefillQuantities() {
        JsonObject response = JsonParser.parseString(
                "{\"recommendation_status\":\"NO_IRRIGATION_REQUIRED\","
                + "\"operational_recommendation_allowed\":true,"
                + "\"quantitative_irrigation_outputs_released\":true,"
                + "\"instruction\":\"لا يلزم بدء الري اليوم\"}").getAsJsonObject();

        IrrigationAdvisoryPresentation view =
                IrrigationAdvisoryPresentation.fromJson(response);
        assertEquals(IrrigationAdvisoryPresentation.Status.NO_IRRIGATION_REQUIRED,
                view.getStatus());
        assertNull(view.getGrossDepthMm());
        assertNull(view.getGrossVolumeM3());
        assertNull(view.getRuntimeHours());
    }

    @Test
    public void contradictoryOrIncompleteIrrigationResponseFailsClosed() {
        JsonObject missingFlags = JsonParser.parseString(
                "{\"recommendation_status\":\"IRRIGATION_REQUIRED\","
                + "\"irrigation\":{\"gross_application_depth_mm\":12.5,"
                + "\"gross_volume_m3\":35.0}}").getAsJsonObject();
        assertEquals(IrrigationAdvisoryPresentation.Status.NOT_ASSESSED,
                IrrigationAdvisoryPresentation.fromJson(missingFlags).getStatus());

        JsonObject missingVolume = JsonParser.parseString(
                "{\"recommendation_status\":\"IRRIGATION_REQUIRED\","
                + "\"operational_recommendation_allowed\":true,"
                + "\"quantitative_irrigation_outputs_released\":true,"
                + "\"irrigation\":{\"gross_application_depth_mm\":12.5,"
                + "\"gross_volume_m3\":null}}").getAsJsonObject();
        IrrigationAdvisoryPresentation view =
                IrrigationAdvisoryPresentation.fromJson(missingVolume);
        assertEquals(IrrigationAdvisoryPresentation.Status.INVALID_RESPONSE, view.getStatus());
        assertNull(view.getGrossDepthMm());
        assertNull(view.getGrossVolumeM3());
    }
}
