package com.rootpulse.intelligence.models;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonParser;

import java.text.ParsePosition;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/**
 * Persisted bounded daily root-zone water state for one plot.
 *
 * Depletion is the end-of-day range after actual rainfall/irrigation inputs,
 * but before any recommended refill is assumed to have been applied.
 * Sensitivity-grid counts are scenario counts, never probabilities.
 */
public final class PlotWaterBalanceState {
    public static final String STATE_SEMANTICS =
            "END_OF_DAY_AFTER_ACTUAL_INPUTS_BEFORE_RECOMMENDED_REFILL";

    public enum Status {
        IRRIGATION_TRIGGERED_ACROSS_GRID,
        NO_IRRIGATION_TRIGGER_ACROSS_GRID,
        UNCERTAIN_OR_INCOMPLETE_RANGE,
        INCOMPLETE,
        CONFLICTED
    }

    public enum InitializationMode {
        MEASURED_SENSOR,
        LOCALLY_VALIDATED,
        PHYSICAL_ENVELOPE,
        MODEL_SPINUP,
        PROPAGATED
    }

    private final String plotId;
    private final String stateDateIso;
    private final Double depletionMinMm;
    private final Double depletionMaxMm;
    private final Double tawMinMm;
    private final Double tawMaxMm;
    private final Double rawMinMm;
    private final Double rawMaxMm;
    private final Status status;
    private final int scenarioCount;
    private final int validScenarioCount;
    private final String modelVersion;
    private final String provenanceJson;
    private final InitializationMode initializationMode;
    private final String initializationReason;
    private final long createdAtEpochMillis;

    private PlotWaterBalanceState(
            String plotId,
            String stateDateIso,
            Double depletionMinMm,
            Double depletionMaxMm,
            Double tawMinMm,
            Double tawMaxMm,
            Double rawMinMm,
            Double rawMaxMm,
            Status status,
            int scenarioCount,
            int validScenarioCount,
            String modelVersion,
            String provenanceJson,
            InitializationMode initializationMode,
            String initializationReason,
            long createdAtEpochMillis
    ) {
        requireText(plotId, "Plot ID");
        validateDate(stateDateIso);
        if (status == null || initializationMode == null) {
            throw new IllegalArgumentException("State status and initialization mode are required.");
        }
        if (scenarioCount < 0 || validScenarioCount < 0
                || validScenarioCount > scenarioCount) {
            throw new IllegalArgumentException("Scenario counts are invalid.");
        }
        requireText(modelVersion, "Model version");
        validateProvenance(provenanceJson);
        if (createdAtEpochMillis <= 0L) {
            throw new IllegalArgumentException("State creation time must be positive.");
        }

        validateRangePair(depletionMinMm, depletionMaxMm, "Depletion", 0.0);
        validateRangePair(tawMinMm, tawMaxMm, "TAW", 0.0000001);
        validateRangePair(rawMinMm, rawMaxMm, "RAW", 0.0);

        if ((depletionMinMm != null) != (tawMinMm != null)) {
            throw new IllegalArgumentException("Depletion and TAW ranges must be supplied together.");
        }
        if (depletionMaxMm != null && tawMaxMm != null
                && depletionMaxMm > tawMaxMm + 1e-6) {
            throw new IllegalArgumentException("Maximum depletion cannot exceed maximum TAW.");
        }
        if (rawMaxMm != null && tawMaxMm != null
                && rawMaxMm > tawMaxMm + 1e-6) {
            throw new IllegalArgumentException("Maximum RAW cannot exceed maximum TAW.");
        }
        if ((status == Status.IRRIGATION_TRIGGERED_ACROSS_GRID
                || status == Status.NO_IRRIGATION_TRIGGER_ACROSS_GRID)
                && (depletionMinMm == null || tawMinMm == null
                || validScenarioCount <= 0)) {
            throw new IllegalArgumentException(
                    "A decisive grid status requires water-state ranges and valid scenarios."
            );
        }
        if (initializationMode == InitializationMode.PROPAGATED
                && !clean(initializationReason).isEmpty()) {
            throw new IllegalArgumentException(
                    "Propagated states must not carry an initialization reason."
            );
        }
        if (initializationMode != InitializationMode.PROPAGATED
                && clean(initializationReason).isEmpty()) {
            throw new IllegalArgumentException(
                    "Initial states require an auditable initialization reason."
            );
        }
        if (status == Status.INCOMPLETE || status == Status.CONFLICTED) {
            // These states are persisted for audit but cannot advance tomorrow's state.
        } else if (depletionMinMm == null || tawMinMm == null) {
            throw new IllegalArgumentException(
                    "A non-incomplete state requires depletion and TAW ranges."
            );
        }

        this.plotId = plotId.trim();
        this.stateDateIso = stateDateIso;
        this.depletionMinMm = depletionMinMm;
        this.depletionMaxMm = depletionMaxMm;
        this.tawMinMm = tawMinMm;
        this.tawMaxMm = tawMaxMm;
        this.rawMinMm = rawMinMm;
        this.rawMaxMm = rawMaxMm;
        this.status = status;
        this.scenarioCount = scenarioCount;
        this.validScenarioCount = validScenarioCount;
        this.modelVersion = modelVersion.trim();
        this.provenanceJson = provenanceJson.trim();
        this.initializationMode = initializationMode;
        this.initializationReason = clean(initializationReason);
        this.createdAtEpochMillis = createdAtEpochMillis;
    }

