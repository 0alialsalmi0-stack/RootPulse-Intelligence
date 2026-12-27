package com.rootpulse.integration;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.Test;

import static org.junit.Assert.*;

public final class EvidenceSnapshotPresentationTest {
    @Test
    public void completeEvidenceSnapshotShowsPersistedSourceStatuses() {
        JsonObject response = JsonParser.parseString(
                "{\"snapshot_id\":\"snapshot-1\",\"status\":\"COMPLETE\",\"persistence\":\"POSTGRESQL\","
                + "\"assessment_date\":\"2026-12-27\","
                + "\"source_statuses\":{\"weather\":\"AVAILABLE\","
                + "\"sentinel2\":\"AVAILABLE\"},"
                + "\"operational_recommendation_allowed\":false}")
                .getAsJsonObject();

        EvidenceSnapshotPresentation view =
                EvidenceSnapshotPresentation.fromJson(response);

        assertEquals(EvidenceSnapshotPresentation.State.COMPLETE, view.getState());
        assertEquals("snapshot-1", view.getSnapshotId());
        assertEquals("2026-12-27", view.getAssessmentDate());
        assertEquals(2, view.getSourceSummariesArabic().size());
        assertTrue(view.getSourceSummariesArabic().toString().contains("الطقس: متاح"));
        assertTrue(view.getMessageArabic().contains("حُفظ"));
    }

    @Test
    public void partialSnapshotDistinguishesUnavailableAndInvalidSourceData() {
        JsonObject response = JsonParser.parseString(
                "{\"snapshot_id\":\"snapshot-2\",\"status\":\"PARTIAL\",\"persistence\":\"POSTGRESQL\","
                + "\"source_statuses\":{\"weather\":\"AVAILABLE\","
                + "\"sentinel2\":\"NO_VALID_DATA\",\"wapor\":\"UNAVAILABLE\"},"
                + "\"operational_recommendation_allowed\":false}")
                .getAsJsonObject();

        EvidenceSnapshotPresentation view =
                EvidenceSnapshotPresentation.fromJson(response);

        assertEquals(EvidenceSnapshotPresentation.State.PARTIAL, view.getState());
        assertTrue(view.getSourceSummariesArabic().toString()
                .contains("Sentinel-2: لا توجد بيانات صالحة"));
        assertTrue(view.getSourceSummariesArabic().toString()
                .contains("WaPOR: غير متاح"));
    }

    @Test
    public void failedSnapshotWithNoSourcesIsAValidSavedAttempt() {
        JsonObject response = JsonParser.parseString(
                "{\"snapshot_id\":\"snapshot-3\",\"status\":\"FAILED\",\"persistence\":\"POSTGRESQL\","
                + "\"source_statuses\":{},\"error_code\":\"COLLECTION_FAILED\","
                + "\"operational_recommendation_allowed\":false}")
                .getAsJsonObject();

        EvidenceSnapshotPresentation view =
                EvidenceSnapshotPresentation.fromJson(response);

        assertEquals(EvidenceSnapshotPresentation.State.FAILED, view.getState());
        assertTrue(view.getSourceSummariesArabic().isEmpty());
        assertEquals("COLLECTION_FAILED", view.getErrorCode());
    }

    @Test
    public void malformedOrUnknownSnapshotResponseFailsClosed() {
        JsonObject noId = JsonParser.parseString(
                "{\"status\":\"COMPLETE\",\"source_statuses\":{}}").getAsJsonObject();
        JsonObject unknown = JsonParser.parseString(
                "{\"snapshot_id\":\"snapshot-4\",\"status\":\"SUCCESS\","
                + "\"source_statuses\":{},\"persistence\":\"POSTGRESQL\","
                + "\"operational_recommendation_allowed\":false}").getAsJsonObject();

        assertEquals(EvidenceSnapshotPresentation.State.INVALID_RESPONSE,
                EvidenceSnapshotPresentation.fromJson(noId).getState());
        assertEquals(EvidenceSnapshotPresentation.State.INVALID_RESPONSE,
                EvidenceSnapshotPresentation.fromJson(unknown).getState());
    }

    @Test
    public void rejectsSnapshotsWithoutDatabasePersistenceOrWithRecommendationEnabled() {
        JsonObject notPersisted = JsonParser.parseString(
                "{\"snapshot_id\":\"snapshot-6\",\"status\":\"COMPLETE\","
                + "\"source_statuses\":{},"
                + "\"operational_recommendation_allowed\":false}")
                .getAsJsonObject();
        JsonObject unsafeFlag = JsonParser.parseString(
                "{\"snapshot_id\":\"snapshot-7\",\"status\":\"COMPLETE\","
                + "\"persistence\":\"POSTGRESQL\",\"source_statuses\":{},"
                + "\"operational_recommendation_allowed\":true}")
                .getAsJsonObject();

        assertEquals(EvidenceSnapshotPresentation.State.INVALID_RESPONSE,
                EvidenceSnapshotPresentation.fromJson(notPersisted).getState());
        assertEquals(EvidenceSnapshotPresentation.State.INVALID_RESPONSE,
                EvidenceSnapshotPresentation.fromJson(unsafeFlag).getState());
    }

    @Test
    public void nonStringSourceStatusFailsClosed() {
        JsonObject response = JsonParser.parseString(
                "{\"snapshot_id\":\"snapshot-5\",\"status\":\"PARTIAL\","
                + "\"source_statuses\":{\"weather\":true},\"persistence\":\"POSTGRESQL\","
                + "\"operational_recommendation_allowed\":false}").getAsJsonObject();

        assertEquals(EvidenceSnapshotPresentation.State.INVALID_RESPONSE,
                EvidenceSnapshotPresentation.fromJson(response).getState());
    }
}
