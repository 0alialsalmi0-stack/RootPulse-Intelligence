package com.rootpulse.intelligence.data.reference;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Reads scientific crop references without converting them into
 * operational crop profiles.
 *
 * Missing values remain null.
 * Published ranges remain ranges.
 * Reference types and conditions are preserved.
 */
public final class CropReferenceCatalog {

    private final String schemaVersion;
    private final String catalogId;
    private final String region;
    private final String status;
    private final boolean operationalUseAllowed;
    private final Map<String, SourceReference> sources;
    private final Map<String, CropReferenceRecord> crops;

    private CropReferenceCatalog(
            String schemaVersion,
            String catalogId,
            String region,
            String status,
            boolean operationalUseAllowed,
            Map<String, SourceReference> sources,
            Map<String, CropReferenceRecord> crops
    ) {
        this.schemaVersion = schemaVersion;
        this.catalogId = catalogId;
        this.region = region;
        this.status = status;
        this.operationalUseAllowed = operationalUseAllowed;
        this.sources = Collections.unmodifiableMap(
                new LinkedHashMap<>(sources)
        );
        this.crops = Collections.unmodifiableMap(
                new LinkedHashMap<>(crops)
        );
    }

    public static CropReferenceCatalog fromJson(String json) {
        if (json == null || json.trim().isEmpty()) {
            throw new IllegalArgumentException("Catalog JSON is empty.");
        }

        final JsonObject root;
        try {
            JsonElement parsed = JsonParser.parseString(json);
            if (!parsed.isJsonObject()) {
                throw new IllegalArgumentException(
                        "Catalog root must be a JSON object."
                );
            }
            root = parsed.getAsJsonObject();
        } catch (RuntimeException exception) {
            throw new IllegalArgumentException(
                    "Catalog is not a valid JSON object.", exception
            );
        }

        String schemaVersion = requiredString(root, "schema_version");
        String catalogId = requiredString(root, "catalog_id");
        String region = requiredString(root, "region");
        String status = requiredString(root, "status");
        boolean operationalUseAllowed =
                requiredBoolean(root, "operational_use_allowed");

        Map<String, SourceReference> sources =
                parseSources(root.getAsJsonArray("sources"));

        Map<String, CropReferenceRecord> crops =
                parseCrops(root.getAsJsonArray("crops"), sources);

        if (crops.isEmpty()) {
            throw new IllegalArgumentException(
                    "Catalog must contain at least one crop."
            );
        }

        return new CropReferenceCatalog(
                schemaVersion,
                catalogId,
                region,
                status,
                operationalUseAllowed,
                sources,
                crops
        );
    }

    private static Map<String, SourceReference> parseSources(
            JsonArray array
    ) {
        if (array == null) {
            throw new IllegalArgumentException(
                    "Catalog sources array is required."
            );
        }

        Map<String, SourceReference> result = new LinkedHashMap<>();

        for (JsonElement element : array) {
            if (element == null || !element.isJsonObject()) {
                throw new IllegalArgumentException(
                        "Every source entry must be an object."
                );
            }

            JsonObject item = element.getAsJsonObject();

            SourceReference source = new SourceReference(
                    requiredString(item, "id"),
                    requiredString(item, "citation"),
                    optionalString(item, "url"),
                    optionalString(item, "scope")
            );

            if (result.put(source.id, source) != null) {
                throw new IllegalArgumentException(
                        "Duplicate source id: " + source.id
                );
            }
        }

        return result;
    }

