package com.rootpulse.intelligence.data.local;

import android.content.Context;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.rootpulse.intelligence.models.PlotWaterBalanceState;
import com.rootpulse.intelligence.science.RootZoneWaterBalanceEnvelope;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Persists a consecutive daily interval water-balance timeline for one plot.
 *
 * This service does not infer effective rainfall or net irrigation from gross
 * amounts. Callers must supply those as explicit bounded ranges and provide
 * provenance for every daily input.
 */
public final class PlotWaterBalanceStateService implements AutoCloseable {
    public static final String MODEL_VERSION =
            RootZoneWaterBalanceEnvelope.MODEL_VERSION;

    private static final String INITIALIZATION_METHOD =
            "PHYSICAL_ENVELOPE_0_TO_TAW";
    private static final String DAILY_METHOD =
            "BOUNDED_INTERVAL_ARITHMETIC_ROOT_ZONE_DAILY_BALANCE";

    private final PlotWaterBalanceStateRepository repository;

    public PlotWaterBalanceStateService(Context context) {
        repository = new PlotWaterBalanceStateRepository(context);
    }

    public PlotWaterBalanceState initializePhysicalEnvelope(
            String plotId,
            String stateDateIso,
            RootZoneWaterBalanceEnvelope.Range tawMm,
            RootZoneWaterBalanceEnvelope.Range depletionFraction,
            List<String> sourceIds,
            String reason
    ) {
        requireRange(tawMm, "TAW");
        requireRange(depletionFraction, "depletion fraction");
        requireReason(reason);
        validateInitializationRanges(tawMm, depletionFraction);

        double rawMin = tawMm.getMinimum() * depletionFraction.getMinimum();
        double rawMax = tawMm.getMaximum() * depletionFraction.getMaximum();
        PlotWaterBalanceState initial = PlotWaterBalanceState.createInitial(
                plotId,
                stateDateIso,
                0.0,
                tawMm.getMaximum(),
                tawMm.getMinimum(),
                tawMm.getMaximum(),
                rawMin,
                rawMax,
                PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                MODEL_VERSION,
                provenance(INITIALIZATION_METHOD, sourceIds, reason),
                PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                reason
        );
        repository.insertInitialState(initial);
        return repository.getLatest(plotId);
    }

    public PlotWaterBalanceState advanceOneDay(
            String plotId,
            String stateDateIso,
            RootZoneWaterBalanceEnvelope.Range depletionFraction,
            RootZoneWaterBalanceEnvelope.Range cropEvapotranspirationMm,
            RootZoneWaterBalanceEnvelope.Range effectiveRainfallMm,
            RootZoneWaterBalanceEnvelope.Range netIrrigationMm,
            List<String> sourceIds
    ) {
        requireRange(depletionFraction, "depletion fraction");
        requireRange(cropEvapotranspirationMm, "crop evapotranspiration");
        requireRange(effectiveRainfallMm, "effective rainfall");
        requireRange(netIrrigationMm, "net irrigation");
        PlotWaterBalanceState previous = requireLatestUsable(plotId);

        RootZoneWaterBalanceEnvelope.Input input =
                new RootZoneWaterBalanceEnvelope.Input(
                        new RootZoneWaterBalanceEnvelope.Range(
                                previous.getDepletionMinMm(),
                                previous.getDepletionMaxMm(),
                                "previousDepletionMm"
                        ),
                        new RootZoneWaterBalanceEnvelope.Range(
                                previous.getTawMinMm(),
                                previous.getTawMaxMm(),
                                "tawMm"
                        ),
                        depletionFraction,
                        cropEvapotranspirationMm,
                        effectiveRainfallMm,
                        netIrrigationMm
                );
        RootZoneWaterBalanceEnvelope.Result result =
                RootZoneWaterBalanceEnvelope.calculate(input);

        List<String> allSources = new ArrayList<>();
        allSources.add("previous-state:" + previous.getStateDateIso());
        allSources.addAll(normalizeSources(sourceIds));
        PlotWaterBalanceState next = PlotWaterBalanceState.createPropagated(
                plotId,
                stateDateIso,
                result.getDepletionMinMm(),
                result.getDepletionMaxMm(),
                result.getTawMinMm(),
                result.getTawMaxMm(),
                result.getRawMinMm(),
                result.getRawMaxMm(),
                result.getStatus(),
                1,
                1,
                MODEL_VERSION,
                provenance(DAILY_METHOD, allSources, null)
        );
        repository.appendNextDayState(next);
        return repository.getLatest(plotId);
    }

    /**
     * Records a consecutive day with unusable inputs and blocks later
     * propagation until an explicit replay or physical-envelope reset.
     */
    public PlotWaterBalanceState appendIncompleteDay(
            String plotId,
            String stateDateIso,
            List<String> sourceIds,
            String reason
    ) {
        requireReason(reason);
        PlotWaterBalanceState previous = requireLatestUsable(plotId);
        PlotWaterBalanceState incomplete = PlotWaterBalanceState.createPropagated(
                plotId,
                stateDateIso,
                null,
                null,
                previous.getTawMinMm(),
                previous.getTawMaxMm(),
                null,
                null,
                PlotWaterBalanceState.Status.INCOMPLETE,
                0,
                0,
                MODEL_VERSION,
                provenance("INCOMPLETE_DAILY_INPUTS", sourceIds, reason)
        );
        repository.appendNextDayState(incomplete);
        return repository.getLatest(plotId);
    }

