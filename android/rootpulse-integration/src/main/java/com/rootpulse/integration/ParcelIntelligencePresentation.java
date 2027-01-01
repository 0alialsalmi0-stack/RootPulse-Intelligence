package com.rootpulse.integration;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * Farmer-facing, non-diagnostic presentation of the parcel intelligence API.
 * The view never authorizes an irrigation instruction or turns an unknown
 * result into a positive/negative crop-health conclusion.
 */
public final class ParcelIntelligencePresentation {
    public enum State { AVAILABLE, INSUFFICIENT_DATA, PARTIAL, INVALID_RESPONSE }

    private final State state;
    private final String summaryArabic;
    private final String statusArabic;
    private final String ndviDirectionArabic;
    private final String ndmiDirectionArabic;
    private final String ndviHistoricalDeviationArabic;
    private final String ndmiHistoricalDeviationArabic;
    private final String waporL1TrendArabic;
    private final String waporL2TrendArabic;
    private final String phenologySummaryArabic;
    private final String cropCode;
    private final String rootZoneStatus;
    private final String historicalRootZoneSummaryArabic;
    private final String forecastRootZoneSummaryArabic;
    private final String spatialSubregionsSummaryArabic;
    private final String irrigationEventSummaryArabic;
    private final int sentinelObservationCount;
    private final int waporObservationCount;
    private final Integer latestObservationAgeDays;
    private final boolean fieldAccuracyValidated;

    private ParcelIntelligencePresentation(
            State state,
            String summaryArabic,
            String statusArabic,
            String ndviDirectionArabic,
            String ndmiDirectionArabic,
            String ndviHistoricalDeviationArabic,
            String ndmiHistoricalDeviationArabic,
            String waporL1TrendArabic,
            String waporL2TrendArabic,
            String phenologySummaryArabic,
            String cropCode,
            String rootZoneStatus,
            String historicalRootZoneSummaryArabic,
            String forecastRootZoneSummaryArabic,
            String spatialSubregionsSummaryArabic,
            String irrigationEventSummaryArabic,
            int sentinelObservationCount,
            int waporObservationCount,
            Integer latestObservationAgeDays,
            boolean fieldAccuracyValidated) {
        this.state = state;
        this.summaryArabic = summaryArabic;
        this.statusArabic = statusArabic;
        this.ndviDirectionArabic = ndviDirectionArabic;
        this.ndmiDirectionArabic = ndmiDirectionArabic;
        this.ndviHistoricalDeviationArabic = ndviHistoricalDeviationArabic;
        this.ndmiHistoricalDeviationArabic = ndmiHistoricalDeviationArabic;
        this.waporL1TrendArabic = waporL1TrendArabic;
        this.waporL2TrendArabic = waporL2TrendArabic;
        this.phenologySummaryArabic = phenologySummaryArabic;
        this.cropCode = cropCode;
        this.rootZoneStatus = rootZoneStatus;
        this.historicalRootZoneSummaryArabic = historicalRootZoneSummaryArabic;
        this.forecastRootZoneSummaryArabic = forecastRootZoneSummaryArabic;
        this.spatialSubregionsSummaryArabic = spatialSubregionsSummaryArabic;
        this.irrigationEventSummaryArabic = irrigationEventSummaryArabic;
        this.sentinelObservationCount = sentinelObservationCount;
        this.waporObservationCount = waporObservationCount;
        this.latestObservationAgeDays = latestObservationAgeDays;
        this.fieldAccuracyValidated = fieldAccuracyValidated;
    }

