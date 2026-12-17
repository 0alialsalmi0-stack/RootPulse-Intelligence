package com.rootpulse.intelligence.science;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import android.content.Context;

import com.google.gson.JsonParser;
import com.rootpulse.intelligence.data.local.FarmWeatherSnapshotStore;
import com.rootpulse.intelligence.models.FarmProfile;

import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Date;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TimeZone;

/**
 * Offline reference-only crop stage resolver using the same versioned FAO-56
 * scenario asset consumed by the backend.
 *
 * It never treats a reference stage as observed crop phenology or an irrigation
 * instruction. The assessment date must already be expressed in the farm's
 * local calendar date by the caller.
 */
public final class CropPhenologyReferenceResolver {

    private static final long MILLIS_PER_DAY = 86400000L;
    private static final List<String> STAGE_ORDER = Arrays.asList(
            "INITIAL",
            "DEVELOPMENT",
            "MID_SEASON",
            "LATE_SEASON",
            "REFERENCE_DURATION_CONFLICT",
            "CYCLE_COMPLETE"
    );

    private CropPhenologyReferenceResolver() {
    }

    public static Result resolve(
            InputStream catalogStream,
            String cropCode,
            String plantingDateIso,
            String assessmentDateIso
    ) {
        if (catalogStream == null) {
            return result("REFERENCE_CATALOG_UNAVAILABLE", null, null,
                    "تعذر تحميل مرجع مراحل النمو.", "PHENOLOGY_CATALOG_STREAM_MISSING");
        }
        if (cropCode == null || cropCode.trim().isEmpty()) {
            return result("UNSUPPORTED_CROP", null, null,
                    "رمز المحصول غير متاح.", "CROP_CODE_MISSING");
        }

        Date assessmentDate = parseIsoDate(assessmentDateIso);
        if (assessmentDate == null) {
            return result("INVALID_ASSESSMENT_DATE", null, null,
                    "تاريخ التقييم غير صالح.", "ASSESSMENT_DATE_INVALID");
        }

        if (plantingDateIso == null || plantingDateIso.trim().isEmpty()) {
            return result("PLANTING_DATE_MISSING", null, null,
                    "تاريخ الزراعة غير مسجل؛ لا يمكن تحديد المرحلة الحالية.",
                    "EXISTING_FARM_RECORD_HAS_NO_PLANTING_DATE");
        }
        Date plantingDate = parseIsoDate(plantingDateIso);
        if (plantingDate == null) {
            return result("INVALID_PLANTING_DATE", null, null,
                    "تاريخ الزراعة المسجل غير صالح.", "PLANTING_DATE_INVALID");
        }

        long daysLong = Math.floorDiv(
                assessmentDate.getTime() - plantingDate.getTime(),
                MILLIS_PER_DAY
        );
        if (daysLong < 0) {
            return result("NOT_PLANTED", null, (int) daysLong,
                    "تاريخ الزراعة يأتي بعد تاريخ التقييم.", 
                    "PLANTING_DATE_IS_AFTER_ASSESSMENT_DATE");
        }
        int daysAfterPlanting = (int) daysLong;

        try (InputStream input = catalogStream;
             InputStreamReader reader = new InputStreamReader(input, StandardCharsets.UTF_8)) {
            JsonObject catalog = JsonParser.parseReader(reader).getAsJsonObject();
            if (!"ROOTPULSE_FAO56_TABLE11_PHENOLOGY".equals(
                    string(catalog, "catalog_id"))
                    || !catalog.has("operational_use_allowed")
                    || catalog.get("operational_use_allowed").getAsBoolean()) {
                return result("REFERENCE_CATALOG_UNAVAILABLE", null, daysAfterPlanting,
                        "مرجع مراحل النمو لا يجتاز التحقق.", "PHENOLOGY_CATALOG_SCHEMA_INVALID");
            }

            JsonArray scenarios = catalog.getAsJsonArray("scenarios");
            if (scenarios == null) {
                return result("REFERENCE_CATALOG_UNAVAILABLE", null, daysAfterPlanting,
                        "مرجع مراحل النمو غير مكتمل.", "PHENOLOGY_SCENARIOS_MISSING");
            }

            String normalizedCode = cropCode.trim().toUpperCase(Locale.ROOT);
            int plantingMonth = Integer.parseInt(plantingDateIso.substring(5, 7));
            boolean cropFound = false;
            Set<String> possible = new HashSet<>();

            for (JsonElement element : scenarios) {
                if (!element.isJsonObject()) {
                    continue;
                }
                JsonObject scenario = element.getAsJsonObject();
                if (!normalizedCode.equals(string(scenario, "crop_code"))) {
                    continue;
                }
                cropFound = true;
                JsonArray months = scenario.getAsJsonArray("planting_months");
                if (!containsMonth(months, plantingMonth)) {
                    continue;
                }

                JsonObject stageDays = scenario.getAsJsonObject("stage_days");
                JsonObject totalDays = scenario.getAsJsonObject("total_days");
                if (stageDays == null || totalDays == null) {
                    return result("REFERENCE_CATALOG_UNAVAILABLE", null, daysAfterPlanting,
                            "بيانات مدد مراحل النمو غير مكتملة.",
                            "PHENOLOGY_DURATION_METADATA_MISSING");
                }

                int[][] choices = new int[4][];
                String[] keys = {"initial", "development", "mid_season", "late_season"};
                for (int index = 0; index < keys.length; index++) {
                    JsonObject bounds = stageDays.getAsJsonObject(keys[index]);
                    if (bounds == null) {
                        return result("REFERENCE_CATALOG_UNAVAILABLE", null, daysAfterPlanting,
                                "إحدى مدد مراحل النمو غير متاحة.",
                                "PHENOLOGY_STAGE_DURATION_MISSING");
                    }
                    int minimum = integer(bounds, "min");
                    int maximum = integer(bounds, "max");
                    if (minimum <= 0 || maximum < minimum || maximum > 365) {
                        return result("REFERENCE_CATALOG_UNAVAILABLE", null, daysAfterPlanting,
                                "مدد مراحل النمو غير صالحة.",
                                "PHENOLOGY_STAGE_DURATION_INVALID");
                    }
                    choices[index] = minimum == maximum
                            ? new int[]{minimum}
                            : new int[]{minimum, maximum};
                }

                int publishedMin = integer(totalDays, "min");
                int publishedMax = integer(totalDays, "max");
                if (publishedMin <= 0 || publishedMax < publishedMin
                        || publishedMax > 365) {
                    return result("REFERENCE_CATALOG_UNAVAILABLE", null, daysAfterPlanting,
                            "الإجمالي المنشور لمدة المحصول غير صالح.",
                            "PHENOLOGY_PUBLISHED_TOTAL_INVALID");
                }
                enumerateStages(choices, 0, new int[4], daysAfterPlanting,
                        publishedMin, publishedMax, possible);
            }

            if (!cropFound) {
                return result("STAGE_DURATION_REFERENCE_UNAVAILABLE", null, daysAfterPlanting,
                        "لا يتوفر سيناريو مرجعي معتمد لمدة نمو هذا المحصول.",
                        "NO_FAO56_TABLE11_STAGE_DURATION_SCENARIO_FOR_CROP");
            }
            if (possible.isEmpty()) {
                return result("NO_APPLICABLE_PLANTING_WINDOW", null, daysAfterPlanting,
                        "شهر الزراعة لا يطابق نافذة السيناريو المرجعي المتاح.",
                        "PLANTING_MONTH_DOES_NOT_MATCH_ANY_SUPPORTED_FAO56_SCENARIO");
            }

            List<String> ordered = new ArrayList<>();
            for (String stage : STAGE_ORDER) {
                if (possible.contains(stage)) {
                    ordered.add(stage);
                }
            }
            if (ordered.size() == 1 && "CYCLE_COMPLETE".equals(ordered.get(0))) {
                return result("REFERENCE_CYCLE_COMPLETE", null, daysAfterPlanting,
                        "اكتملت مدة الدورة المرجعية؛ تحقق من حالة المحصول في الحقل.",
                        "FAO56_REFERENCE_GROWING_CYCLE_COMPLETE");
            }
            if (ordered.size() == 1
                    && "REFERENCE_DURATION_CONFLICT".equals(ordered.get(0))) {
                return result("REFERENCE_DURATION_CONFLICT", ordered, daysAfterPlanting,
                        "المرجع المنشور يحتوي تعارضاً في مدد الدورة؛ المرحلة غير محسومة.",
                        "FAO56_PUBLISHED_TOTAL_DOES_NOT_MATCH_STAGE_DURATION_SUM");
            }
            if (ordered.size() == 1) {
                return result("STAGE_RESOLVED", ordered, daysAfterPlanting,
                        "مرحلة نمو مرجعية مقدّرة من تاريخ الزراعة.",
                        null);
            }
            return result("STAGE_AMBIGUOUS", ordered, daysAfterPlanting,
                    "توجد أكثر من مرحلة محتملة في المراجع؛ لا يتم اختيار مرحلة بالتخمين.",
                    "MULTIPLE_REFERENCE_DURATION_SCENARIOS_GIVE_DIFFERENT_STAGES");
        } catch (Exception exception) {
            return result("REFERENCE_CATALOG_UNAVAILABLE", null, daysAfterPlanting,
                    "تعذر قراءة مرجع مراحل النمو.", "PHENOLOGY_CATALOG_INVALID");
        }
    }