    /**
     * Explicitly restarts an unusable timeline with a broad physical envelope.
     * This is not automatic data repair; the reason is persisted for audit.
     */
    public PlotWaterBalanceState reinitializeAfterGap(
            String plotId,
            String stateDateIso,
            RootZoneWaterBalanceEnvelope.Range tawMm,
            RootZoneWaterBalanceEnvelope.Range depletionFraction,
            List<String> sourceIds,
            String reason
    ) {
        requireRange(tawMm, "TAW");
        requireRange(depletionFraction, "depletion fraction");
        requireReason(reason);
        validateInitializationRanges(tawMm, depletionFraction);

        double rawMin = tawMm.getMinimum() * depletionFraction.getMinimum();
        double rawMax = tawMm.getMaximum() * depletionFraction.getMaximum();
        PlotWaterBalanceState initial = PlotWaterBalanceState.createInitial(
                plotId,
                stateDateIso,
                0.0,
                tawMm.getMaximum(),
                tawMm.getMinimum(),
                tawMm.getMaximum(),
                rawMin,
                rawMax,
                PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                MODEL_VERSION,
                provenance("PHYSICAL_ENVELOPE_REINITIALIZATION", sourceIds, reason),
                PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                reason
        );
        repository.reinitializeAfterGap(initial, reason);
        return repository.getLatest(plotId);
    }

    public PlotWaterBalanceState getLatest(String plotId) {
        return repository.getLatest(plotId);
    }

    public List<PlotWaterBalanceState> getHistory(String plotId, int limit) {
        return repository.getHistory(plotId, limit);
    }

    private PlotWaterBalanceState requireLatestUsable(String plotId) {
        PlotWaterBalanceState previous =
                repository.getLatestUsableForNextDay(plotId);
        if (previous == null) {
            throw new IllegalStateException(
                    "No usable previous plot state. Initialize, replay or explicitly reinitialize first."
            );
        }
        if (!MODEL_VERSION.equals(previous.getModelVersion())) {
            throw new IllegalStateException(
                    "Water-balance model version changed; replay or explicit reinitialization is required."
            );
        }
        if (previous.getDepletionMinMm() == null
                || previous.getDepletionMaxMm() == null
                || previous.getTawMinMm() == null
                || previous.getTawMaxMm() == null) {
            throw new IllegalStateException(
                    "Previous plot state is missing required depletion or TAW ranges."
            );
        }
        return previous;
    }

    private static void validateInitializationRanges(
            RootZoneWaterBalanceEnvelope.Range taw,
            RootZoneWaterBalanceEnvelope.Range depletionFraction
    ) {
        if (taw.getMinimum() <= 0.0) {
            throw new IllegalArgumentException("TAW must be greater than zero.");
        }
        if (depletionFraction.getMinimum() <= 0.0
                || depletionFraction.getMaximum() > 1.0) {
            throw new IllegalArgumentException(
                    "Depletion fraction must be within (0, 1]."
            );
        }
    }

    private static String provenance(
            String method,
            List<String> sourceIds,
            String reason
    ) {
        JsonObject json = new JsonObject();
        json.addProperty("method", method);
        json.addProperty("model_version", MODEL_VERSION);
        json.addProperty(
                "interval_semantics",
                "CONSERVATIVE_INDEPENDENT_BOUNDS_NOT_PROBABILITY"
        );
        json.addProperty(
                "effective_rainfall_is_not_raw_precipitation",
                true
        );
        json.addProperty(
                "net_irrigation_is_not_gross_applied_depth",
                true
        );
        json.addProperty(
                "irrigation_recommendation_issued",
                false
        );
        if (reason != null && !reason.trim().isEmpty()) {
            json.addProperty("reason", reason.trim());
        }
        JsonArray sources = new JsonArray();
        for (String sourceId : normalizeSources(sourceIds)) {
            sources.add(sourceId);
        }
        json.add("source_ids", sources);
        return json.toString();
    }

    private static List<String> normalizeSources(List<String> sourceIds) {
        if (sourceIds == null || sourceIds.isEmpty()) {
            throw new IllegalArgumentException(
                    "At least one provenance source ID is required."
            );
        }
        Set<String> unique = new LinkedHashSet<>();
        for (String sourceId : sourceIds) {
            if (sourceId == null || sourceId.trim().isEmpty()) {
                throw new IllegalArgumentException(
                        "Provenance source IDs must be non-empty."
                );
            }
            unique.add(sourceId.trim());
        }
        if (unique.isEmpty()) {
            throw new IllegalArgumentException(
                    "At least one provenance source ID is required."
            );
        }
        return new ArrayList<>(unique);
    }

    private static void requireRange(
            RootZoneWaterBalanceEnvelope.Range range,
            String label
    ) {
        if (range == null) {
            throw new IllegalArgumentException(label + " range is required.");
        }
    }

    private static void requireReason(String reason) {
        if (reason == null || reason.trim().isEmpty()) {
            throw new IllegalArgumentException(
                    "An explicit initialization or incomplete-state reason is required."
            );
        }
    }

    @Override
    public void close() {
        repository.close();
    }
}