    public static ParcelIntelligencePresentation fromJson(JsonObject response) {
        JsonObject data = unwrap(response);
        if (data == null
                || !"ROOTPULSE_PARCEL_INTELLIGENCE_V1".equals(string(data, "schema_version"))) {
            return invalid();
        }

        State state = state(string(data, "status"));
        JsonObject crop = object(data, "crop_context");
        JsonObject inference = object(crop, "crop_inference");
        JsonObject phenology = object(crop, "phenology_reference");
        JsonObject vegetation = object(data, "vegetation_change_screen");
        JsonObject ndvi = object(vegetation, "ndvi");
        JsonObject ndmi = object(vegetation, "ndmi");
        JsonObject ndviDeviation = object(vegetation, "ndvi_historical_deviation");
        JsonObject ndmiDeviation = object(vegetation, "ndmi_historical_deviation");
        JsonObject rootZone = object(data, "root_zone_context");
        JsonObject waterBalance = object(rootZone, "water_balance");
        JsonObject historicalSpinup = object(rootZone, "historical_spinup");
        JsonObject historicalReplay = object(historicalSpinup, "replay");
        JsonObject forecastSensitivity = object(rootZone, "forecast_sensitivity");
        JsonObject timeSeries = object(data, "time_series");
        JsonObject sentinel = object(timeSeries, "sentinel2_surface_indicators");
        JsonObject wapor = object(timeSeries, "wapor_relative_soil_moisture_index");
        JsonObject spatialSubregions = object(timeSeries, "sentinel2_spatial_subregions");
        JsonObject irrigationEvents = object(data, "irrigation_event_intelligence");
        JsonObject waporTrends = object(wapor, "descriptive_trends_by_mapset");
        JsonObject waporL1Trend = object(waporTrends, "L1-RSM-D");
        JsonObject waporL2Trend = object(waporTrends, "L2-RSM-D");
        JsonObject quality = object(data, "data_quality");
        JsonObject policy = object(data, "policy");

        String summary = string(data, "farmer_summary_ar");
        if (summary.isEmpty() || crop == null || vegetation == null || policy == null) {
            return invalid();
        }
        String ndviDirection = direction(ndvi);
        String ndmiDirection = direction(ndmi);
        String stageStatus = string(phenology, "status");
        String stageCode = string(phenology, "resolved_stage_code");
        String stageSummary = "NOT_ASSESSED".equals(stageStatus)
                || stageStatus.isEmpty()
                || stageCode.isEmpty()
                ? "مرحلة النمو غير مقيمة حالياً."
                : "مرحلة نمو مرجعية محتملة؛ ليست مشاهدة مباشرة للمحصول.";
        Integer ageDays = integerOrNull(quality, "latest_remote_observation_age_days");

        return new ParcelIntelligencePresentation(
                state,
                summary,
                stateArabic(state),
                ndviDirection,
                ndmiDirection,
                historicalDeviation(ndviDeviation),
                historicalDeviation(ndmiDeviation),
                relativeTrend(waporL1Trend, "L1"),
                relativeTrend(waporL2Trend, "L2"),
                stageSummary,
                string(crop, "crop_code"),
                string(waterBalance, "status"),
                historicalRootZoneSummary(historicalSpinup, historicalReplay),
                forecastRootZoneSummary(forecastSensitivity),
                spatialSubregionsSummary(spatialSubregions),
                irrigationEventSummary(irrigationEvents),
                arraySize(sentinel, "observations"),
                arraySize(wapor, "observations"),
                ageDays,
                false);
    }

    private static String historicalRootZoneSummary(
            JsonObject spinup, JsonObject replay) {
        if (spinup == null || replay == null) {
            return "لا تتوفر إعادة بناء تاريخية لميزان منطقة الجذور.";
        }
        String status = string(spinup, "status");
        if ("DEFERRED".equals(status) || "NOT_ASSESSED".equals(status) || status.isEmpty()) {
            return "إعادة بناء ميزان منطقة الجذور غير متاحة حالياً.";
        }
        StringBuilder out = new StringBuilder("إعادة بناء تاريخية");
        String endDate = string(spinup, "historical_end_date");
        if (!endDate.isEmpty()) out.append(" حتى ").append(endDate);
        out.append(": نطاق الاستنزاف المقدر ")
                .append(mmRange(replay, "terminal_depletion_range_mm"));
        out.append("، ونطاق السعة المائية المتاحة ")
                .append(mmRange(replay, "terminal_total_available_water_range_mm"));
        Integer uncovered = integerOrNull(spinup, "uncovered_recent_day_count");
        if (uncovered != null && uncovered > 0) {
            out.append(". توجد فجوة بيانات حديثة مقدارها ")
                    .append(uncovered).append(" أيام بعد تاريخ إعادة البناء");
        }
        out.append(". هذه إعادة بناء نموذجية تاريخية وليست قراءة مباشرة أو قياساً ميدانياً.");
        return out.toString();
    }

