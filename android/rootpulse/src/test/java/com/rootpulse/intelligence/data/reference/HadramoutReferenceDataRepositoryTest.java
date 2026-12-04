package com.rootpulse.intelligence.data.reference;

import com.google.gson.JsonObject;

import org.junit.Test;

import static org.junit.Assert.*;

public class HadramoutReferenceDataRepositoryTest {

    private static final String CROP_JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST_CROPS\","
            + "\"region\":\"Hadramout, Yemen\","
            + "\"status\":\"REFERENCE_ONLY\","
            + "\"operational_use_allowed\":false,"
            + "\"sources\":[],"
            + "\"crops\":[{"
            + "\"code\":\"TEST_CROP\","
            + "\"name_ar\":\"محصول اختباري\","
            + "\"name_en\":\"Test crop\","
            + "\"kc_ini\":null,"
            + "\"kc_mid\":null,"
            + "\"kc_end\":null,"
            + "\"root_depth_m\":null,"
            + "\"p_at_etc_5\":null,"
            + "\"crop_height_m\":null,"
            + "\"stage_durations_days\":null,"
            + "\"sources\":[],"
            + "\"notes\":\"Reference only\""
            + "}]"
            + "}";

    private static final String SOURCES_JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST_SOURCES\","
            + "\"region_of_interest\":\"Hadramout, Yemen\","
            + "\"status\":\"TEST\","
            + "\"sources\":[{"
            + "\"id\":\"TEST_SOURCE\","
            + "\"provider\":\"Test provider\","
            + "\"data\":[\"temperature\"],"
            + "\"limitations\":[\"Test limitation\"]"
            + "}]"
            + "}";

    private static final String ZONES_JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST_ZONES\","
            + "\"region\":\"Hadramout, Yemen\","
            + "\"status\":\"TEST\","
            + "\"zones\":[{"
            + "\"code\":\"TEST_ZONE\","
            + "\"name_ar\":\"منطقة اختبارية\","
            + "\"description_ar\":\"وصف اختباري\","
            + "\"required_local_data\":[\"soil_texture\"]"
            + "}]"
            + "}";

    private static final String SOIL_JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST_SOIL\","
            + "\"region\":\"Hadramout, Yemen\","
            + "\"status\":\"REFERENCE_ONLY\","
            + "\"soil_classes\":[{"
            + "\"code\":\"SANDY_LOAM\","
            + "\"name_ar\":\"مزيج رملي\""
            + "}]"
            + "}";

    private static final String IRRIGATION_JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST_IRRIGATION\","
            + "\"region\":\"Hadramout, Yemen\","
            + "\"status\":\"REFERENCE_ONLY\","
            + "\"irrigation_methods\":[{"
            + "\"code\":\"SPATE_SURFACE\","
            + "\"name_ar\":\"الري بالسيول\""
            + "}]"
            + "}";

    private HadramoutReferenceDataRepository createRepository() {
        return HadramoutReferenceDataRepository.fromJson(
                CROP_JSON,
                SOURCES_JSON,
                ZONES_JSON,
                SOIL_JSON,
                IRRIGATION_JSON
        );
    }

    @Test
    public void loadsAllFiveReferenceLayers() {
        HadramoutReferenceDataRepository repository =
                createRepository();

        assertEquals(1, repository.getCropCount());
        assertEquals(1, repository.getSourceCount());
        assertEquals(1, repository.getZoneCount());
        assertEquals(1, repository.getSoilClassCount());
        assertEquals(1, repository.getIrrigationMethodCount());
    }

    @Test
    public void findsCropFromUnifiedRepository() {
        HadramoutReferenceDataRepository repository =
                createRepository();

        assertNotNull(
                repository.getCropCatalog().findCrop("TEST_CROP")
        );
    }

    @Test
    public void findsAgroecologicalZoneByCode() {
        HadramoutReferenceDataRepository repository =
                createRepository();

        HadramoutReferenceDataRepository.AgroecologicalZone zone =
                repository.findZone("TEST_ZONE");

        assertNotNull(zone);
        assertEquals("منطقة اختبارية", zone.getNameArabic());
        assertEquals(
                "soil_texture",
                zone.getRequiredLocalData().get(0)
        );
    }

    @Test
    public void unknownZoneReturnsNull() {
        assertNull(createRepository().findZone("UNKNOWN_ZONE"));
    }

    @Test
    public void sourceRegistryIsReturnedAsDefensiveCopy() {
        HadramoutReferenceDataRepository repository =
                createRepository();

        JsonObject externalCopy =
                repository.getSourceRegistry();

        externalCopy.addProperty(
                "status",
                "MODIFIED_EXTERNALLY"
        );

        assertEquals(
                "TEST",
                repository.getSourceRegistry()
                        .get("status")
                        .getAsString()
        );
    }

    @Test
    public void soilCatalogIsReturnedAsDefensiveCopy() {
        HadramoutReferenceDataRepository repository =
                createRepository();

        JsonObject externalCopy =
                repository.getSoilCatalog();

        externalCopy.addProperty(
                "status",
                "MODIFIED_EXTERNALLY"
        );

        assertEquals(
                "REFERENCE_ONLY",
                repository.getSoilCatalog()
                        .get("status")
                        .getAsString()
        );
    }

    @Test
    public void irrigationCatalogIsReturnedAsDefensiveCopy() {
        HadramoutReferenceDataRepository repository =
                createRepository();

        JsonObject externalCopy =
                repository.getIrrigationCatalog();

        externalCopy.addProperty(
                "status",
                "MODIFIED_EXTERNALLY"
        );

        assertEquals(
                "REFERENCE_ONLY",
                repository.getIrrigationCatalog()
                        .get("status")
                        .getAsString()
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsDuplicateSourceIds() {
        String duplicateSources = SOURCES_JSON.replace(
                "\"limitations\":[\"Test limitation\"]}]",
                "\"limitations\":[\"Test limitation\"]},{"
                + "\"id\":\"TEST_SOURCE\","
                + "\"provider\":\"Another provider\"}]"
        );

        HadramoutReferenceDataRepository.fromJson(
                CROP_JSON,
                duplicateSources,
                ZONES_JSON,
                SOIL_JSON,
                IRRIGATION_JSON
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsDuplicateSoilCodes() {
        String duplicateSoil = SOIL_JSON.replace(
                "\"name_ar\":\"مزيج رملي\"}]",
                "\"name_ar\":\"مزيج رملي\"},{"
                + "\"code\":\"SANDY_LOAM\","
                + "\"name_ar\":\"مكرر\"}]"
        );

        HadramoutReferenceDataRepository.fromJson(
                CROP_JSON,
                SOURCES_JSON,
                ZONES_JSON,
                duplicateSoil,
                IRRIGATION_JSON
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsDuplicateIrrigationCodes() {
        String duplicateIrrigation = IRRIGATION_JSON.replace(
                "\"name_ar\":\"الري بالسيول\"}]",
                "\"name_ar\":\"الري بالسيول\"},{"
                + "\"code\":\"SPATE_SURFACE\","
                + "\"name_ar\":\"مكرر\"}]"
        );

        HadramoutReferenceDataRepository.fromJson(
                CROP_JSON,
                SOURCES_JSON,
                ZONES_JSON,
                SOIL_JSON,
                duplicateIrrigation
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsMalformedZoneJson() {
        HadramoutReferenceDataRepository.fromJson(
                CROP_JSON,
                SOURCES_JSON,
                "{invalid-json",
                SOIL_JSON,
                IRRIGATION_JSON
        );
    }
}
