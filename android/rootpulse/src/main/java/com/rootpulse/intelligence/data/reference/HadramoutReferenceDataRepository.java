package com.rootpulse.intelligence.data.reference;

import android.content.res.AssetManager;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Unified offline reference-data repository for Hadramout.
 *
 * Data layers:
 * 1. Crop scientific references.
 * 2. Open environmental-data source registry.
 * 3. Agroecological zone definitions.
 *
 * This repository loads local assets only.
 * It does not claim that reference data are field measurements.
 * It does not download satellite or weather observations.
 */
public final class HadramoutReferenceDataRepository {

    public static final String CROP_ASSET =
            "crop_reference_catalog.json";

    public static final String SOURCE_REGISTRY_ASSET =
            "data_source_registry_hadramout.json";

    public static final String ZONES_ASSET =
            "hadramout_agroecological_zones.json";

    private final CropReferenceCatalog cropCatalog;
    private final JsonObject sourceRegistry;
    private final Map<String, AgroecologicalZone> zones;

    private HadramoutReferenceDataRepository(
            CropReferenceCatalog cropCatalog,
            JsonObject sourceRegistry,
            Map<String, AgroecologicalZone> zones
    ) {
        this.cropCatalog = cropCatalog;
        this.sourceRegistry = sourceRegistry.deepCopy();
        this.zones = Collections.unmodifiableMap(
                new LinkedHashMap<>(zones)
        );
    }

    /**
     * Loads all three reference layers from Android assets.
     */
    public static HadramoutReferenceDataRepository load(
            AssetManager assets
    ) throws IOException {

        if (assets == null) {
            throw new IllegalArgumentException(
                    "AssetManager is required."
            );
        }

        String cropJson = readAsset(assets, CROP_ASSET);
        String sourcesJson = readAsset(
                assets,
                SOURCE_REGISTRY_ASSET
        );
        String zonesJson = readAsset(assets, ZONES_ASSET);

        return fromJson(
                cropJson,
                sourcesJson,
                zonesJson
        );
    }

    /**
     * Builds a repository from JSON strings.
     * Also used by unit tests.
     */
    public static HadramoutReferenceDataRepository fromJson(
            String cropJson,
            String sourcesJson,
            String zonesJson
    ) {
        CropReferenceCatalog cropCatalog =
                CropReferenceCatalog.fromJson(cropJson);

        JsonObject sourceRegistry = parseObject(
                sourcesJson,
                "Source registry"
        );

        validateSourceRegistry(sourceRegistry);

        JsonObject zoneRoot = parseObject(
                zonesJson,
                "Agroecological zones"
        );

        Map<String, AgroecologicalZone> zones =
                parseZones(zoneRoot);

        return new HadramoutReferenceDataRepository(
                cropCatalog,
                sourceRegistry,
                zones
        );
    }

    public CropReferenceCatalog getCropCatalog() {
        return cropCatalog;
    }

    /**
     * Returns a defensive copy.
     */
    public JsonObject getSourceRegistry() {
        return sourceRegistry.deepCopy();
    }

    public List<AgroecologicalZone> getZones() {
        return Collections.unmodifiableList(
                new ArrayList<>(zones.values())
        );
    }

    public AgroecologicalZone findZone(String code) {
        if (code == null || code.trim().isEmpty()) {
            return null;
        }

        return zones.get(code.trim());
    }

    public int getCropCount() {
        return cropCatalog.getCrops().size();
    }

    public int getSourceCount() {
        return sourceRegistry
                .getAsJsonArray("sources")
                .size();
    }

    public int getZoneCount() {
        return zones.size();
    }

