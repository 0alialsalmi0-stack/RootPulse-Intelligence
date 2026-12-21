package com.rootpulse.intelligence.data.local;

import android.content.Context;
import android.database.sqlite.SQLiteDatabase;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.rootpulse.integration.GatewayRemoteIdMap;
import com.rootpulse.integration.GatewaySyncOutbox;
import com.rootpulse.intelligence.models.FarmOperation;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;
import com.rootpulse.intelligence.data.remote.PilotSessionStore;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;
import java.util.UUID;

/**
 * Serializes local farmer records into the durable, account-scoped gateway
 * outbox. Callers must invoke these methods inside the same SQLite transaction
 * as the corresponding local record mutation.
 */
public final class StandaloneSyncOutbox {
    private static final String FARM_TIMEZONE = "Asia/Aden";

    private StandaloneSyncOutbox() { }

    public static String currentOwnerScope(Context context) {
        try {
            PilotSessionStore.Session session = new PilotSessionStore(context).load();
            return session != null && session.isValidAt(System.currentTimeMillis())
                    ? session.getSubject() : null;
        } catch (java.io.IOException unavailable) {
            return null;
        }
    }

    /** Queue pre-login local records once, preserving FARM -> PLOT -> OPERATION dependencies. */
    public static void enqueueExistingRecords(Context context, String ownerScope) {
        if (context == null || ownerScope == null || ownerScope.trim().isEmpty()) {
            throw new IllegalArgumentException("Context and authenticated owner scope are required.");
        }
        FarmRepository farms = new FarmRepository(context);
        PlotRepository plots = new PlotRepository(context);
        FarmDatabaseHelper helper = new FarmDatabaseHelper(context);
        try {
            java.util.List<FarmProfile> farmRows = farms.getAll();
            java.util.List<PlotProfile> plotRows = plots.getAll();
            java.util.List<FarmOperation> operationRows = farms.getAllOperations();
            SQLiteDatabase db = helper.getWritableDatabase();
            db.beginTransaction();
            try {
                for (FarmProfile farm : farmRows) {
                    if (GatewayRemoteIdMap.get(db, ownerScope, "FARM", farm.getFarmId()) == null
                            && !hasEvent(db, ownerScope, "FARM", farm.getFarmId())) {
                        enqueueFarm(db, ownerScope, farm);
                    }
                }
                for (PlotProfile plot : plotRows) {
                    if (GatewayRemoteIdMap.get(db, ownerScope, "PLOT", plot.getPlotId()) == null
                            && !hasEvent(db, ownerScope, "PLOT", plot.getPlotId())) {
                        enqueuePlot(db, ownerScope, plot);
                    }
                }
                for (FarmOperation operation : operationRows) {
                    if (!hasEvent(db, ownerScope, "OPERATION", operation.getOperationId())) {
                        enqueueOperation(db, ownerScope, operation);
                    }
                }
                db.setTransactionSuccessful();
            } finally {
                db.endTransaction();
            }
        } finally {
            farms.close();
            plots.close();
            helper.close();
        }
    }

    private static boolean hasEvent(SQLiteDatabase db, String ownerScope,
            String entityType, String entityId) {
        try (android.database.Cursor cursor = db.rawQuery(
                "SELECT 1 FROM " + GatewaySyncOutbox.TABLE
                        + " WHERE owner_scope = ? AND entity_type = ? AND entity_id = ? LIMIT 1",
                new String[]{ownerScope, entityType, entityId})) {
            return cursor.moveToFirst();
        }
    }

    public static void enqueueFarm(SQLiteDatabase db, String ownerScope, FarmProfile farm) {
        requireTransaction(db);
        if (farm == null) throw new IllegalArgumentException("Farm is required.");
        JsonObject payload = new JsonObject();
        payload.addProperty("client_farm_id", farm.getFarmId());
        payload.addProperty("name", farm.getName());
        if (farm.getLatitude() != null) {
            payload.addProperty("latitude", farm.getLatitude());
            payload.addProperty("longitude", farm.getLongitude());
        }
        payload.addProperty("timezone", FARM_TIMEZONE);
        enqueue(db, ownerScope, "FARM", farm.getFarmId(), "FARM_UPSERT", payload);
    }

    public static void enqueuePlot(SQLiteDatabase db, String ownerScope, PlotProfile plot) {
        requireTransaction(db);
        if (plot == null) throw new IllegalArgumentException("Plot is required.");
        JsonObject payload = new JsonObject();
        payload.addProperty("client_plot_id", plot.getPlotId());
        payload.addProperty("name", plot.getName());
        payload.add("geometry_geojson", JsonParser.parseString(plot.getGeometryGeoJson()));
        payload.addProperty("crop_code", plot.getCropCode());
        if (!plot.getPlantingDateIso().isEmpty()) {
            payload.addProperty("planting_date", plot.getPlantingDateIso());
        }
        payload.addProperty("area_m2", plot.getAreaHectares() * 10000.0);
        payload.addProperty("local_farm_id", plot.getFarmId());
        enqueue(db, ownerScope, "PLOT", plot.getPlotId(), "PLOT_UPSERT", payload);
    }