    public static Result resolveForFarm(
            Context context,
            FarmProfile farm,
            FarmWeatherSnapshotStore.Snapshot weatherSnapshot,
            long nowMillis
    ) {
        if (context == null || farm == null) {
            return result("FARM_CONTEXT_UNAVAILABLE", null, null,
                    "بيانات المزرعة غير متاحة.", "FARM_CONTEXT_MISSING");
        }
        if (farm.getPlantingDateIso() == null
                || farm.getPlantingDateIso().trim().isEmpty()) {
            return result("PLANTING_DATE_MISSING", null, null,
                    "تاريخ الزراعة غير مسجل؛ لا يمكن تحديد المرحلة الحالية.",
                    "EXISTING_FARM_RECORD_HAS_NO_PLANTING_DATE");
        }
        if (weatherSnapshot == null
                || !weatherSnapshot.matchesCoordinates(
                        farm.getLatitude(), farm.getLongitude())) {
            return result("FARM_TIMEZONE_UNAVAILABLE", null, null,
                    "سيتم تحديد المرحلة بعد توفر المنطقة الزمنية للمزرعة.",
                    "FARM_TIMEZONE_NOT_YET_RESOLVED_FROM_WEATHER");
        }
        String timezone = weatherSnapshot.getTimezone();
        if (timezone == null || !Arrays.asList(TimeZone.getAvailableIDs()).contains(timezone)) {
            return result("FARM_TIMEZONE_UNAVAILABLE", null, null,
                    "تعذر التحقق من المنطقة الزمنية للمزرعة.",
                    "FARM_TIMEZONE_INVALID");
        }
        SimpleDateFormat localDateFormat = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
        localDateFormat.setTimeZone(TimeZone.getTimeZone(timezone));
        String localAssessmentDate = localDateFormat.format(new Date(nowMillis));
        try {
            return resolve(
                    context.getAssets().open("crop_phenology_reference.json"),
                    farm.getCropCode(),
                    farm.getPlantingDateIso(),
                    localAssessmentDate
            );
        } catch (IOException exception) {
            return result("REFERENCE_CATALOG_UNAVAILABLE", null, null,
                    "تعذر تحميل مرجع مراحل النمو.", "PHENOLOGY_ASSET_UNAVAILABLE");
        }
    }