    public static PlotWaterBalanceState createInitial(
            String plotId,
            String stateDateIso,
            double depletionMinMm,
            double depletionMaxMm,
            double tawMinMm,
            double tawMaxMm,
            Double rawMinMm,
            Double rawMaxMm,
            Status status,
            String modelVersion,
            String provenanceJson,
            InitializationMode initializationMode,
            String initializationReason
    ) {
        if (initializationMode == null
                || initializationMode == InitializationMode.PROPAGATED) {
            throw new IllegalArgumentException("A valid initial-state mode is required.");
        }
        return new PlotWaterBalanceState(
                plotId, stateDateIso,
                depletionMinMm, depletionMaxMm,
                tawMinMm, tawMaxMm,
                rawMinMm, rawMaxMm,
                status, 0, 0, modelVersion, provenanceJson,
                initializationMode, initializationReason,
                System.currentTimeMillis()
        );
    }

    public static PlotWaterBalanceState createPropagated(
            String plotId,
            String stateDateIso,
            Double depletionMinMm,
            Double depletionMaxMm,
            Double tawMinMm,
            Double tawMaxMm,
            Double rawMinMm,
            Double rawMaxMm,
            Status status,
            int scenarioCount,
            int validScenarioCount,
            String modelVersion,
            String provenanceJson
    ) {
        return new PlotWaterBalanceState(
                plotId, stateDateIso,
                depletionMinMm, depletionMaxMm,
                tawMinMm, tawMaxMm,
                rawMinMm, rawMaxMm,
                status, scenarioCount, validScenarioCount,
                modelVersion, provenanceJson,
                InitializationMode.PROPAGATED, "",
                System.currentTimeMillis()
        );
    }

    public static PlotWaterBalanceState restore(
            String plotId,
            String stateDateIso,
            Double depletionMinMm,
            Double depletionMaxMm,
            Double tawMinMm,
            Double tawMaxMm,
            Double rawMinMm,
            Double rawMaxMm,
            Status status,
            int scenarioCount,
            int validScenarioCount,
            String modelVersion,
            String provenanceJson,
            InitializationMode initializationMode,
            String initializationReason,
            long createdAtEpochMillis
    ) {
        return new PlotWaterBalanceState(
                plotId, stateDateIso,
                depletionMinMm, depletionMaxMm,
                tawMinMm, tawMaxMm,
                rawMinMm, rawMaxMm,
                status, scenarioCount, validScenarioCount,
                modelVersion, provenanceJson,
                initializationMode, initializationReason,
                createdAtEpochMillis
        );
    }

    public boolean isInitialState() {
        return initializationMode != InitializationMode.PROPAGATED;
    }