    private static String forecastRootZoneSummary(JsonObject forecast) {
        if (forecast == null) {
            return "تحليل حساسية ميزان الجذور للتوقعات غير متاح.";
        }
        String status = string(forecast, "status");
        if (status.isEmpty() || "DEFERRED".equals(status) || "NOT_ASSESSED".equals(status)) {
            return "تحليل حساسية ميزان الجذور للتوقعات غير متاح حالياً.";
        }
        JsonObject finalDay = null;
        if (forecast.has("daily") && forecast.get("daily").isJsonArray()
                && forecast.getAsJsonArray("daily").size() > 0) {
            try {
                finalDay = forecast.getAsJsonArray("daily")
                        .get(forecast.getAsJsonArray("daily").size() - 1).getAsJsonObject();
            } catch (RuntimeException ignored) {
                finalDay = null;
            }
        }
        if (finalDay == null) return "توجد نتيجة حساسية للتوقعات دون نطاق يومي قابل للعرض.";
        StringBuilder out = new StringBuilder("سيناريوهات التنبؤ حتى ")
                .append(string(finalDay, "date"))
                .append(": نطاق الاستنزاف النموذجي ")
                .append(mmRange(finalDay, "depletion_range_mm"));
        if (!Boolean.TRUE.equals(booleanValue(forecast, "initial_state_range_supplied"))) {
            out.append(". الحالة الابتدائية غير محسومة");
        }
        out.append(". هذه نطاقات لسيناريوهات منخفضة/مرتفعة مختبرة، وليست احتمالات أو فواصل ثقة أو حدوداً مضمونة.");
        return out.toString();
    }

    private static String mmRange(JsonObject parent, String key) {
        JsonObject range = object(parent, key);
        if (range == null) return "غير متاح";
        Double minimum = doubleOrNull(range, "minimum");
        Double maximum = doubleOrNull(range, "maximum");
        if (minimum == null) minimum = doubleOrNull(range, "min");
        if (maximum == null) maximum = doubleOrNull(range, "max");
        if (minimum == null || maximum == null
                || minimum < 0 || maximum < minimum
                || !Double.isFinite(minimum) || !Double.isFinite(maximum)) {
            return "غير متاح";
        }
        return String.format(java.util.Locale.ROOT, "%.1f–%.1f مم", minimum, maximum);
    }

    private static Double doubleOrNull(JsonObject source, String key) {
        if (source == null || !source.has(key) || source.get(key).isJsonNull()) return null;
        try {
            double value = source.get(key).getAsDouble();
            return Double.isFinite(value) ? value : null;
        } catch (RuntimeException ignored) {
            return null;
        }
    }

    private static Boolean booleanValue(JsonObject source, String key) {
        if (source == null || !source.has(key) || source.get(key).isJsonNull()) return null;
        try { return source.get(key).getAsBoolean(); }
        catch (RuntimeException ignored) { return null; }
    }


    private static String spatialSubregionsSummary(JsonObject spatial) {
        if (spatial == null) {
            return "تحليل المؤشرات النباتية داخل الخلايا الشبكية غير متاح.";
        }
        String status = string(spatial, "status");
        if ("NOT_ASSESSED".equals(status)) {
            return "لا تتوفر حالياً بيانات كافية لتحليل المؤشرات داخل الخلايا الشبكية.";
        }
        StringBuilder out = new StringBuilder(
                "تحليل شبكي 2×2؛ رموز الخلايا ترتيب داخل شبكة الصورة وليست جهات جغرافية أو حدود إدارة ميدانية.\n");
        JsonArray regions = array(spatial, "regions");
        if (regions == null || regions.size() == 0) {
            return out.append("لا توجد خلايا صالحة للعرض.").toString();
        }
        for (JsonElement element : regions) {
            if (element == null || !element.isJsonObject()) continue;
            JsonObject region = element.getAsJsonObject();
            String cell = string(region, "grid_cell_id");
            JsonArray observations = array(region, "observations");
            JsonObject latest = null;
            if (observations != null && observations.size() > 0) {
                try {
                    latest = observations.get(observations.size() - 1).getAsJsonObject();
                } catch (RuntimeException ignored) {
                    latest = null;
                }
            }
            JsonObject ndviTrend = object(region, "ndvi_trend");
            JsonObject ndmiTrend = object(region, "ndmi_trend");
            out.append("\\n").append(cell.isEmpty() ? "خلية غير معرفة" : cell).append(": ");
            if (latest == null) {
                out.append("لا تتوفر مشاهد كافية.");
                continue;
            }
            out.append("أحدث رصد ").append(string(latest, "date"))
                    .append("؛ NDVI ").append(decimal(latest, "ndvi"))
                    .append("؛ NDMI ").append(decimal(latest, "ndmi"))
                    .append("؛ اتجاه NDVI ").append(direction(ndviTrend))
                    .append("؛ اتجاه NDMI ").append(direction(ndmiTrend));
        }
        out.append("\\nالقيم وصفية سطحية، ولا تمثل تشخيص إجهاد أو قياساً لرطوبة منطقة الجذور.");
        return out.toString();
    }