    private static String readAsset(
            AssetManager assets,
            String fileName
    ) throws IOException {

        try (
                InputStream input = assets.open(fileName);
                ByteArrayOutputStream output =
                        new ByteArrayOutputStream()
        ) {
            byte[] buffer = new byte[8192];
            int count;

            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }

            return new String(
                    output.toByteArray(),
                    StandardCharsets.UTF_8
            );
        }
    }

    private static JsonObject parseObject(
            String json,
            String label
    ) {
        if (json == null || json.trim().isEmpty()) {
            throw new IllegalArgumentException(
                    label + " JSON is empty."
            );
        }

        try {
            JsonElement element = JsonParser.parseString(json);

            if (!element.isJsonObject()) {
                throw new IllegalArgumentException(
                        label + " root must be a JSON object."
                );
            }

            return element.getAsJsonObject();

        } catch (RuntimeException exception) {
            throw new IllegalArgumentException(
                    label + " is not valid JSON.",
                    exception
            );
        }
    }

    private static void validateSourceRegistry(
            JsonObject root
    ) {
        requiredString(root, "schema_version");
        requiredString(root, "catalog_id");
        requiredString(root, "region_of_interest");
        requiredString(root, "status");

        JsonArray sources = root.getAsJsonArray("sources");

        if (sources == null || sources.size() == 0) {
            throw new IllegalArgumentException(
                    "Source registry must contain at least one source."
            );
        }

        Map<String, Boolean> seenIds = new LinkedHashMap<>();

        for (JsonElement element : sources) {
            if (element == null || !element.isJsonObject()) {
                throw new IllegalArgumentException(
                        "Every source entry must be an object."
                );
            }

            JsonObject source = element.getAsJsonObject();

            String id = requiredString(source, "id");
            requiredString(source, "provider");

            if (seenIds.put(id, Boolean.TRUE) != null) {
                throw new IllegalArgumentException(
                        "Duplicate source ID: " + id
                );
            }

            if (source.has("data")
                    && !source.get("data").isJsonNull()) {
                validateStringArray(
                        source.getAsJsonArray("data"),
                        "source data"
                );
            }

            if (source.has("limitations")
                    && !source.get("limitations").isJsonNull()) {
                validateStringArray(
                        source.getAsJsonArray("limitations"),
                        "source limitations"
                );
            }
        }
    }

    private static Map<String, AgroecologicalZone> parseZones(
            JsonObject root
    ) {
        requiredString(root, "schema_version");
        requiredString(root, "catalog_id");
        requiredString(root, "region");
        requiredString(root, "status");

        JsonArray array = root.getAsJsonArray("zones");

        if (array == null || array.size() == 0) {
            throw new IllegalArgumentException(
                    "Zones array must not be empty."
            );
        }

        Map<String, AgroecologicalZone> result =
                new LinkedHashMap<>();

        for (JsonElement element : array) {
            if (element == null || !element.isJsonObject()) {
                throw new IllegalArgumentException(
                        "Every zone must be an object."
                );
            }

            JsonObject item = element.getAsJsonObject();

            String code = requiredString(item, "code");
            String nameArabic = requiredString(item, "name_ar");
            String descriptionArabic = requiredString(
                    item,
                    "description_ar"
            );

            List<String> requiredLocalData =
                    validateStringArray(
                            item.getAsJsonArray("required_local_data"),
                            "required_local_data"
                    );

            AgroecologicalZone zone =
                    new AgroecologicalZone(
                            code,
                            nameArabic,
                            descriptionArabic,
                            requiredLocalData
                    );

            if (result.put(code, zone) != null) {
                throw new IllegalArgumentException(
                        "Duplicate zone code: " + code
                );
            }
        }

        return result;
    }

    private static List<String> validateStringArray(
            JsonArray array,
            String label
    ) {
        if (array == null) {
            throw new IllegalArgumentException(
                    label + " array is required."
            );
        }

        List<String> result = new ArrayList<>();

        for (JsonElement element : array) {
            if (element == null
                    || !element.isJsonPrimitive()
                    || !element.getAsJsonPrimitive().isString()
                    || element.getAsString().trim().isEmpty()) {
                throw new IllegalArgumentException(
                        label + " must contain non-empty strings."
                );
            }

            result.add(element.getAsString().trim());
        }

        return result;
    }

    private static String requiredString(
            JsonObject object,
            String key
    ) {
        JsonElement element = object.get(key);

        if (element == null
                || element.isJsonNull()
                || !element.isJsonPrimitive()
                || !element.getAsJsonPrimitive().isString()
                || element.getAsString().trim().isEmpty()) {
            throw new IllegalArgumentException(
                    "Missing or invalid required field: " + key
            );
        }

        return element.getAsString().trim();
    }

    /**
     * Functional agroecological grouping.
     * These are not official administrative GIS boundaries.
     */
    public static final class AgroecologicalZone {

        private final String code;
        private final String nameArabic;
        private final String descriptionArabic;
        private final List<String> requiredLocalData;

        private AgroecologicalZone(
                String code,
                String nameArabic,
                String descriptionArabic,
                List<String> requiredLocalData
        ) {
            this.code = code;
            this.nameArabic = nameArabic;
            this.descriptionArabic = descriptionArabic;

            this.requiredLocalData = Collections.unmodifiableList(
                    new ArrayList<>(requiredLocalData)
            );
        }

        public String getCode() {
            return code;
        }

        public String getNameArabic() {
            return nameArabic;
        }

        public String getDescriptionArabic() {
            return descriptionArabic;
        }

        public List<String> getRequiredLocalData() {
            return requiredLocalData;
        }
    }
}