    private static void enumerateStages(
            int[][] choices,
            int index,
            int[] selected,
            int daysAfterPlanting,
            int publishedMin,
            int publishedMax,
            Set<String> possible
    ) {
        if (index == choices.length) {
            possible.add(classify(
                    daysAfterPlanting, selected, publishedMin, publishedMax));
            return;
        }
        for (int value : choices[index]) {
            selected[index] = value;
            enumerateStages(choices, index + 1, selected, daysAfterPlanting,
                    publishedMin, publishedMax, possible);
        }
    }

    private static String classify(
            int daysAfterPlanting,
            int[] durations,
            int publishedMin,
            int publishedMax
    ) {
        int stageTotal = durations[0] + durations[1] + durations[2] + durations[3];
        int completionBoundary;
        Integer conflictBoundary = null;
        if (publishedMin <= stageTotal && stageTotal <= publishedMax) {
            completionBoundary = stageTotal;
        } else if (publishedMin == publishedMax) {
            completionBoundary = Math.max(stageTotal, publishedMin);
            conflictBoundary = Math.min(stageTotal, publishedMin);
        } else {
            completionBoundary = Math.max(stageTotal, publishedMax);
            conflictBoundary = Math.min(stageTotal, publishedMin);
        }
        if (daysAfterPlanting >= completionBoundary) {
            return "CYCLE_COMPLETE";
        }
        if (conflictBoundary != null && daysAfterPlanting >= conflictBoundary) {
            return "REFERENCE_DURATION_CONFLICT";
        }
        if (daysAfterPlanting < durations[0]) {
            return "INITIAL";
        }
        if (daysAfterPlanting < durations[0] + durations[1]) {
            return "DEVELOPMENT";
        }
        if (daysAfterPlanting < durations[0] + durations[1] + durations[2]) {
            return "MID_SEASON";
        }
        return "LATE_SEASON";
    }

