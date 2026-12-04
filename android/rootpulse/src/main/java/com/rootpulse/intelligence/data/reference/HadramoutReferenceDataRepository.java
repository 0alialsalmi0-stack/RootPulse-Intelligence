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
 * Loads:
 * 1. Crop scientific references.
 * 2. Open environmental-data source registry.
 * 3. Agroecological zones.
 * 4. Soil reference catalog.
 * 5. Irrigation reference catalog.
 *
 * This repository loads local assets only.
 * It does not download remote observations.
 * It does not convert reference values into field measurements.
 */
public final class HadramoutReferenceDataRepository {

    public static final String CROP_ASSET =
            "crop_reference_catalog.json";

    public static final String SOURCE_REGISTRY_ASSET =
            "data_source_registry_hadramout.json";

    public static final String ZONES_ASSET =
            "hadramout_agroecological_zones.json";

    public static final String SOIL_ASSET =
            "soil_reference_catalog.json";

    public static final String IRRIGATION_ASSET =
            "irrigation_reference_catalog.json";

    private final CropReferenceCatalog cropCatalog;
    private final JsonObject sourceRegistry;
    private final Map<String, AgroecologicalZone> zones;
    private final JsonObject soilCatalog;
    private final JsonObject irrigationCatalog;

    private HadramoutReferenceDataRepository(
            CropReferenceCatalog cropCatalog,
            JsonObject sourceRegistry,
            Map<String, AgroecologicalZone> zones,
            JsonObject soilCatalog,
            JsonObject irrigationCatalog
    ) {
        this.cropCatalog = cropCatalog;
        this.sourceRegistry = sourceRegistry.deepCopy();

        this.zones = Collections.unmodifiableMap(
                new LinkedHashMap<>(zones)
        );

        this.soilCatalog = soilCatalog.deepCopy();
        this.irrigationCatalog = irrigationCatalog.deepCopy();
    }

    /**
     * Loads all five reference layers from Android assets.
     */
    public static HadramoutReferenceDataRepository load(
            AssetManager assets
    ) throws IOException {

        if (assets == null) {
            throw new IllegalArgumentException(
                    "AssetManager is required."
            );
        }

        return fromJson(
                readAsset(assets, CROP_ASSET),
                readAsset(assets, SOURCE_REGISTRY_ASSET),
                readAsset(assets, ZONES_ASSET),
                readAsset(assets, SOIL_ASSET),
                readAsset(assets, IRRIGATION_ASSET)
        );
    }

    /**
     * Creates a repository from five JSON documents.
     * This method is also used by unit tests.
     */
    public static HadramoutReferenceDataRepository fromJson(
            String cropJson,
            String sourcesJson,
            String zonesJson,
            String soilJson,
            String irrigationJson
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

        JsonObject soilCatalog = parseObject(
                soilJson,
                "Soil reference catalog"
        );

        validateReferenceCatalog(
                soilCatalog,
                "soil_classes",
                "Soil reference catalog"
        );

        JsonObject irrigationCatalog = parseObject(
                irrigationJson,
                "Irrigation reference catalog"
        );

        validateReferenceCatalog(
                irrigationCatalog,
                "irrigation_methods",
                "Irrigation reference catalog"
        );

        return new HadramoutReferenceDataRepository(
                cropCatalog,
                sourceRegistry,
                zones,
                soilCatalog,
                irrigationCatalog
        );
    }

    public CropReferenceCatalog getCropCatalog() {
        return cropCatalog;
    }

    public JsonObject getSourceRegistry() {
        return sourceRegistry.deepCopy();
    }

    public JsonObject getSoilCatalog() {
        return soilCatalog.deepCopy();
    }

    public JsonObject getIrrigationCatalog() {
        return irrigationCatalog.deepCopy();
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

    public int getSoilClassCount() {
        return soilCatalog
                .getAsJsonArray("soil_classes")
                .size();
    }

    public int getIrrigationMethodCount() {
        return irrigationCatalog
                .getAsJsonArray("irrigation_methods")
                .size();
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

        JsonArray sources = requiredArray(root, "sources");

        if (sources.size() == 0) {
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

            validateOptionalStringArray(
                    source,
                    "data"
            );

            validateOptionalStringArray(
                    source,
                    "limitations"
            );
        }
    }

    private static void validateReferenceCatalog(
            JsonObject root,
            String entriesKey,
            String label
    ) {
        requiredString(root, "schema_version");
        requiredString(root, "catalog_id");
        requiredString(root, "region");
        requiredString(root, "status");

        JsonArray entries = requiredArray(root, entriesKey);

        if (entries.size() == 0) {
            throw new IllegalArgumentException(
                    label + " must contain at least one entry."
            );
        }

        Map<String, Boolean> seenCodes = new LinkedHashMap<>();

        for (JsonElement element : entries) {
            if (element == null || !element.isJsonObject()) {
                throw new IllegalArgumentException(
                        label + " entries must be objects."
                );
            }

            JsonObject item = element.getAsJsonObject();

            String code = requiredString(item, "code");
            requiredString(item, "name_ar");

            if (seenCodes.put(code, Boolean.TRUE) != null) {
                throw new IllegalArgumentException(
                        label + " contains duplicate code: " + code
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

        JsonArray array = requiredArray(root, "zones");

        if (array.size() == 0) {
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
                            requiredArray(
                                    item,
                                    "required_local_data"
                            ),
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

    private static JsonArray requiredArray(
            JsonObject object,
            String key
    ) {
        JsonElement element = object.get(key);

        if (element == null || !element.isJsonArray()) {
            throw new IllegalArgumentException(
                    "Missing or invalid array: " + key
            );
        }

        return element.getAsJsonArray();
    }

    private static void validateOptionalStringArray(
            JsonObject object,
            String key
    ) {
        if (!object.has(key) || object.get(key).isJsonNull()) {
            return;
        }

        if (!object.get(key).isJsonArray()) {
            throw new IllegalArgumentException(
                    key + " must be an array."
            );
        }

        validateStringArray(
                object.getAsJsonArray(key),
                key
        );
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
