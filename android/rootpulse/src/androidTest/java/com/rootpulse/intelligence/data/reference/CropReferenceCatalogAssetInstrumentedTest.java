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
        assertNotNull(catalog.findCrop("TOMATO"));
        assertFalse(
                "Reference catalogue must not authorize operational recommendations",
                catalog.isOperationalUseAllowed()
        );
    }
}
