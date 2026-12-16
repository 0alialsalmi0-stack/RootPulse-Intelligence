package com.rootpulse.intelligence.data.reference;

import android.content.res.AssetManager;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

/** Loads the bundled monthly crop calendar without network access. */
public final class AgriculturalCalendarCatalogLoader {
    private AgriculturalCalendarCatalogLoader() { }

    public static AgriculturalCalendarCatalog load(
            AssetManager assets, String assetFileName) throws IOException {
        if (assets == null) throw new IllegalArgumentException("AssetManager is required.");
        if (assetFileName == null || assetFileName.trim().isEmpty()) {
            throw new IllegalArgumentException("Asset filename is required.");
        }
        try (InputStream input = assets.open(assetFileName);
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
            return AgriculturalCalendarCatalog.fromJson(
                    new String(output.toByteArray(), StandardCharsets.UTF_8));
        }
    }
}
