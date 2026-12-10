package com.rootpulse.intelligence.data.reference;

import org.junit.Test;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;

import static org.junit.Assert.*;

public class CropReferenceCatalogAssetTest {

    @Test
    public void loadsBundledHadramoutCropCatalogAndValidatesTomatoScenarios()
            throws Exception {
        String json;
        try (InputStream input = getClass().getClassLoader()
                .getResourceAsStream("crop_reference_catalog.json")) {
            assertNotNull("Bundled crop reference asset must be on test classpath", input);
            json = new String(input.readAllBytes(), StandardCharsets.UTF_8);
        }

        CropReferenceCatalog catalog = CropReferenceCatalog.fromJson(json);

        assertNotNull(catalog);
        assertFalse(catalog.getCrops().isEmpty());
        CropReferenceCatalog.CropReferenceRecord tomato =
                catalog.findCrop("TOMATO");
        assertNotNull(tomato);

        assertEquals(3, tomato.getManagementScenarios().size());
        assertScenarioHeight(tomato, "processing", 0.6);
        assertScenarioHeight(tomato, "fresh_market", 0.6);
        assertScenarioHeight(tomato, "fresh_market_trellis", 1.5);

        assertFalse(
                "Reference catalogue must not authorize operational recommendations",
                catalog.isOperationalUseAllowed()
        );
    }

    private static void assertScenarioHeight(
            CropReferenceCatalog.CropReferenceRecord crop,
            String scenarioId,
            double expectedHeight
    ) {
        for (CropReferenceCatalog.ManagementScenario scenario
                : crop.getManagementScenarios()) {
            if (scenarioId.equals(scenario.getId())) {
                assertNotNull(scenario.getCropHeightMeters());
                assertEquals(expectedHeight,
                        scenario.getCropHeightMeters().getMinimum(), 0.000001);
                assertEquals(expectedHeight,
                        scenario.getCropHeightMeters().getMaximum(), 0.000001);
                return;
            }
        }
        fail("Missing tomato management scenario: " + scenarioId);
    }
}