    private static Map<String, CropReferenceRecord> parseCrops(
            JsonArray array,
            Map<String, SourceReference> sources
    ) {
        if (array == null) {
            throw new IllegalArgumentException(
                    "Catalog crops array is required."
            );
        }

        Map<String, CropReferenceRecord> result = new LinkedHashMap<>();

        for (JsonElement element : array) {
            if (element == null || !element.isJsonObject()) {
                throw new IllegalArgumentException(
                        "Every crop entry must be an object."
                );
            }

            JsonObject item = element.getAsJsonObject();
            String code = requiredString(item, "code");

            List<String> sourceIds =
                    stringList(item.getAsJsonArray("sources"));

            for (String sourceId : sourceIds) {
                if (!sources.containsKey(sourceId)) {
                    throw new IllegalArgumentException(
                            "Crop " + code
                                    + " references unknown source "
                                    + sourceId
                    );
                }
            }

            CropReferenceRecord crop = new CropReferenceRecord(
                    code,
                    requiredString(item, "name_ar"),
                    requiredString(item, "name_en"),
                    ReferenceParameter.from(item.get("kc_ini")),
                    ReferenceParameter.from(item.get("kc_mid")),
                    ReferenceParameter.from(item.get("kc_end")),
                    NumericRange.from(item.get("root_depth_m")),
                    ReferenceParameter.from(item.get("p_at_etc_5")),
                    ReferenceParameter.from(item.get("crop_height_m")),
                    sourceIds,
                    optionalString(item, "notes"),
                    parseManagementScenarios(
                            item.getAsJsonArray("management_scenarios"),
                            sources
                    ),
                    item.has("stage_durations_days")
                            && !item.get("stage_durations_days").isJsonNull()
            );

            if (result.put(code, crop) != null) {
                throw new IllegalArgumentException(
                        "Duplicate crop code: " + code
                );
            }
        }

        return result;
    }

    private static List<ManagementScenario> parseManagementScenarios(
            JsonArray array,
            Map<String, SourceReference> sources
    ) {
        if (array == null) {
            return Collections.emptyList();
        }

        List<ManagementScenario> result = new ArrayList<>();

        for (JsonElement element : array) {
            if (element == null || !element.isJsonObject()) {
                throw new IllegalArgumentException(
                        "Every management scenario must be an object."
                );
            }

            JsonObject item = element.getAsJsonObject();
            String sourceId = requiredString(item, "source_id");

            if (!sources.containsKey(sourceId)) {
                throw new IllegalArgumentException(
                        "Management scenario references unknown source "
                                + sourceId
                );
            }

            result.add(new ManagementScenario(
                    requiredString(item, "id"),
                    requiredString(item, "label"),
                    requiredString(item, "conditions"),
                    ReferenceParameter.from(item.get("kc_ini")),
                    ReferenceParameter.from(item.get("kc_mid")),
                    ReferenceParameter.from(item.get("kc_end")),
                    NumericRange.from(item.get("ground_cover_fraction")),
                    NumericRange.from(item.get("crop_height_m")),
                    NumericRange.from(item.get("plant_density_per_ha")),
                    NumericRange.from(item.get("plant_age_years")),
                    sourceId
            ));
        }

        return result;
    }

    private static List<String> stringList(JsonArray array) {
        if (array == null) {
            return Collections.emptyList();
        }

        List<String> result = new ArrayList<>();

        for (JsonElement element : array) {
            if (element == null || element.isJsonNull()
                    || !element.isJsonPrimitive()
                    || !element.getAsJsonPrimitive().isString()) {
                throw new IllegalArgumentException(
                        "Expected string array."
                );
            }
            result.add(element.getAsString());
        }

        return result;
    }

    private static String requiredString(
            JsonObject object,
            String key
    ) {
        JsonElement value = object.get(key);

        if (value == null || value.isJsonNull()
                || !value.isJsonPrimitive()
                || !value.getAsJsonPrimitive().isString()
                || value.getAsString().trim().isEmpty()) {
            throw new IllegalArgumentException(
                    "Required non-empty string is missing: " + key
            );
        }

        return value.getAsString().trim();
    }

    private static String optionalString(
            JsonObject object,
            String key
    ) {
        JsonElement value = object.get(key);

        if (value == null || value.isJsonNull()) {
            return "";
        }

        if (!value.isJsonPrimitive()
                || !value.getAsJsonPrimitive().isString()) {
            throw new IllegalArgumentException(
                    "Expected string for field: " + key
            );
        }

        return value.getAsString().trim();
    }

