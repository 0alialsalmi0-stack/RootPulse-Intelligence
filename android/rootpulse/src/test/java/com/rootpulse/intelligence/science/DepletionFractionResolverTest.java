package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.CropReferenceRecord;

import org.junit.Test;

import static org.junit.Assert.*;

public class DepletionFractionResolverTest {

    private static final String JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST\","
            + "\"region\":\"Hadramout\","
            + "\"status\":\"REFERENCE_ONLY\","
            + "\"operational_use_allowed\":false,"
            + "\"sources\":[{\"id\":\"FAO\",\"citation\":\"FAO56\"}],"
            + "\"crops\":["
            + "{\"code\":\"MAIZE\",\"name_ar\":\"ذرة\",\"name_en\":\"Maize\","
            + "\"kc_ini\":null,\"kc_mid\":null,\"kc_end\":null,"
            + "\"root_depth_m\":null,\"p_at_etc_5\":0.5,\"crop_height_m\":null,"
            + "\"sources\":[\"FAO\"]},"
            + "{\"code\":\"COCONUT\",\"name_ar\":\"نارجيل\",\"name_en\":\"Coconut\","
            + "\"kc_ini\":null,\"kc_mid\":null,\"kc_end\":null,"
            + "\"root_depth_m\":null,\"p_at_etc_5\":0.65,\"crop_height_m\":null,"
            + "\"sources\":[\"FAO\"]},"
            + "{\"code\":\"UNKNOWN\",\"name_ar\":\"مجهول\",\"name_en\":\"Unknown\","
            + "\"kc_ini\":null,\"kc_mid\":null,\"kc_end\":null,"
            + "\"root_depth_m\":null,\"p_at_etc_5\":null,\"crop_height_m\":null,"
            + "\"sources\":[\"FAO\"]}"
            + "]"
            + "}";

    private CropReferenceRecord crop(String code) {
        return CropReferenceCatalog.fromJson(JSON).findCrop(code);
    }

    @Test
    public void adjustsPForEtcAboveFiveMillimetersPerDay() {
        DepletionFractionResolver.ResolvedDepletionFraction result =
                DepletionFractionResolver.resolve(crop("MAIZE"), 6.0, null);

        assertEquals(0.50, result.getReferencePAtEtc5(), 0.000001);
        assertEquals(0.46, result.getAdjustedP(), 0.000001);
        assertFalse(result.wasClamped());
    }

    @Test
    public void adjustsPForEtcBelowFiveMillimetersPerDay() {
        DepletionFractionResolver.ResolvedDepletionFraction result =
                DepletionFractionResolver.resolve(crop("MAIZE"), 2.0, null);

        assertEquals(0.62, result.getAdjustedP(), 0.000001);
    }

    @Test
    public void clampsPAtUpperFaoLimit() {
        DepletionFractionResolver.ResolvedDepletionFraction result =
                DepletionFractionResolver.resolve(crop("COCONUT"), 1.0, null);

        assertEquals(0.81, result.getUnboundedP(), 0.000001);
        assertEquals(0.80, result.getAdjustedP(), 0.000001);
        assertTrue(result.wasClamped());
    }

    @Test
    public void clampsPAtLowerFaoLimit() {
        DepletionFractionResolver.ResolvedDepletionFraction result =
                DepletionFractionResolver.resolve(crop("MAIZE"), 16.0, null);

        assertEquals(0.06, result.getUnboundedP(), 0.000001);
        assertEquals(0.10, result.getAdjustedP(), 0.000001);
        assertTrue(result.wasClamped());
    }

    @Test
    public void acceptsZeroEtcAndAppliesTheDocumentedUpperAdjustment() {
        DepletionFractionResolver.ResolvedDepletionFraction result =
                DepletionFractionResolver.resolve(crop("MAIZE"), 0.0, null);

        assertEquals(0.70, result.getAdjustedP(), 0.000001);
        assertFalse(result.wasClamped());
    }

    @Test
    public void rejectsMissingCropSpecificP() {
        try {
            DepletionFractionResolver.resolve(crop("UNKNOWN"), 5.0, null);
            fail("Expected missing p to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("not available"));
        }
    }

    @Test
    public void rejectsInvalidEtc() {
        try {
            DepletionFractionResolver.resolve(crop("MAIZE"), -0.1, null);
            fail("Expected negative ETc to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("non-negative"));
        }
    }
}
