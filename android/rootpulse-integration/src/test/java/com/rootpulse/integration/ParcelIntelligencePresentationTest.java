package com.rootpulse.integration;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.Test;

import static org.junit.Assert.*;

public final class ParcelIntelligencePresentationTest {
    @Test
    public void rendersDescriptiveSurfaceTrendWithoutCallingItDiagnosisOrFieldValidation() {
        JsonObject response = JsonParser.parseString(
                "{\"data\":{"
                + "\"schema_version\":\"ROOTPULSE_PARCEL_INTELLIGENCE_V1\","
                + "\"status\":\"TEMPORAL_INDICATORS_AVAILABLE\","
                + "\"farmer_summary_ar\":\"تتوفر رصود فضائية من تواريخ متعددة.\","
                + "\"crop_context\":{"
                + "\"crop_code\":\"TOMATO\","
                + "\"crop_inference\":{\"status\":\"NOT_ASSESSED\",\"probability\":null},"
                + "\"phenology_reference\":{\"status\":\"STAGE_RESOLVED\",\"resolved_stage_code\":\"MID_SEASON\"}},"
                + "\"vegetation_change_screen\":{"
                + "\"ndvi\":{\"status\":\"DESCRIPTIVE_TREND_AVAILABLE\",\"direction\":\"INCREASING\"},"
                + "\"ndmi\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"},"
                + "\"ndvi_historical_deviation\":{"
                + "\"status\":\"DESCRIPTIVE_HISTORICAL_DEVIATION_AVAILABLE\","
                + "\"absolute_departure\":0.14},"
                + "\"ndmi_historical_deviation\":{"
                + "\"status\":\"DESCRIPTIVE_HISTORICAL_DEVIATION_AVAILABLE\","
                + "\"absolute_departure\":-0.03}},"
                + "\"time_series\":{"
                + "\"sentinel2_surface_indicators\":{\"observations\":[{}, {}, {}]},"
                + "\"sentinel2_spatial_subregions\":{\"status\":\"SUBREGION_TEMPORAL_ANALYSIS_AVAILABLE\","
                + "\"regions\":["
                + "{\"grid_cell_id\":\"R1C1\",\"observations\":[{\"date\":\"2026-12-30\",\"ndvi\":0.61,\"ndmi\":0.33}],"
                + "\"ndvi_trend\":{\"status\":\"DESCRIPTIVE_TREND_AVAILABLE\",\"direction\":\"INCREASING\"},"
                + "\"ndmi_trend\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"}},"
                + "{\"grid_cell_id\":\"R1C2\",\"observations\":[],\"ndvi_trend\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"},"
                + "\"ndmi_trend\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"}},"
                + "{\"grid_cell_id\":\"R2C1\",\"observations\":[],\"ndvi_trend\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"},"
                + "\"ndmi_trend\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"}},"
                + "{\"grid_cell_id\":\"R2C2\",\"observations\":[],\"ndvi_trend\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"},"
                + "\"ndmi_trend\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"}}]},"
                + "\"wapor_relative_soil_moisture_index\":{\"observations\":[{}],"
                + "\"descriptive_trends_by_mapset\":{"
                + "\"L1-RSM-D\":{\"status\":\"DESCRIPTIVE_TREND_AVAILABLE\",\"direction\":\"DECREASING\"},"
                + "\"L2-RSM-D\":{\"status\":\"DESCRIPTIVE_TREND_AVAILABLE\",\"direction\":\"INCREASING\"}}}},"
                + "\"root_zone_context\":{"
                + "\"water_balance\":{\"status\":\"UNAVAILABLE\"},"
                + "\"historical_spinup\":{"
                + "\"status\":\"HISTORICAL_REPLAY_COMPLETE_NOT_CURRENT\","
                + "\"historical_end_date\":\"2026-12-22\","
                + "\"uncovered_recent_day_count\":5,"
                + "\"replay\":{\"terminal_depletion_range_mm\":{\"minimum\":25.0,\"maximum\":70.0}}},"
                + "\"forecast_sensitivity\":{"
                + "\"status\":\"SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED\","
                + "\"initial_state_range_supplied\":false,"
                + "\"daily\":[{\"date\":\"2026-12-30\","
                + "\"depletion_range_mm\":{\"minimum\":11.0,\"maximum\":31.0}}]}},"
                + "\"irrigation_event_intelligence\":{\"status\":\"POTENTIAL_RESPONSE_SCREEN_AVAILABLE\","
                + "\"event_windows\":[{\"window_start_date\":\"2026-12-20\",\"window_end_date\":\"2026-12-30\","
                + "\"status\":\"POTENTIAL_IRRIGATION_RESPONSE_SCREEN\"}],"
                + "\"recorded_irrigation_operations\":[{}],\"recorded_rainfall_operations\":[]},"
                + "\"data_quality\":{\"latest_remote_observation_age_days\":9},"
                + "\"policy\":{\"field_accuracy_validated\":false}}}").getAsJsonObject();

        ParcelIntelligencePresentation view = ParcelIntelligencePresentation.fromJson(response);

        assertEquals(ParcelIntelligencePresentation.State.AVAILABLE, view.getState());
        assertTrue(view.getSummaryArabic().contains("رصود فضائية"));
        assertTrue(view.getNdviDirectionArabic().contains("صعودي"));
        assertTrue(view.getNdmiDirectionArabic().contains("غير كافية"));
        assertTrue(view.getNdviHistoricalDeviationArabic().contains("أعلى من وسيط"));
        assertTrue(view.getNdviHistoricalDeviationArabic().contains("ليست تشخيصاً"));
        assertTrue(view.getNdmiHistoricalDeviationArabic().contains("أقل من وسيط"));
        assertTrue(view.getPhenologySummaryArabic().contains("ليست مشاهدة مباشرة"));
        assertEquals("TOMATO", view.getCropCode());
        assertEquals(3, view.getSentinelObservationCount());
        assertEquals(1, view.getWaporObservationCount());
        assertTrue(view.getWaporL1TrendArabic().contains("هبوطي"));
        assertTrue(view.getWaporL1TrendArabic().contains("ليس قياساً"));
        assertTrue(view.getWaporL2TrendArabic().contains("صعودي"));
        assertTrue(view.getHistoricalRootZoneSummaryArabic().contains("2026-12-22"));
        assertTrue(view.getHistoricalRootZoneSummaryArabic().contains("25.0–70.0 مم"));
        assertTrue(view.getHistoricalRootZoneSummaryArabic().contains("5 أيام"));
        assertTrue(view.getForecastRootZoneSummaryArabic().contains("2026-12-30"));
        assertTrue(view.getForecastRootZoneSummaryArabic().contains("11.0–31.0 مم"));
        assertTrue(view.getForecastRootZoneSummaryArabic().contains("الحالة الابتدائية غير محسومة"));
        assertTrue(view.getForecastRootZoneSummaryArabic().contains("ليست احتمالات"));
        assertTrue(view.getSpatialSubregionsSummaryArabic().contains("R1C1"));
        assertTrue(view.getSpatialSubregionsSummaryArabic().contains("0.61"));
        assertTrue(view.getSpatialSubregionsSummaryArabic().contains("ليست جهات جغرافية"));
        assertTrue(view.getIrrigationEventSummaryArabic().contains("ليس حدث ري مؤكداً"));
        assertTrue(view.getIrrigationEventSummaryArabic().contains("2026-12-20"));
        assertTrue(view.getIrrigationEventSummaryArabic().contains("سجلات عمليات الري المسجلة: 1"));
        assertTrue(view.getWaporL2TrendArabic().contains("ليس قياساً"));
        assertEquals(Integer.valueOf(9), view.getLatestObservationAgeDays());
        assertFalse(view.isFieldAccuracyValidated());
        assertFalse(view.isOperationalRecommendationAllowed());
    }

    @Test
    public void reportsInsufficientHistoryAsUnknownNotAsCropFailure() {
        JsonObject response = JsonParser.parseString(
                "{\"schema_version\":\"ROOTPULSE_PARCEL_INTELLIGENCE_V1\","
                + "\"status\":\"NO_COMPLETED_EVIDENCE_HISTORY\","
                + "\"farmer_summary_ar\":\"لا تتوفر رصود متعددة.\","
                + "\"crop_context\":{\"crop_code\":\"TOMATO\","
                + "\"crop_inference\":{\"status\":\"NOT_ASSESSED\"},"
                + "\"phenology_reference\":{\"status\":\"PLANTING_DATE_MISSING\"}},"
                + "\"vegetation_change_screen\":{"
                + "\"ndvi\":{\"status\":\"INSUFFICIENT_OBSERVATIONS\"},"
                + "\"ndmi\":{\"status\":\"NOT_ASSESSED\"}},"
                + "\"time_series\":{"
                + "\"sentinel2_surface_indicators\":{\"observations\":[]},"
                + "\"wapor_relative_soil_moisture_index\":{\"observations\":[]}},"
                + "\"root_zone_context\":{\"status\":\"NOT_ASSESSED\"},"
                + "\"data_quality\":{\"latest_remote_observation_age_days\":null},"
                + "\"policy\":{\"field_accuracy_validated\":false}}").getAsJsonObject();

        ParcelIntelligencePresentation view = ParcelIntelligencePresentation.fromJson(response);
        assertEquals(ParcelIntelligencePresentation.State.INSUFFICIENT_DATA, view.getState());
        assertTrue(view.getStatusArabic().contains("غير كافية"));
        assertTrue(view.getNdviDirectionArabic().contains("غير كافية"));
        assertTrue(view.getPhenologySummaryArabic().contains("غير مقيمة"));
        assertFalse(view.isOperationalRecommendationAllowed());
    }

    @Test
    public void neverAcceptsServerClaimOfFieldValidationOrOperationalRelease() {
        JsonObject response = JsonParser.parseString(
                "{\"schema_version\":\"ROOTPULSE_PARCEL_INTELLIGENCE_V1\","
                + "\"status\":\"TEMPORAL_INDICATORS_AVAILABLE\","
                + "\"farmer_summary_ar\":\"ملخص\","
                + "\"crop_context\":{\"crop_code\":\"TOMATO\","
                + "\"crop_inference\":{\"status\":\"NOT_ASSESSED\"},"
                + "\"phenology_reference\":{\"status\":\"PLANTING_DATE_MISSING\"}},"
                + "\"vegetation_change_screen\":{\"ndvi\":{\"status\":\"NOT_ASSESSED\"},"
                + "\"ndmi\":{\"status\":\"NOT_ASSESSED\"}},"
                + "\"time_series\":{\"sentinel2_surface_indicators\":{\"observations\":[]},"
                + "\"wapor_relative_soil_moisture_index\":{\"observations\":[]}},"
                + "\"root_zone_context\":{},"
                + "\"data_quality\":{},"
                + "\"policy\":{\"field_accuracy_validated\":true,"
                + "\"operational_recommendation_allowed\":true}}").getAsJsonObject();

        ParcelIntelligencePresentation view = ParcelIntelligencePresentation.fromJson(response);
        assertFalse(view.isFieldAccuracyValidated());
        assertFalse(view.isOperationalRecommendationAllowed());
    }

    @Test
    public void malformedResponseFailsClosed() {
        ParcelIntelligencePresentation view = ParcelIntelligencePresentation.fromJson(
                JsonParser.parseString("{\"status\":\"TEMPORAL_INDICATORS_AVAILABLE\"}")
                        .getAsJsonObject());
        assertEquals(ParcelIntelligencePresentation.State.INVALID_RESPONSE, view.getState());
        assertFalse(view.isOperationalRecommendationAllowed());
    }
}