    private static String irrigationEventSummary(JsonObject engine) {
        if (engine == null) {
            return "تحليل أحداث الري من التغيرات متعددة المصادر غير متاح.";
        }
        String status = string(engine, "status");
        JsonArray windows = array(engine, "event_windows");
        int irrigationLogs = arraySize(engine, "recorded_irrigation_operations");
        int rainfallLogs = arraySize(engine, "recorded_rainfall_operations");
        StringBuilder out = new StringBuilder();
        if ("POTENTIAL_RESPONSE_SCREEN_AVAILABLE".equals(status)) {
            out.append("ظهر نمط تغير سطحي متزامن يحتاج مراجعة، وليس حدث ري مؤكداً.");
        } else if ("NOT_ASSESSED".equals(status)) {
            out.append("لم تتوفر أدلة زمنية كافية لفحص أحداث الري.");
        } else {
            out.append("لم يظهر نمط استجابة ري متعدد المصادر ضمن النوافذ المتاحة؛ وهذا لا يثبت عدم حدوث ري.");
        }
        if (windows != null && windows.size() > 0) {
            try {
                JsonObject latest = windows.get(windows.size() - 1).getAsJsonObject();
                out.append("\\nآخر نافذة: ")
                        .append(string(latest, "window_start_date"))
                        .append(" إلى ").append(string(latest, "window_end_date"))
                        .append("؛ الحالة ").append(string(latest, "status"));
            } catch (RuntimeException ignored) {
                out.append("\\nبيانات آخر نافذة غير صالحة للعرض.");
            }
        }
        out.append("\\nسجلات عمليات الري المسجلة: ").append(irrigationLogs)
                .append("؛ سجلات المطر المسجلة: ").append(rainfallLogs)
                .append(". السجل المدخل منفصل عن الاستدلال الفضائي.");
        out.append("\\nلا يعرض النظام احتمالاً رقمياً أو توقيتاً دقيقاً أو تأكيداً لوقوع الري.");
        return out.toString();
    }

    private static String decimal(JsonObject source, String key) {
        Double value = doubleOrNull(source, key);
        return value == null
                ? "غير متاح"
                : String.format(java.util.Locale.ROOT, "%.2f", value);
    }

    private static JsonArray array(JsonObject source, String key) {
        if (source == null || !source.has(key) || !source.get(key).isJsonArray()) return null;
        return source.getAsJsonArray(key);
    }

    private static String direction(JsonObject trend) {
        if (trend == null || !"DESCRIPTIVE_TREND_AVAILABLE".equals(string(trend, "status"))) {
            return "بيانات غير كافية لإظهار اتجاه زمني.";
        }
        switch (string(trend, "direction")) {
            case "INCREASING":
                return "اتجاه صعودي وصفي في المؤشر.";
            case "DECREASING":
                return "اتجاه هبوطي وصفي في المؤشر.";
            default:
                return "لا يظهر اتجاه واضح في المؤشر.";
        }
    }

    private static String historicalDeviation(JsonObject deviation) {
        if (deviation == null
                || !"DESCRIPTIVE_HISTORICAL_DEVIATION_AVAILABLE".equals(string(deviation, "status"))) {
            return "لا يوجد سجل تاريخي كافٍ للمقارنة.";
        }
        double departure;
        try {
            departure = deviation.get("absolute_departure").getAsDouble();
        } catch (RuntimeException invalid) {
            return "لا تتوفر مقارنة تاريخية صالحة.";
        }
        String direction = departure > 0
                ? "أحدث رصد أعلى من وسيط الرصود السابقة لهذه القطعة."
                : departure < 0
                ? "أحدث رصد أقل من وسيط الرصود السابقة لهذه القطعة."
                : "أحدث رصد قريب من وسيط الرصود السابقة لهذه القطعة.";
        return direction + " هذه مقارنة وصفية وليست تشخيصاً أو درجة صحة.";
    }

    private static String relativeTrend(JsonObject trend, String level) {
        String prefix = "WaPOR " + level + ": ";
        if (trend == null || !"DESCRIPTIVE_TREND_AVAILABLE".equals(string(trend, "status"))) {
            return prefix + "لا تتوفر مشاهد كافية لاتجاه المؤشر النسبي.";
        }
        switch (string(trend, "direction")) {
            case "INCREASING":
                return prefix + "اتجاه صعودي وصفي، وليس قياساً مباشراً لرطوبة الجذور.";
            case "DECREASING":
                return prefix + "اتجاه هبوطي وصفي، وليس قياساً مباشراً لرطوبة الجذور.";
            default:
                return prefix + "لا يظهر اتجاه واضح في المؤشر النسبي.";
        }
    }