    private static boolean requiredBoolean(
            JsonObject object,
            String key
    ) {
        JsonElement value = object.get(key);

        if (value == null || value.isJsonNull()
                || !value.isJsonPrimitive()
                || !value.getAsJsonPrimitive().isBoolean()) {
            throw new IllegalArgumentException(
                    "Required boolean is missing: " + key
            );
        }

        return value.getAsBoolean();
    }

    public String getSchemaVersion() {
        return schemaVersion;
    }

    public String getCatalogId() {
        return catalogId;
    }

    public String getRegion() {
        return region;
    }

    public String getStatus() {
        return status;
    }

    public boolean isOperationalUseAllowed() {
        return operationalUseAllowed;
    }

    public Map<String, SourceReference> getSources() {
        return sources;
    }

    public Map<String, CropReferenceRecord> getCrops() {
        return crops;
    }

    public CropReferenceRecord findCrop(String cropCode) {
        if (cropCode == null) {
            return null;
        }
        return crops.get(cropCode.trim());
    }

    public static final class SourceReference {
        private final String id;
        private final String citation;
        private final String url;
        private final String scope;

        private SourceReference(
                String id,
                String citation,
                String url,
                String scope
        ) {
            this.id = id;
            this.citation = citation;
            this.url = url;
            this.scope = scope;
        }

        public String getId() {
            return id;
        }

        public String getCitation() {
            return citation;
        }

        public String getUrl() {
            return url;
        }

        public String getScope() {
            return scope;
        }
    }

    public static final class CropReferenceRecord {
        private final String code;
        private final String nameArabic;
        private final String nameEnglish;
        private final ReferenceParameter kcInitial;
        private final ReferenceParameter kcMid;
        private final ReferenceParameter kcEnd;
        private final NumericRange rootDepthMeters;
        private final ReferenceParameter depletionFractionAtEtc5;
        private final ReferenceParameter cropHeightMeters;
        private final List<String> sourceIds;
        private final String notes;
        private final List<ManagementScenario> managementScenarios;
        private final boolean stageDurationsPresent;

        private CropReferenceRecord(
                String code,
                String nameArabic,
                String nameEnglish,
                ReferenceParameter kcInitial,
                ReferenceParameter kcMid,
                ReferenceParameter kcEnd,
                NumericRange rootDepthMeters,
                ReferenceParameter depletionFractionAtEtc5,
                ReferenceParameter cropHeightMeters,
                List<String> sourceIds,
                String notes,
                List<ManagementScenario> managementScenarios,
                boolean stageDurationsPresent
        ) {
            this.code = code;
            this.nameArabic = nameArabic;
            this.nameEnglish = nameEnglish;
            this.kcInitial = kcInitial;
            this.kcMid = kcMid;
            this.kcEnd = kcEnd;
            this.rootDepthMeters = rootDepthMeters;
            this.depletionFractionAtEtc5 =
                    depletionFractionAtEtc5;
            this.cropHeightMeters = cropHeightMeters;
            this.sourceIds = Collections.unmodifiableList(
                    new ArrayList<>(sourceIds)
            );
            this.notes = notes;
            this.managementScenarios = Collections.unmodifiableList(
                    new ArrayList<>(managementScenarios)
            );
            this.stageDurationsPresent = stageDurationsPresent;
        }

        public String getCode() {
            return code;
        }

        public String getNameArabic() {
            return nameArabic;
        }

        public String getNameEnglish() {
            return nameEnglish;
        }

        public ReferenceParameter getKcInitial() {
            return kcInitial;
        }

        public ReferenceParameter getKcMid() {
            return kcMid;
        }

        public ReferenceParameter getKcEnd() {
            return kcEnd;
        }

        public NumericRange getRootDepthMeters() {
            return rootDepthMeters;
        }

        public ReferenceParameter getDepletionFractionAtEtc5() {
            return depletionFractionAtEtc5;
        }

