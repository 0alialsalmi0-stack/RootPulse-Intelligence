package com.rootpulse.intelligence.data.local;

import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** Versioned, validated JSON import/export for offline farm and plot backups. */
public final class FarmDataBundleCodec {
    private static final int SCHEMA_VERSION = 1;
    private static final Gson GSON = new Gson();

    public static final class Bundle {
        private final List<FarmProfile> farms;
        private final List<PlotProfile> plots;

        private Bundle(List<FarmProfile> farms, List<PlotProfile> plots) {
            this.farms = Collections.unmodifiableList(new ArrayList<>(farms));
            this.plots = Collections.unmodifiableList(new ArrayList<>(plots));
        }

        public List<FarmProfile> getFarms() { return farms; }
        public List<PlotProfile> getPlots() { return plots; }
    }

    private FarmDataBundleCodec() { }

    public static String exportBundle(List<FarmProfile> farms, List<PlotProfile> plots) {
        if (farms == null || plots == null) {
            throw new IllegalArgumentException("Farm and plot lists are required.");
        }
        Set<String> farmIds = new HashSet<>();
        for (FarmProfile farm : farms) {
            if (farm == null || !farmIds.add(farm.getFarmId())) {
                throw new IllegalArgumentException("Farm list contains a null or duplicate farm.");
            }
        }
        Set<String> plotIds = new HashSet<>();
        for (PlotProfile plot : plots) {
            if (plot == null || !plotIds.add(plot.getPlotId())) {
                throw new IllegalArgumentException("Plot list contains a null or duplicate plot.");
            }
            if (!farmIds.contains(plot.getFarmId())) {
                throw new IllegalArgumentException("Every exported plot must reference an exported farm.");
            }
        }
        JsonObject root = new JsonObject();
        root.addProperty("schema_version", SCHEMA_VERSION);
        root.add("farms", GSON.toJsonTree(farms));
        root.add("plots", GSON.toJsonTree(plots));
        return GSON.toJson(root);
    }

    public static Bundle importBundle(String json) {
        if (json == null || json.trim().isEmpty()) {
            throw new IllegalArgumentException("Backup JSON is required.");
        }
        try {
            JsonObject root = JsonParser.parseString(json).getAsJsonObject();
            if (!root.has("schema_version")
                    || root.get("schema_version").getAsInt() != SCHEMA_VERSION) {
                throw new IllegalArgumentException("Unsupported backup schema version.");
            }
            JsonArray farmArray = root.getAsJsonArray("farms");
            JsonArray plotArray = root.getAsJsonArray("plots");
            if (farmArray == null || plotArray == null) {
                throw new IllegalArgumentException("Backup must contain farms and plots arrays.");
            }

            List<FarmProfile> farms = new ArrayList<>();
            Set<String> farmIds = new HashSet<>();
            for (JsonElement element : farmArray) {
                JsonObject o = element.getAsJsonObject();
                FarmProfile farm = new FarmProfile(
                        string(o, "farmId"), string(o, "name"),
                        nullableDouble(o, "latitude"), nullableDouble(o, "longitude"),
                        nullableDouble(o, "areaHectares"), string(o, "cropCode"),
                        string(o, "cultivar"), string(o, "plantingDateIso"),
                        string(o, "soilType"), nullableDouble(o, "fieldCapacity"),
                        nullableDouble(o, "wiltingPoint"), string(o, "soilParameterSource"),
                        string(o, "soilParameterQuality"), string(o, "irrigationMethod"),
                        string(o, "waterSource"),
                        nullableDouble(o, "flowRateM3PerHour"),
                        nullableDouble(o, "applicationEfficiency"),
                        string(o, "locationSource"), longNumber(o, "createdAtEpochMillis")
                );
                if (!farmIds.add(farm.getFarmId())) {
                    throw new IllegalArgumentException("Duplicate farm ID in backup.");
                }
                farms.add(farm);
            }

            List<PlotProfile> plots = new ArrayList<>();
            Set<String> plotIds = new HashSet<>();
            for (JsonElement element : plotArray) {
                JsonObject o = element.getAsJsonObject();
                PlotProfile plot = new PlotProfile(
                        string(o, "plotId"), string(o, "farmId"),
                        string(o, "name"), string(o, "geometryGeoJson"),
                        number(o, "areaHectares"), string(o, "cropCode"),
                        string(o, "cultivar"), string(o, "plantingDateIso"),
                        string(o, "cropStageCode"), string(o, "soilType"),
                        nullableDouble(o, "fieldCapacity"), nullableDouble(o, "wiltingPoint"),
                        string(o, "soilParameterSource"), string(o, "soilParameterQuality"),
                        string(o, "irrigationMethod"), nullableDouble(o, "flowRateM3PerHour"),
                        nullableDouble(o, "applicationEfficiency"),
                        longNumber(o, "createdAtEpochMillis"), longNumber(o, "updatedAtEpochMillis")
                );
                if (!plotIds.add(plot.getPlotId())) {
                    throw new IllegalArgumentException("Duplicate plot ID in backup.");
                }
                if (!farmIds.contains(plot.getFarmId())) {
                    throw new IllegalArgumentException("Plot references a farm absent from backup.");
                }
                plots.add(plot);
            }
            return new Bundle(farms, plots);
        } catch (IllegalArgumentException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new IllegalArgumentException("Backup JSON is malformed or fails model validation.", ex);
        }
    }

    private static String string(JsonObject o, String key) {
        if (!o.has(key) || o.get(key).isJsonNull()) return "";
        return o.get(key).getAsString();
    }

    private static double number(JsonObject o, String key) {
        if (!o.has(key) || o.get(key).isJsonNull()) {
            throw new IllegalArgumentException("Missing numeric field: " + key);
        }
        return o.get(key).getAsDouble();
    }

    private static long longNumber(JsonObject o, String key) {
        if (!o.has(key) || o.get(key).isJsonNull()) {
            throw new IllegalArgumentException("Missing timestamp field: " + key);
        }
        return o.get(key).getAsLong();
    }

    private static Double nullableDouble(JsonObject o, String key) {
        if (!o.has(key) || o.get(key).isJsonNull()) return null;
        return o.get(key).getAsDouble();
    }
}
