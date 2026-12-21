package com.rootpulse.integration;

import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import java.util.UUID;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Durable, account-scoped mapping between host-local farm/plot IDs and
 * RootPulse server UUIDs. Install this schema in the host SQLite migration.
 */
public final class GatewayRemoteIdMap {
    public static final String TABLE = "rootpulse_gateway_remote_id_map";

    private GatewayRemoteIdMap() { }

    public static void installSchema(SQLiteDatabase db) {
        if (db == null) throw new IllegalArgumentException("SQLiteDatabase is required.");
        db.execSQL("CREATE TABLE IF NOT EXISTS " + TABLE + " ("
                + "owner_scope TEXT NOT NULL,"
                + "entity_type TEXT NOT NULL CHECK(entity_type IN ('FARM','PLOT')),"
                + "local_entity_id TEXT NOT NULL,"
                + "remote_entity_id TEXT NOT NULL,"
                + "created_at_ms INTEGER NOT NULL,"
                + "updated_at_ms INTEGER NOT NULL,"
                + "PRIMARY KEY(owner_scope,entity_type,local_entity_id),"
                + "UNIQUE(owner_scope,entity_type,remote_entity_id)"
                + ")");
    }

    /** Idempotently persist a remote UUID after the server confirms creation. */
    public static void put(SQLiteDatabase db, String ownerScope, String entityType,
            String localId, String remoteId, long nowMs) {
        requireTransaction(db);
        requireText(ownerScope, "ownerScope");
        requireText(localId, "localId");
        String type = normalizeType(entityType);
        String remote = canonicalUuid(remoteId);
        String existing = get(db, ownerScope, type, localId);
        if (existing != null) {
            if (!existing.equals(remote)) {
                throw new IllegalStateException("Local entity is already mapped to a different remote UUID.");
            }
            ContentValues update = new ContentValues();
            update.put("updated_at_ms", nowMs);
            db.update(TABLE, update,
                    "owner_scope = ? AND entity_type = ? AND local_entity_id = ?",
                    new String[]{ownerScope, type, localId});
            return;
        }
        ContentValues values = new ContentValues();
        values.put("owner_scope", ownerScope);
        values.put("entity_type", type);
        values.put("local_entity_id", localId);
        values.put("remote_entity_id", remote);
        values.put("created_at_ms", nowMs);
        values.put("updated_at_ms", nowMs);
        try {
            db.insertOrThrow(TABLE, null, values);
        } catch (android.database.SQLException conflict) {
            throw new IllegalStateException(
                    "Remote UUID is already mapped within this account or mapping conflicts.", conflict);
        }
    }

    public static String get(SQLiteDatabase db, String ownerScope,
            String entityType, String localId) {
        if (db == null) throw new IllegalArgumentException("SQLiteDatabase is required.");
        requireText(ownerScope, "ownerScope");
        requireText(localId, "localId");
        String type = normalizeType(entityType);
        try (Cursor cursor = db.query(TABLE, new String[]{"remote_entity_id"},
                "owner_scope = ? AND entity_type = ? AND local_entity_id = ?",
                new String[]{ownerScope, type, localId}, null, null, null, "1")) {
            return cursor.moveToFirst() ? cursor.getString(0) : null;
        }
    }

    /** Return all account scopes that have ever mapped this local entity. */
    public static List<String> ownerScopesFor(SQLiteDatabase db, String entityType, String localId) {
        if (db == null) throw new IllegalArgumentException("SQLiteDatabase is required.");
        requireText(localId, "localId");
        String type = normalizeType(entityType);
        List<String> owners = new ArrayList<>();
        try (Cursor cursor = db.query(TABLE, new String[]{"owner_scope"},
                "entity_type = ? AND local_entity_id = ?",
                new String[]{type, localId}, null, null, "owner_scope ASC")) {
            while (cursor.moveToNext()) {
                String owner = cursor.getString(0);
                if (owner != null && !owner.trim().isEmpty()) owners.add(owner);
            }
        }
        return Collections.unmodifiableList(owners);
    }

    private static String normalizeType(String value) {
        if ("FARM".equals(value) || "PLOT".equals(value)) return value;
        throw new IllegalArgumentException("entityType must be FARM or PLOT.");
    }

    private static String canonicalUuid(String value) {
        try {
            return UUID.fromString(value).toString();
        } catch (RuntimeException invalid) {
            throw new IllegalArgumentException("remoteId must be a canonical UUID.", invalid);
        }
    }

    private static void requireTransaction(SQLiteDatabase db) {
        if (db == null || !db.inTransaction()) {
            throw new IllegalStateException("Remote ID mapping writes require a SQLite transaction.");
        }
    }

    private static void requireText(String value, String name) {
        if (value == null || value.trim().isEmpty() || value.length() > 128) {
            throw new IllegalArgumentException(name + " is required and must be at most 128 characters.");
        }
    }
}
