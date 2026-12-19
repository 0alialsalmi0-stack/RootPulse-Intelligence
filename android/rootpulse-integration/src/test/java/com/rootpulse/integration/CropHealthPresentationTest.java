package com.rootpulse.integration;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.Test;

import static org.junit.Assert.*;

public final class CropHealthPresentationTest {
    @Test
    public void verifiedTrapTriggerIsReferralNotConfirmedInfestation() {
        JsonObject response = JsonParser.parseString(
                "{\"data\":{\"status\":\"VERIFIED_TRAP_SURVEILLANCE_TRIGGER\","
                + "\"referral_required\":true,"
                + "\"limitations\":[\"المصيدة تتطلب فحصًا مختصًا\"]}}").getAsJsonObject();
        CropHealthPresentation view = CropHealthPresentation.fromJson(response);
        assertEquals(CropHealthPresentation.State.REFERRAL_REQUIRED, view.getState());
        assertTrue(view.getMessageArabic().contains("لا تثبت انتشار الإصابة"));
        assertEquals(1, view.getLimitationsArabic().size());
    }

    @Test
    public void noSurveillanceTriggerDoesNotMeanAbsenceOfPest() {
        JsonObject response = JsonParser.parseString(
                "{\"status\":\"NO_VERIFIED_SURVEILLANCE_TRIGGER\","
                + "\"referral_required\":false}").getAsJsonObject();
        CropHealthPresentation view = CropHealthPresentation.fromJson(response);
        assertEquals(CropHealthPresentation.State.SURVEILLANCE_CONTEXT, view.getState());
        assertTrue(view.getMessageArabic().contains("ليست إثباتًا لوجود الإصابة أو نفيًا لها"));
    }

    @Test
    public void unconfirmedSpeciesRemainsNotAssessed() {
        JsonObject response = JsonParser.parseString(
                "{\"status\":\"NOT_ASSESSED_SPECIES_UNCONFIRMED\"}").getAsJsonObject();
        assertEquals(CropHealthPresentation.State.NOT_ASSESSED,
                CropHealthPresentation.fromJson(response).getState());
    }

    @Test
    public void outsideStudyScopeIsNotGeneralizedToOtherRegions() {
        JsonObject response = JsonParser.parseString(
                "{\"status\":\"OUTSIDE_STUDY_REGION\"}").getAsJsonObject();
        CropHealthPresentation view = CropHealthPresentation.fromJson(response);
        assertEquals(CropHealthPresentation.State.OUTSIDE_REFERENCE_SCOPE, view.getState());
        assertTrue(view.getMessageArabic().contains("لا يجوز تعميم النتيجة"));
    }

    @Test
    public void nonPestDifferentialIsNotPresentedAsConfirmedDiagnosis() {
        JsonObject response = JsonParser.parseString(
                "{\"status\":\"NON_PEST_AGRONOMIC_DIFFERENTIAL\"}").getAsJsonObject();
        assertEquals(CropHealthPresentation.State.DIFFERENTIAL_CONTEXT,
                CropHealthPresentation.fromJson(response).getState());
    }
}
