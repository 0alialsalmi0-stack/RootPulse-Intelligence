package com.rootpulse.intelligence.data.reference;

import android.content.Context;

import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import org.junit.Test;
import org.junit.runner.RunWith;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class CropReferenceCatalogAssetInstrumentedTest {

    @Test
    public void loadsBundledHadramoutCropCatalogWithoutNetwork() throws Exception {
        Context context = ApplicationProvider.getApplicationContext();

        CropReferenceCatalog catalog = CropReferenceCatalogLoader.load(
                context.getAssets(),
                "crop_reference_catalog.json"
        );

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
                assertEquals(
                        expectedHeight,
                        scenario.getCropHeightMeters().getMinimum(),
                        0.000001
                );
                assertEquals(
                        expectedHeight,
                        scenario.getCropHeightMeters().getMaximum(),
                        0.000001
                );
                return;
            }
        }
        fail("Missing tomato management scenario: " + scenarioId);
    }
}