        public ReferenceParameter getCropHeightMeters() {
            return cropHeightMeters;
        }

        public List<String> getSourceIds() {
            return sourceIds;
        }

        public String getNotes() {
            return notes;
        }

        public List<ManagementScenario> getManagementScenarios() {
            return managementScenarios;
        }

        public boolean hasStageDurations() {
            return stageDurationsPresent;
        }

        public boolean hasCompleteKcTriplet() {
            return kcInitial != null
                    && kcInitial.hasSingleValue()
                    && kcMid != null
                    && kcMid.hasSingleValue()
                    && kcEnd != null
                    && kcEnd.hasSingleValue();
        }
    }

    /**
     * A published crop-management variant. Values are not selected
     * automatically; the caller must match the observed field conditions.
     */
    public static final class ManagementScenario {
        private final String id;
        private final String label;
        private final String conditions;
        private final ReferenceParameter kcInitial;
        private final ReferenceParameter kcMid;
        private final ReferenceParameter kcEnd;
        private final NumericRange groundCoverFraction;
        private final NumericRange cropHeightMeters;
        private final NumericRange plantDensityPerHa;
        private final NumericRange plantAgeYears;
        private final String sourceId;

        private ManagementScenario(
                String id,
                String label,
                String conditions,
                ReferenceParameter kcInitial,
                ReferenceParameter kcMid,
                ReferenceParameter kcEnd,
                NumericRange groundCoverFraction,
                NumericRange cropHeightMeters,
                NumericRange plantDensityPerHa,
                NumericRange plantAgeYears,
                String sourceId
        ) {
            this.id = id;
            this.label = label;
            this.conditions = conditions;
            this.kcInitial = kcInitial;
            this.kcMid = kcMid;
            this.kcEnd = kcEnd;
            this.groundCoverFraction = groundCoverFraction;
            this.cropHeightMeters = cropHeightMeters;
            this.plantDensityPerHa = plantDensityPerHa;
            this.plantAgeYears = plantAgeYears;
            this.sourceId = sourceId;
        }

        public String getId() { return id; }
        public String getLabel() { return label; }
        public String getConditions() { return conditions; }
        public ReferenceParameter getKcInitial() { return kcInitial; }
        public ReferenceParameter getKcMid() { return kcMid; }
        public ReferenceParameter getKcEnd() { return kcEnd; }
        public NumericRange getGroundCoverFraction() { return groundCoverFraction; }
        public NumericRange getCropHeightMeters() { return cropHeightMeters; }
        public NumericRange getPlantDensityPerHa() { return plantDensityPerHa; }
        public NumericRange getPlantAgeYears() { return plantAgeYears; }
        public String getSourceId() { return sourceId; }
    }

    public static final class ReferenceParameter {
        private final Double value;
        private final NumericRange range;
        private final List<Double> values;
        private final String kind;
        private final List<String> labels;
        private final String condition;
        private final ReferenceParameter alternative;

        private ReferenceParameter(
                Double value,
                NumericRange range,
                List<Double> values,
                String kind,
                List<String> labels,
                String condition,
                ReferenceParameter alternative
        ) {
            this.value = value;
            this.range = range;
            this.values = Collections.unmodifiableList(
                    new ArrayList<>(values)
            );
            this.kind = kind;
            this.labels = Collections.unmodifiableList(
                    new ArrayList<>(labels)
            );
            this.condition = condition;
            this.alternative = alternative;
        }

