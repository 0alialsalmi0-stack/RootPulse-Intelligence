package com.rootpulse.intelligence.data.reference;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Loads a sourced, monthly seasonal calendar. It deliberately does not
 * convert a monthly reference window into daily irrigation or treatment advice.
 */
public final class AgriculturalCalendarCatalog {
    private final String calendarId;
    private final String titleArabic;
    private final String status;
    private final String region;
    private final boolean operationalUseAllowed;
    private final Map<String, Source> sources;
    private final Map<String, CropSeason> cropSeasons;

    private AgriculturalCalendarCatalog(
            String calendarId, String titleArabic, String status, String region,
            boolean operationalUseAllowed, Map<String, Source> sources,
            Map<String, CropSeason> cropSeasons) {
        this.calendarId = calendarId;
        this.titleArabic = titleArabic;
        this.status = status;
        this.region = region;
        this.operationalUseAllowed = operationalUseAllowed;
        this.sources = Collections.unmodifiableMap(new LinkedHashMap<>(sources));
        this.cropSeasons = Collections.unmodifiableMap(new LinkedHashMap<>(cropSeasons));
    }

    public static AgriculturalCalendarCatalog fromJson(String json) {
        if (json == null || json.trim().isEmpty()) {
            throw new IllegalArgumentException("Agricultural calendar JSON is empty.");
        }
        JsonElement parsed;
        try {
            parsed = JsonParser.parseString(json);
        } catch (RuntimeException exception) {
            throw new IllegalArgumentException("Invalid agricultural calendar JSON.", exception);
        }
        if (!parsed.isJsonObject()) {
            throw new IllegalArgumentException("Agricultural calendar root must be an object.");
        }
        JsonObject root = parsed.getAsJsonObject();
        String calendarId = requiredString(root, "calendar_id");
        String title = requiredString(root, "title_ar");
        String status = requiredString(root, "status");
        JsonObject regionObject = requiredObject(root, "region");
        String region = requiredString(regionObject, "country") + " / "
                + requiredString(regionObject, "governorate") + " / "
                + requiredString(regionObject, "agro_ecological_zone");
        boolean operational = requiredBoolean(root, "operational_use_allowed");

        JsonObject sourceObject = new JsonObject();
        if (!root.has("sources") || !root.get("sources").isJsonArray()) {
            throw new IllegalArgumentException("Calendar sources array is required.");
        }
        Map<String, Source> sources = new LinkedHashMap<>();
        for (JsonElement element : root.getAsJsonArray("sources")) {
            if (!element.isJsonObject()) throw new IllegalArgumentException("Invalid source entry.");
            JsonObject item = element.getAsJsonObject();
            Source source = new Source(requiredString(item, "id"),
                    requiredString(item, "citation"), requiredString(item, "url"),
                    requiredString(item, "scope"), requiredString(item, "evidence_class"));
            if (sources.put(source.id, source) != null) {
                throw new IllegalArgumentException("Duplicate calendar source: " + source.id);
            }
        }

        JsonObject activityLabels = requiredObject(root, "activity_codes");
        if (activityLabels.size() == 0) {
            throw new IllegalArgumentException("Calendar activity code dictionary is required.");
        }

        if (!root.has("crops") || !root.get("crops").isJsonArray()) {
            throw new IllegalArgumentException("Calendar crops array is required.");
        }
        Map<String, CropSeason> crops = new LinkedHashMap<>();
        for (JsonElement element : root.getAsJsonArray("crops")) {
            if (!element.isJsonObject()) throw new IllegalArgumentException("Invalid crop entry.");
            JsonObject item = element.getAsJsonObject();
            String code = requiredString(item, "code");
            String nameArabic = requiredString(item, "name_ar");
            String nameEnglish = requiredString(item, "name_en");
            String season = requiredString(item, "season");
            String sourceId = requiredString(item, "source_id");
            if (!sources.containsKey(sourceId)) {
                throw new IllegalArgumentException("Crop " + code + " references unknown source " + sourceId);
            }
            JsonObject activities = requiredObject(item, "activities");
            Map<Integer, List<String>> byMonth = new LinkedHashMap<>();
            for (Map.Entry<String, JsonElement> entry : activities.entrySet()) {
                final int month;
                try { month = Integer.parseInt(entry.getKey()); }
                catch (NumberFormatException ex) {
                    throw new IllegalArgumentException("Invalid calendar month: " + entry.getKey());
                }
                if (month < 1 || month > 12 || !entry.getValue().isJsonArray()) {
                    throw new IllegalArgumentException("Month must be 1..12 with an activity array.");
                }
                List<String> codesForMonth = new ArrayList<>();
                for (JsonElement activity : entry.getValue().getAsJsonArray()) {
                    if (!activity.isJsonPrimitive() || !activity.getAsJsonPrimitive().isString()
                            || activity.getAsString().trim().isEmpty()) {
                        throw new IllegalArgumentException("Invalid activity code for " + code);
                    }
                    String activityCode = activity.getAsString();
                    if (!activityLabels.has(activityCode)) {
                        throw new IllegalArgumentException("Unknown activity code: " + activityCode);
                    }
                    codesForMonth.add(activityCode);
                }
                if (codesForMonth.isEmpty()) {
                    throw new IllegalArgumentException("Empty activity month for " + code);
                }
                byMonth.put(month, Collections.unmodifiableList(codesForMonth));
            }
            if (byMonth.isEmpty()) throw new IllegalArgumentException("Crop has no seasonal activities: " + code);
            CropSeason crop = new CropSeason(code, nameArabic, nameEnglish, season,
                    sourceId, byMonth);
            if (crops.put(code, crop) != null) {
                throw new IllegalArgumentException("Duplicate crop season: " + code);
            }
        }
        if (sources.isEmpty() || crops.isEmpty()) {
            throw new IllegalArgumentException("Calendar requires at least one source and crop.");
        }
        return new AgriculturalCalendarCatalog(calendarId, title, status, region,
                operational, sources, crops);
    }