    public boolean isUsableForNextDay() {
        if (status == Status.INCOMPLETE || status == Status.CONFLICTED
                || depletionMinMm == null || depletionMaxMm == null
                || tawMinMm == null || tawMaxMm == null) {
            return false;
        }
        if (validScenarioCount > 0) return true;
        return isInitialState()
                && (initializationMode == InitializationMode.PHYSICAL_ENVELOPE
                || initializationMode == InitializationMode.MEASURED_SENSOR
                || initializationMode == InitializationMode.LOCALLY_VALIDATED
                || initializationMode == InitializationMode.MODEL_SPINUP);
    }

    private static void validateRangePair(
            Double minimum, Double maximum, String label, double lowerBound
    ) {
        if ((minimum == null) != (maximum == null)) {
            throw new IllegalArgumentException(label + " minimum and maximum must be supplied together.");
        }
        if (minimum == null) return;
        if (!finite(minimum) || !finite(maximum)
                || minimum < lowerBound || maximum < minimum) {
            throw new IllegalArgumentException(label + " range is invalid.");
        }
    }

    private static void validateProvenance(String json) {
        requireText(json, "Provenance JSON");
        try {
            JsonElement element = JsonParser.parseString(json);
            if (!element.isJsonObject()) {
                throw new IllegalArgumentException("Provenance must be a JSON object.");
            }
            JsonElement method = element.getAsJsonObject().get("method");
            JsonElement sourceIds = element.getAsJsonObject().get("source_ids");
            if (method == null || !method.isJsonPrimitive()
                    || !method.getAsJsonPrimitive().isString()
                    || method.getAsString().trim().isEmpty()
                    || sourceIds == null || !sourceIds.isJsonArray()
                    || sourceIds.getAsJsonArray().size() == 0) {
                throw new IllegalArgumentException(
                        "Provenance must include a method and at least one source ID."
                );
            }
            JsonArray ids = sourceIds.getAsJsonArray();
            for (JsonElement sourceId : ids) {
                if (!sourceId.isJsonPrimitive()
                        || !sourceId.getAsJsonPrimitive().isString()
                        || sourceId.getAsString().trim().isEmpty()) {
                    throw new IllegalArgumentException("Every provenance source ID must be a non-empty string.");
                }
            }
        } catch (RuntimeException ex) {
            if (ex instanceof IllegalArgumentException) throw ex;
            throw new IllegalArgumentException("Provenance must be a valid JSON object.", ex);
        }
    }

    private static void validateDate(String value) {
        requireText(value, "State date");
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT);
        format.setLenient(false);
        ParsePosition position = new ParsePosition(0);
        Date parsed = format.parse(value, position);
        if (parsed == null || position.getIndex() != value.length()) {
            throw new IllegalArgumentException("State date must use yyyy-MM-dd.");
        }
    }

    private static void requireText(String value, String label) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException(label + " is required.");
        }
    }

    private static String clean(String value) {
        return value == null ? "" : value.trim();
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value) && !Double.isInfinite(value);
    }

    public String getPlotId() { return plotId; }
    public String getStateDateIso() { return stateDateIso; }
    public Double getDepletionMinMm() { return depletionMinMm; }
    public Double getDepletionMaxMm() { return depletionMaxMm; }
    public Double getTawMinMm() { return tawMinMm; }
    public Double getTawMaxMm() { return tawMaxMm; }
    public Double getRawMinMm() { return rawMinMm; }
    public Double getRawMaxMm() { return rawMaxMm; }
    public Status getStatus() { return status; }
    public int getScenarioCount() { return scenarioCount; }
    public int getValidScenarioCount() { return validScenarioCount; }
    public String getModelVersion() { return modelVersion; }
    public String getProvenanceJson() { return provenanceJson; }
    public InitializationMode getInitializationMode() { return initializationMode; }
    public String getInitializationReason() { return initializationReason; }
    public long getCreatedAtEpochMillis() { return createdAtEpochMillis; }
    public String getStateSemantics() { return STATE_SEMANTICS; }
}
