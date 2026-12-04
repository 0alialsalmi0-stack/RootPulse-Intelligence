package com.rootpulse.intelligence.data.reference;

import org.junit.Test;

import static org.junit.Assert.*;

public class CropReferenceCatalogTest {

    private static final String VALID_JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST_CATALOG\","
            + "\"region\":\"Hadramout, Yemen\","
            + "\"status\":\"REFERENCE_ONLY\","
            + "\"operational_use_allowed\":false,"
            + "\"sources\":[{"
            + "\"id\":\"FAO56\","
            + "\"citation\":\"FAO-56 Table 12\","
            + "\"url\":\"https://www.fao.org/\","
            + "\"scope\":\"Reference coefficients\""
            + "}],"
            + "\"crops\":[{"
            + "\"code\":\"TEST_CROP\","
            + "\"name_ar\":\"محصول اختباري\","
            + "\"name_en\":\"Test crop\","
            + "\"kc_ini\":{\"value\":0.3,\"kind\":\"group_approximation\"},"
            + "\"kc_mid\":{\"range\":[1.0,1.2],\"kind\":\"published_range\"},"
            + "\"kc_end\":null,"
            + "\"root_depth_m\":{\"min\":0.5,\"max\":1.0},"
            + "\"p_at_etc_5\":0.5,"
            + "\"crop_height_m\":null,"
            + "\"stage_durations_days\":null,"
            + "\"sources\":[\"FAO56\"],"
            + "\"notes\":\"Reference only\""
            + "}]"
            + "}";

    @Test
    public void parsesCatalogAndPreservesReferenceOnlyStatus() {
        CropReferenceCatalog catalog =
                CropReferenceCatalog.fromJson(VALID_JSON);

        assertEquals("TEST_CATALOG", catalog.getCatalogId());
        assertFalse(catalog.isOperationalUseAllowed());
        assertEquals(1, catalog.getCrops().size());
        assertEquals(1, catalog.getSources().size());
    }

    @Test
    public void preservesNullInsteadOfReplacingItWithZero() {
        CropReferenceCatalog catalog =
                CropReferenceCatalog.fromJson(VALID_JSON);

        CropReferenceCatalog.CropReferenceRecord crop =
                catalog.findCrop("TEST_CROP");

        assertNotNull(crop);
        assertNull(crop.getKcEnd());
        assertFalse(crop.hasCompleteKcTriplet());
    }

    @Test
    public void preservesPublishedRangeAndApproximationKind() {
        CropReferenceCatalog catalog =
                CropReferenceCatalog.fromJson(VALID_JSON);

        CropReferenceCatalog.CropReferenceRecord crop =
                catalog.findCrop("TEST_CROP");

        assertEquals(
                "group_approximation",
                crop.getKcInitial().getKind()
        );

        assertEquals(
                "published_range",
                crop.getKcMid().getKind()
        );

        assertEquals(
                1.0,
                crop.getKcMid().getRange().getMinimum(),
                0.000001
        );

        assertEquals(
                1.2,
                crop.getKcMid().getRange().getMaximum(),
                0.000001
        );
    }

    @Test
    public void preservesObjectMinMaxParameterRange() {
        String withHeightRange = VALID_JSON.replace(
                "\"crop_height_m\":null",
                "\"crop_height_m\":{\"min\":1.0,\"max\":2.0}"
        );

        CropReferenceCatalog catalog =
                CropReferenceCatalog.fromJson(withHeightRange);

        CropReferenceCatalog.ReferenceParameter height =
                catalog.findCrop("TEST_CROP").getCropHeightMeters();

        assertNotNull(height);
        assertNotNull(height.getRange());

        assertEquals(
                1.0,
                height.getRange().getMinimum(),
                0.000001
        );

        assertEquals(
                2.0,
                height.getRange().getMaximum(),
                0.000001
        );
    }

    @Test
    public void parsesRootDepthRange() {
        CropReferenceCatalog catalog =
                CropReferenceCatalog.fromJson(VALID_JSON);

        CropReferenceCatalog.NumericRange depth =
                catalog.findCrop("TEST_CROP").getRootDepthMeters();

        assertNotNull(depth);

        assertEquals(
                0.5,
                depth.getMinimum(),
                0.000001
        );

        assertEquals(
                1.0,
                depth.getMaximum(),
                0.000001
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsUnknownSourceReference() {
        String invalid = VALID_JSON.replace(
                "\"sources\":[\"FAO56\"]",
                "\"sources\":[\"SOURCE_DOES_NOT_EXIST\"]"
        );

        CropReferenceCatalog.fromJson(invalid);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsDuplicateCropCodes() {
        String duplicate = VALID_JSON.replace(
                "\"notes\":\"Reference only\"}]",
                "\"notes\":\"Reference only\"},{"
                + "\"code\":\"TEST_CROP\","
                + "\"name_ar\":\"مكرر\","
                + "\"name_en\":\"Duplicate\","
                + "\"sources\":[]}]"
        );

        CropReferenceCatalog.fromJson(duplicate);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsInvalidRange() {
        String invalid = VALID_JSON.replace(
                "\"range\":[1.0,1.2]",
                "\"range\":[1.2,1.0]"
        );

        CropReferenceCatalog.fromJson(invalid);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsMalformedJson() {
        CropReferenceCatalog.fromJson("{not-json");
    }
}