    private static State state(String value) {
        switch (value) {
            case "TEMPORAL_INDICATORS_AVAILABLE":
                return State.AVAILABLE;
            case "INSUFFICIENT_TEMPORAL_EVIDENCE":
            case "NO_COMPLETED_EVIDENCE_HISTORY":
                return State.INSUFFICIENT_DATA;
            case "PARTIAL":
                return State.PARTIAL;
            default:
                return State.PARTIAL;
        }
    }

    private static String stateArabic(State state) {
        switch (state) {
            case AVAILABLE: return "تتوفر مؤشرات زمنية وصفية";
            case INSUFFICIENT_DATA: return "البيانات الحالية غير كافية";
            case PARTIAL: return "النتيجة جزئية";
            default: return "تعذر قراءة النتيجة";
        }
    }

    private static JsonObject unwrap(JsonObject response) {
        if (response == null) return null;
        return response.has("data") && response.get("data").isJsonObject()
                ? response.getAsJsonObject("data") : response;
    }

    private static JsonObject object(JsonObject source, String key) {
        if (source == null || !source.has(key) || !source.get(key).isJsonObject()) return null;
        return source.getAsJsonObject(key);
    }

    private static String string(JsonObject source, String key) {
        if (source == null || !source.has(key) || source.get(key).isJsonNull()
                || !source.get(key).isJsonPrimitive()) return "";
        try { return source.get(key).getAsString(); }
        catch (RuntimeException ignored) { return ""; }
    }

    private static Integer integerOrNull(JsonObject source, String key) {
        if (source == null || !source.has(key) || source.get(key).isJsonNull()) return null;
        try { return source.get(key).getAsInt(); }
        catch (RuntimeException ignored) { return null; }
    }

    private static int arraySize(JsonObject source, String key) {
        if (source == null || !source.has(key) || !source.get(key).isJsonArray()) return 0;
        return source.getAsJsonArray(key).size();
    }

    private static ParcelIntelligencePresentation invalid() {
        return new ParcelIntelligencePresentation(
                State.INVALID_RESPONSE,
                "تعذر قراءة حالة القطعة. لم تصدر تعليمات ري.",
                "الاستجابة غير مكتملة",
                "غير متاح",
                "غير متاح",
                "لا يوجد سجل تاريخي كافٍ للمقارنة.",
                "لا يوجد سجل تاريخي كافٍ للمقارنة.",
                "WaPOR L1: لا تتوفر مشاهد كافية لاتجاه المؤشر النسبي.",
                "WaPOR L2: لا تتوفر مشاهد كافية لاتجاه المؤشر النسبي.",
                "مرحلة النمو غير مقيمة حالياً.",
                "",
                "NOT_ASSESSED",
                "لا تتوفر إعادة بناء تاريخية لميزان منطقة الجذور.",
                "تحليل حساسية ميزان الجذور للتوقعات غير متاح.",
                "تحليل المؤشرات النباتية داخل الخلايا الشبكية غير متاح.",
                "تحليل أحداث الري من التغيرات متعددة المصادر غير متاح.",
                0,
                0,
                null,
                false);
    }

    public State getState() { return state; }
    public String getSummaryArabic() { return summaryArabic; }
    public String getStatusArabic() { return statusArabic; }
    public String getNdviDirectionArabic() { return ndviDirectionArabic; }
    public String getNdmiDirectionArabic() { return ndmiDirectionArabic; }
    public String getNdviHistoricalDeviationArabic() { return ndviHistoricalDeviationArabic; }
    public String getNdmiHistoricalDeviationArabic() { return ndmiHistoricalDeviationArabic; }
    public String getWaporL1TrendArabic() { return waporL1TrendArabic; }
    public String getWaporL2TrendArabic() { return waporL2TrendArabic; }
    public String getPhenologySummaryArabic() { return phenologySummaryArabic; }
    public String getCropCode() { return cropCode; }
    public String getRootZoneStatus() { return rootZoneStatus; }
    public String getHistoricalRootZoneSummaryArabic() { return historicalRootZoneSummaryArabic; }
    public String getForecastRootZoneSummaryArabic() { return forecastRootZoneSummaryArabic; }
    public String getSpatialSubregionsSummaryArabic() { return spatialSubregionsSummaryArabic; }
    public String getIrrigationEventSummaryArabic() { return irrigationEventSummaryArabic; }
    public int getSentinelObservationCount() { return sentinelObservationCount; }
    public int getWaporObservationCount() { return waporObservationCount; }
    public Integer getLatestObservationAgeDays() { return latestObservationAgeDays; }

    /** This integration presentation never grants field validation. */
    public boolean isFieldAccuracyValidated() { return fieldAccuracyValidated; }

    /** Quantitative irrigation remains blocked until its separate release gate. */
    public boolean isOperationalRecommendationAllowed() { return false; }
}