    private static boolean containsMonth(JsonArray months, int month) {
        if (months == null) {
            return false;
        }
        for (JsonElement element : months) {
            if (element.isJsonPrimitive() && element.getAsInt() == month) {
                return true;
            }
        }
        return false;
    }

    private static int integer(JsonObject object, String key) {
        if (object == null || !object.has(key) || !object.get(key).isJsonPrimitive()) {
            return -1;
        }
        return object.get(key).getAsInt();
    }

    private static String string(JsonObject object, String key) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()) {
            return null;
        }
        return object.get(key).getAsString();
    }

    private static Date parseIsoDate(String value) {
        if (value == null || !value.matches("\\d{4}-\\d{2}-\\d{2}")) {
            return null;
        }
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
        format.setLenient(false);
        format.setTimeZone(TimeZone.getTimeZone("UTC"));
        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(value, position);
        return parsed != null && position.getIndex() == value.length()
                ? parsed : null;
    }

    private static Result result(
            String status,
            List<String> possibleStages,
            Integer days,
            String label,
            String reason
    ) {
        return new Result(status, possibleStages, days, label, reason);
    }

    public static final class Result {
        private final String status;
        private final List<String> possibleStages;
        private final Integer daysAfterPlanting;
        private final String labelArabic;
        private final String reason;

        private Result(
                String status,
                List<String> possibleStages,
                Integer daysAfterPlanting,
                String labelArabic,
                String reason
        ) {
            this.status = status;
            this.possibleStages = possibleStages == null
                    ? new ArrayList<String>()
                    : new ArrayList<>(possibleStages);
            this.daysAfterPlanting = daysAfterPlanting;
            this.labelArabic = labelArabic;
            this.reason = reason;
        }

        public String getStatus() { return status; }
        public List<String> getPossibleStages() { return new ArrayList<>(possibleStages); }
        public Integer getDaysAfterPlanting() { return daysAfterPlanting; }
        public String getLabelArabic() { return labelArabic; }
        public String getReason() { return reason; }
        public boolean isReferenceOnly() { return true; }
        public boolean isOperationalUseAllowed() { return false; }
    }
}