    /** Queue a farm archive for every account that has local/remote sync history. */
    public static void enqueueFarmArchive(SQLiteDatabase db, Context context, String farmId) {
        requireTransaction(db);
        java.util.Set<String> owners = new java.util.LinkedHashSet<>(
                GatewayRemoteIdMap.ownerScopesFor(db, "FARM", farmId));
        collectOutboxOwners(db, owners, "FARM", farmId);
        String activeOwner = currentOwnerScope(context);
        if (activeOwner != null) owners.add(activeOwner);
        for (String owner : owners) {
            JsonObject payload = new JsonObject();
            payload.addProperty("local_farm_id", farmId);
            enqueue(db, owner, "FARM", farmId, "FARM_ARCHIVE", payload);
        }
    }

    /** Queue a plot archive for every account that has local/remote sync history. */
    public static void enqueuePlotArchive(SQLiteDatabase db, Context context,
            String farmId, String plotId) {
        requireTransaction(db);
        java.util.Set<String> owners = new java.util.LinkedHashSet<>(
                GatewayRemoteIdMap.ownerScopesFor(db, "PLOT", plotId));
        collectOutboxOwners(db, owners, "PLOT", plotId);
        String activeOwner = currentOwnerScope(context);
        if (activeOwner != null) owners.add(activeOwner);
        for (String owner : owners) {
            JsonObject payload = new JsonObject();
            payload.addProperty("local_farm_id", farmId);
            payload.addProperty("local_plot_id", plotId);
            enqueue(db, owner, "PLOT", plotId, "PLOT_ARCHIVE", payload);
        }
    }

    private static void collectOutboxOwners(SQLiteDatabase db, java.util.Set<String> owners,
            String entityType, String entityId) {
        try (android.database.Cursor cursor = db.query(
                GatewaySyncOutbox.TABLE, new String[]{"owner_scope"},
                "entity_type = ? AND entity_id = ?",
                new String[]{entityType, entityId}, null, null, "created_at_ms ASC")) {
            while (cursor.moveToNext()) {
                String owner = cursor.getString(0);
                if (owner != null && !owner.trim().isEmpty()) owners.add(owner);
            }
        }
    }

    public static void enqueueOperation(
            SQLiteDatabase db, String ownerScope, FarmOperation operation) {
        requireTransaction(db);
        if (operation == null) throw new IllegalArgumentException("Farm operation is required.");
        JsonObject payload = new JsonObject();
        payload.addProperty("client_operation_id", operation.getOperationId());
        payload.addProperty("local_farm_id", operation.getFarmId());
        payload.addProperty("type", operation.getType().name());
        SimpleDateFormat occurredAt = new SimpleDateFormat(
                "yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", Locale.ROOT);
        occurredAt.setTimeZone(TimeZone.getTimeZone("UTC"));
        payload.addProperty("occurred_at",
                occurredAt.format(new Date(operation.getOccurredAtEpochMillis())));
        payload.addProperty("quantity_basis", operation.getQuantityBasis().name());
        if (operation.getWaterDepthMm() != null) {
            payload.addProperty("water_depth_mm", operation.getWaterDepthMm());
        }
        if (!operation.getSourceDescription().isEmpty()) {
            payload.addProperty("source_reference", operation.getSourceDescription());
        }
        if (!operation.getNotes().isEmpty()) payload.addProperty("notes", operation.getNotes());
        payload.addProperty("local_plot_id", operation.getPlotId());
        enqueue(db, ownerScope, "OPERATION", operation.getOperationId(),
                "OPERATION_CREATE", payload);
    }

    private static void enqueue(SQLiteDatabase db, String ownerScope,
            String entityType, String entityId, String eventType, JsonObject payload) {
        if (ownerScope == null || ownerScope.trim().isEmpty()) return;
        String idempotencyKey = "rootpulse:" + UUID.randomUUID();
        GatewaySyncOutbox.enqueue(db, ownerScope, entityType, entityId, eventType,
                payload.toString(), idempotencyKey, System.currentTimeMillis());
    }

    private static void requireTransaction(SQLiteDatabase db) {
        if (db == null || !db.inTransaction()) {
            throw new IllegalStateException("Local record and outbox writes must share a SQLite transaction.");
        }
    }
}
