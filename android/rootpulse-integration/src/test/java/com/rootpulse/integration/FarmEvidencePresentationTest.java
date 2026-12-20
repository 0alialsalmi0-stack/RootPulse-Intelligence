package com.rootpulse.integration;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.Test;

import static org.junit.Assert.*;

public final class FarmEvidencePresentationTest {
    @Test
    public void deferredAssessmentShowsSourceStatusAndNoOperationalRecommendation() {
        JsonObject response = JsonParser.parseString(
                "{\"data\":{\"assessment_status\":\"DEFERRED\","
                + "\"assessment_mapping\":{\"status\":\"DEFERRED\","
                + "\"reason\":\"FARM_TIMEZONE_UNRESOLVED\","
                + "\"mapped_sources\":[],\"retained_but_not_normalized\":[]},"
                + "\"collection\":{\"sources\":{"
                + "\"weather\":{\"status\":\"AVAILABLE\",\"source_id\":\"open_meteo_forecast\"},"
                + "\"soilgrids\":{\"status\":\"UNAVAILABLE\"}}}}}").getAsJsonObject();
        FarmEvidencePresentation view = FarmEvidencePresentation.fromJson(response);
        assertEquals(FarmEvidencePresentation.State.DEFERRED, view.getState());
        assertEquals("FARM_TIMEZONE_UNRESOLVED", view.getDeferredReason());
        assertEquals(2, view.getSourceSummariesArabic().size());
        assertTrue(view.getSourceSummariesArabic().toString().contains("متاح"));
        assertTrue(view.getMessageArabic().contains("لا توجد توصية ري تشغيلية"));
    }

    @Test
    public void sourceSummaryPreservesAvailableProvenanceWithoutInventingMissingFields() {
        JsonObject response = JsonParser.parseString(
                "{\"assessment_status\":\"COMPLETED\","
                + "\"assessment_mapping\":{\"status\":\"MAPPED\","
                + "\"mapped_sources\":[\"weather\"],"
                + "\"retained_but_not_normalized\":[]},"
                + "\"collection\":{\"sources\":{"
                + "\"weather\":{\"provider\":\"Open-Meteo\","
                + "\"status\":\"AVAILABLE\","
                + "\"source_id\":\"open_meteo_forecast\","
                + "\"dataset\":\"forecast\","
                + "\"evidence_class\":\"MODEL_ESTIMATE\","
                + "\"spatial_resolution\":\"grid cell\","
                + "\"units\":{\"precipitation\":\"mm\"}}}}}").getAsJsonObject();
        FarmEvidencePresentation view = FarmEvidencePresentation.fromJson(response);
        String summary = view.getSourceSummariesArabic().get(0);
        assertTrue(summary.contains("open_meteo_forecast"));
        assertTrue(summary.contains("MODEL_ESTIMATE"));
        assertTrue(summary.contains("spatial_resolution"));
        assertTrue(summary.contains("\"precipitation\":\"mm\""));
        assertFalse(summary.contains("acquired_at"));
    }

    @Test
    public void completedAssessmentWithUnavailableSourceIsPartial() {
        JsonObject response = JsonParser.parseString(
                "{\"assessment_status\":\"COMPLETED\","
                + "\"assessment_mapping\":{\"status\":\"MAPPED\","
                + "\"mapped_sources\":[\"weather\"],"
                + "\"retained_but_not_normalized\":[]},"
                + "\"collection\":{\"sources\":{"
                + "\"weather\":{\"status\":\"AVAILABLE\"},"
                + "\"wapor\":{\"status\":\"UNAVAILABLE\"}}}}").getAsJsonObject();
        FarmEvidencePresentation view = FarmEvidencePresentation.fromJson(response);
        assertEquals(FarmEvidencePresentation.State.PARTIAL, view.getState());
        assertEquals(1, view.getMappedSourceCount());
    }

    @Test
    public void completedFullyMappedAssessmentIsNotPresentedAsFieldValidated() {
        JsonObject response = JsonParser.parseString(
                "{\"assessment_status\":\"COMPLETED\","
                + "\"assessment_mapping\":{\"status\":\"MAPPED\","
                + "\"mapped_sources\":[\"weather\",\"soilgrids\"],"
                + "\"retained_but_not_normalized\":[]},"
                + "\"collection\":{\"sources\":{"
                + "\"weather\":{\"status\":\"AVAILABLE\"},"
                + "\"soilgrids\":{\"status\":\"AVAILABLE\"}}}}").getAsJsonObject();
        FarmEvidencePresentation view = FarmEvidencePresentation.fromJson(response);
        assertEquals(FarmEvidencePresentation.State.COMPLETED, view.getState());
        assertTrue(view.getMessageArabic().contains("لا يمثل وحده اعتمادًا ميدانيًا"));
    }

    @Test
    public void partialSmapPolygonSupportRemainsPartialAndExplainsItsLimitations() {
        JsonObject response = JsonParser.parseString(
                "{\"assessment_status\":\"COMPLETED\","
                + "\"assessment_mapping\":{\"status\":\"MAPPED\","
                + "\"mapped_sources\":[\"weather\",\"smap\"],"
                + "\"retained_but_not_normalized\":[]},"
                + "\"collection\":{\"sources\":{"
                + "\"weather\":{\"status\":\"AVAILABLE\"},"
                + "\"smap\":{\"status\":\"AVAILABLE\","
                + "\"polygon_evidence\":{"
                + "\"spatial_support_status\":\"PARTIAL_SPATIAL_SUPPORT\","
                + "\"spatial_method\":\"CELL_CENTRE_IN_POLYGON_UNWEIGHTED\","
                + "\"expected_cell_centres_in_polygon\":1,"
                + "\"root_zone_valid_fraction\":1.0,"
                + "\"surface_valid_fraction\":1.0,"
                + "\"root_zone_mean_m3_m3\":0.12,"
                + "\"surface_mean_m3_m3\":0.10,"
                + "\"operational_recommendation_allowed\":false,"
                + "\"limitation\":\"Not an area-weighted parcel mean.\"}}}}}}")
                .getAsJsonObject();
        FarmEvidencePresentation view = FarmEvidencePresentation.fromJson(response);
        assertEquals(FarmEvidencePresentation.State.PARTIAL, view.getState());
        String summary = view.getSourceSummariesArabic().toString();
        assertTrue(summary.contains("PARTIAL_SPATIAL_SUPPORT"));
        assertTrue(summary.contains("CELL_CENTRE_IN_POLYGON_UNWEIGHTED"));
        assertTrue(summary.contains("cell_centres_in_polygon"));
        assertTrue(summary.contains("operational_recommendation_allowed: false"));
        assertTrue(summary.contains("Not an area-weighted parcel mean."));
    }

    @Test
    public void malformedEvidenceResponseFailsClosed() {
        JsonObject response = JsonParser.parseString(
                "{\"assessment_status\":\"COMPLETED\"}").getAsJsonObject();
        assertEquals(FarmEvidencePresentation.State.INVALID_RESPONSE,
                FarmEvidencePresentation.fromJson(response).getState());
    }
}