        private static ReferenceParameter from(JsonElement element) {
            if (element == null || element.isJsonNull()) {
                return null;
            }

            if (element.isJsonPrimitive()
                    && element.getAsJsonPrimitive().isNumber()) {
                return new ReferenceParameter(
                        finiteNumber(element, "parameter"),
                        null,
                        Collections.<Double>emptyList(),
                        "unspecified",
                        Collections.<String>emptyList(),
                        "",
                        null
                );
            }

            if (!element.isJsonObject()) {
                throw new IllegalArgumentException(
                        "Reference parameter must be a number, object or null."
                );
            }

            JsonObject object = element.getAsJsonObject();

            Double value = object.has("value")
                    && !object.get("value").isJsonNull()
                    ? finiteNumber(object.get("value"), "value")
                    : null;

            NumericRange range = null;

            if (object.has("range")
                    && !object.get("range").isJsonNull()) {
                JsonArray pair = object.getAsJsonArray("range");

                if (pair.size() != 2) {
                    throw new IllegalArgumentException(
                            "A parameter range must contain exactly 2 values."
                    );
                }

                range = new NumericRange(
                        finiteNumber(pair.get(0), "range minimum"),
                        finiteNumber(pair.get(1), "range maximum")
                );
            } else if (object.has("min")
                    && object.has("max")
                    && !object.get("min").isJsonNull()
                    && !object.get("max").isJsonNull()) {
                range = new NumericRange(
                        finiteNumber(object.get("min"), "minimum"),
                        finiteNumber(object.get("max"), "maximum")
                );
            }

            List<Double> values = new ArrayList<>();

            if (object.has("values")
                    && !object.get("values").isJsonNull()) {
                for (JsonElement item
                        : object.getAsJsonArray("values")) {
                    values.add(finiteNumber(item, "values[]"));
                }
            }

            List<String> labels = stringList(
                    object.has("labels")
                            && object.get("labels").isJsonArray()
                            ? object.getAsJsonArray("labels")
                            : null
            );

            ReferenceParameter alternative =
                    object.has("alternative")
                            ? from(object.get("alternative"))
                            : null;

            return new ReferenceParameter(
                    value,
                    range,
                    values,
                    optionalString(object, "kind"),
                    labels,
                    optionalString(object, "condition"),
                    alternative
            );
        }

        public Double getValue() {
            return value;
        }

        public NumericRange getRange() {
            return range;
        }

        public List<Double> getValues() {
            return values;
        }

        public String getKind() {
            return kind;
        }

        public List<String> getLabels() {
            return labels;
        }

        public String getCondition() {
            return condition;
        }

        public ReferenceParameter getAlternative() {
            return alternative;
        }

        public boolean hasSingleValue() {
            return value != null
                    && range == null
                    && values.isEmpty();
        }
    }

    public static final class NumericRange {
        private final double minimum;
        private final double maximum;

        private NumericRange(double minimum, double maximum) {
            if (!isFinite(minimum)
                    || !isFinite(maximum)
                    || minimum > maximum) {
                throw new IllegalArgumentException(
                        "Invalid numeric range: minimum must be <= maximum."
                );
            }

            this.minimum = minimum;
            this.maximum = maximum;
        }

        private static NumericRange from(JsonElement element) {
            if (element == null || element.isJsonNull()) {
                return null;
            }

            if (!element.isJsonObject()) {
                throw new IllegalArgumentException(
                        "Expected range object with min and max."
                );
            }

            JsonObject object = element.getAsJsonObject();

            if (!object.has("min")
                    || !object.has("max")
                    || object.get("min").isJsonNull()
                    || object.get("max").isJsonNull()) {
                throw new IllegalArgumentException(
                        "Range requires both min and max."
                );
            }

            return new NumericRange(
                    finiteNumber(object.get("min"), "min"),
                    finiteNumber(object.get("max"), "max")
            );
        }

        public double getMinimum() {
            return minimum;
        }

        public double getMaximum() {
            return maximum;
        }
    }

    private static double finiteNumber(
            JsonElement element,
            String field
    ) {
        if (element == null
                || element.isJsonNull()
                || !element.isJsonPrimitive()
                || !element.getAsJsonPrimitive().isNumber()) {
            throw new IllegalArgumentException(
                    "Expected numeric value for " + field
            );
        }

        double value = element.getAsDouble();

        if (!isFinite(value)) {
            throw new IllegalArgumentException(
                    "Non-finite numeric value for " + field
            );
        }

        return value;
    }

    private static boolean isFinite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}
