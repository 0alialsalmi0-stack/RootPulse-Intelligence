package com.rootpulse.intelligence.data.remote;

import android.database.sqlite.SQLiteDatabase;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.rootpulse.integration.GatewayRemoteIdMap;
import com.rootpulse.integration.GatewaySyncOutbox;
import com.rootpulse.integration.RootPulseGatewayClient;

import java.io.IOException;

/** Dispatches the standalone app's explicit, versioned farmer outbox events. */
public final class StandaloneSyncEventHandler implements com.rootpulse.integration.GatewaySyncRunner.EventHandler {
    private final SQLiteDatabase database;
    private final RootPulseGatewayClient client;
    private final String ownerScope;

    public StandaloneSyncEventHandler(
            SQLiteDatabase database, RootPulseGatewayClient client, String ownerScope) {
        if (database == null || client == null || ownerScope == null || ownerScope.trim().isEmpty()) {
            throw new IllegalArgumentException("Database, authenticated client and owner scope are required.");
        }
        this.database = database;
        this.client = client;
        this.ownerScope = ownerScope;
    }

    @Override
    public String dispatch(GatewaySyncOutbox.OutboxEvent event) throws IOException {
        if (event == null || !ownerScope.equals(event.ownerScope)) {
            throw new IllegalArgumentException("Outbox event belongs to a different account.");
        }
        JsonObject payload;
        try {
            payload = JsonParser.parseString(event.payloadJson).getAsJsonObject();
        } catch (RuntimeException invalid) {
            throw new IllegalArgumentException("Outbox event payload is invalid.", invalid);
        }

        switch (event.eventType) {
            case "FARM_UPSERT":
                return dispatchFarm(event, payload);
            case "PLOT_UPSERT":
                return dispatchPlot(event, payload);
            case "OPERATION_CREATE":
                return dispatchOperation(event, payload);
            case "FARM_ARCHIVE":
                return dispatchFarmArchive(event, payload);
            case "PLOT_ARCHIVE":
                return dispatchPlotArchive(event, payload);
            default:
                throw new IllegalArgumentException("Unsupported standalone sync event type.");
        }
    }

    private String dispatchFarm(GatewaySyncOutbox.OutboxEvent event, JsonObject payload)
            throws IOException {
        RootPulseGatewayClient.GatewayResponse response =
                client.createFarm(payload, event.idempotencyKey);
        JsonObject data = responseData(response.getBody());
        String remoteId = requiredString(data, "farm_id");
        database.beginTransaction();
        try {
            GatewayRemoteIdMap.put(database, ownerScope, "FARM",
                    event.entityId, remoteId, System.currentTimeMillis());
            database.setTransactionSuccessful();
        } finally {
            database.endTransaction();
        }
        return remoteId;
    }

    private String dispatchPlot(GatewaySyncOutbox.OutboxEvent event, JsonObject payload)
            throws IOException {
        String localFarmId = requiredString(payload, "local_farm_id");
        String remoteFarmId = mapped("FARM", localFarmId);
        payload.remove("local_farm_id");
        RootPulseGatewayClient.GatewayResponse response =
                client.createPlot(remoteFarmId, payload, event.idempotencyKey);
        JsonObject data = responseData(response.getBody());
        String remoteId = requiredString(data, "plot_id");
        database.beginTransaction();
        try {
            GatewayRemoteIdMap.put(database, ownerScope, "PLOT",
                    event.entityId, remoteId, System.currentTimeMillis());
            database.setTransactionSuccessful();
        } finally {
            database.endTransaction();
        }
        return remoteId;
    }

    private String dispatchOperation(GatewaySyncOutbox.OutboxEvent event, JsonObject payload)
            throws IOException {
        String localFarmId = requiredString(payload, "local_farm_id");
        String localPlotId = optionalString(payload, "local_plot_id");
        String remoteFarmId = mapped("FARM", localFarmId);
        String remotePlotId = localPlotId == null ? null : mapped("PLOT", localPlotId);
        payload.remove("local_farm_id");
        payload.remove("local_plot_id");
        RootPulseGatewayClient.GatewayResponse response =
                client.createFarmOperation(remoteFarmId, remotePlotId,
                        payload, event.idempotencyKey);
        JsonObject data = responseData(response.getBody());
        return optionalString(data, "operation_id") == null
                ? event.entityId : optionalString(data, "operation_id");
    }

    private String dispatchFarmArchive(GatewaySyncOutbox.OutboxEvent event, JsonObject payload)
            throws IOException {
        String localFarmId = requiredString(payload, "local_farm_id");
        String remoteFarmId = GatewayRemoteIdMap.get(database, ownerScope, "FARM", localFarmId);
        if (remoteFarmId == null) return "NOT_REMOTE";
        client.archiveFarm(remoteFarmId, event.idempotencyKey);
        return remoteFarmId;
    }

    private String dispatchPlotArchive(GatewaySyncOutbox.OutboxEvent event, JsonObject payload)
            throws IOException {
        String localFarmId = requiredString(payload, "local_farm_id");
        String localPlotId = requiredString(payload, "local_plot_id");
        String remoteFarmId = GatewayRemoteIdMap.get(database, ownerScope, "FARM", localFarmId);
        String remotePlotId = GatewayRemoteIdMap.get(database, ownerScope, "PLOT", localPlotId);
        if (remoteFarmId == null || remotePlotId == null) return "NOT_REMOTE";
        client.archivePlot(remoteFarmId, remotePlotId, event.idempotencyKey);
        return remotePlotId;
    }

    private String mapped(String entityType, String localId) {
        String remote = GatewayRemoteIdMap.get(database, ownerScope, entityType, localId);
        if (remote == null) {
            throw new IllegalStateException("Required parent " + entityType + " has not synced.");
        }
        return remote;
    }

    private static JsonObject responseData(String body) throws IOException {
        try {
            JsonObject root = JsonParser.parseString(body).getAsJsonObject();
            if (!root.has("data") || !root.get("data").isJsonObject()) {
                throw new IOException("RootPulse response did not contain a data record.");
            }
            return root.getAsJsonObject("data");
        } catch (IOException exception) {
            throw exception;
        } catch (RuntimeException invalid) {
            throw new IOException("RootPulse response could not be parsed.", invalid);
        }
    }

    private static String requiredString(JsonObject object, String key) throws IOException {
        String value = optionalString(object, key);
        if (value == null) throw new IOException("RootPulse response is missing " + key + ".");
        return value;
    }

    private static String optionalString(JsonObject object, String key) {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()) return null;
        String value = object.get(key).getAsString().trim();
        return value.isEmpty() ? null : value;
    }
}