    private static String requiredString(JsonObject object, String key) {
        JsonElement value = object.get(key);
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isString()
                || value.getAsString().trim().isEmpty()) {
            throw new IllegalArgumentException("Missing required string: " + key);
        }
        return value.getAsString().trim();
    }

    private static boolean requiredBoolean(JsonObject object, String key) {
        JsonElement value = object.get(key);
        if (value == null || !value.isJsonPrimitive()
                || !value.getAsJsonPrimitive().isBoolean()) {
            throw new IllegalArgumentException("Missing required boolean: " + key);
        }
        return value.getAsBoolean();
    }

    private static JsonObject requiredObject(JsonObject object, String key) {
        JsonElement value = object.get(key);
        if (value == null || !value.isJsonObject()) {
            throw new IllegalArgumentException("Missing required object: " + key);
        }
        return value.getAsJsonObject();
    }

    public String getCalendarId() { return calendarId; }
    public String getTitleArabic() { return titleArabic; }
    public String getStatus() { return status; }
    public String getRegion() { return region; }
    public boolean isOperationalUseAllowed() { return operationalUseAllowed; }
    public Map<String, Source> getSources() { return sources; }
    public Map<String, CropSeason> getCropSeasons() { return cropSeasons; }
    public CropSeason findCropSeason(String code) {
        return code == null ? null : cropSeasons.get(code.trim());
    }

    public static final class Source {
        private final String id, citation, url, scope, evidenceClass;
        private Source(String id, String citation, String url, String scope, String evidenceClass) {
            this.id=id; this.citation=citation; this.url=url; this.scope=scope; this.evidenceClass=evidenceClass;
        }
        public String getId(){return id;}
        public String getCitation(){return citation;}
        public String getUrl(){return url;}
        public String getScope(){return scope;}
        public String getEvidenceClass(){return evidenceClass;}
    }

    public static final class CropSeason {
        private final String code, nameArabic, nameEnglish, season, sourceId;
        private final Map<Integer, List<String>> activitiesByMonth;
        private CropSeason(String code, String nameArabic, String nameEnglish, String season,
                           String sourceId, Map<Integer, List<String>> activitiesByMonth) {
            this.code=code; this.nameArabic=nameArabic; this.nameEnglish=nameEnglish;
            this.season=season; this.sourceId=sourceId;
            this.activitiesByMonth=Collections.unmodifiableMap(new LinkedHashMap<>(activitiesByMonth));
        }
        public String getCode(){return code;}
        public String getNameArabic(){return nameArabic;}
        public String getNameEnglish(){return nameEnglish;}
        public String getSeason(){return season;}
        public String getSourceId(){return sourceId;}
        public Map<Integer, List<String>> getActivitiesByMonth(){return activitiesByMonth;}
        public List<String> getActivitiesForMonth(int month) {
            if (month < 1 || month > 12) throw new IllegalArgumentException("Month must be 1..12.");
            List<String> result = activitiesByMonth.get(month);
            return result == null ? Collections.emptyList() : result;
        }
    }
}
