package com.rootpulse.intelligence.data.remote;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * Stores only the short-lived pilot bearer session, encrypted with an
 * Android Keystore AES-GCM key. Passwords and service-to-service secrets
 * are never persisted by this class.
 */
public final class PilotSessionStore {
    private static final String PREFS = "rootpulse_pilot_session";
    private static final String KEY_ALIAS = "rootpulse.pilot.session.v1";
    private static final String VALUE = "encrypted_session";
    // The server origin is not a credential and must survive the 30-minute session expiry.
    private static final String BASE_URL = "server_base_url";
    private static final int GCM_TAG_BITS = 128;

    private final Context context;

    public PilotSessionStore(Context context) {
        if (context == null) throw new IllegalArgumentException("Context is required.");
        this.context = context.getApplicationContext();
    }

    /** Persist the selected HTTPS origin independently from the short-lived bearer session. */
    public void saveBaseUrl(String baseUrl) throws IOException {
        String normalized = PilotAuthClient.normalizeBaseUrl(baseUrl);
        boolean saved = preferences().edit().putString(BASE_URL, normalized).commit();
        if (!saved) throw new IOException("Could not save RootPulse server address.");
    }

    /** Restore the last selected HTTPS origin, or validate and return the build default. */
    public String loadBaseUrl(String fallback) throws IOException {
        String saved = preferences().getString(BASE_URL, null);
        if (saved == null || saved.trim().isEmpty()) {
            return PilotAuthClient.normalizeBaseUrl(fallback);
        }
        return PilotAuthClient.normalizeBaseUrl(saved);
    }

    /** True before load() clears an expired or invalid bearer-session envelope. */
    public boolean hasStoredSession() {
        String saved = preferences().getString(VALUE, null);
        return saved != null && !saved.trim().isEmpty();
    }

    public void save(String baseUrl, PilotAuthClient.Session session) throws IOException {
        if (session == null || session.getAccessToken() == null
                || session.getSubject() == null || session.getSubject().trim().isEmpty()
                || session.getExpiresAtEpochMillis() <= System.currentTimeMillis()) {
            throw new IOException("A valid authenticated pilot session is required.");
        }
        try {
            String normalizedBaseUrl = PilotAuthClient.normalizeBaseUrl(baseUrl);
            saveBaseUrl(normalizedBaseUrl);
            JsonObject data = new JsonObject();
            data.addProperty("base_url", normalizedBaseUrl);
            data.addProperty("access_token", session.getAccessToken());
            data.addProperty("subject", session.getSubject());
            data.addProperty("expires_at_ms", session.getExpiresAtEpochMillis());

            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey());
            byte[] encrypted = cipher.doFinal(data.toString().getBytes(StandardCharsets.UTF_8));
            String encoded = Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP)
                    + ":" + Base64.encodeToString(encrypted, Base64.NO_WRAP);
            boolean saved = preferences().edit().putString(VALUE, encoded).commit();
            if (!saved) throw new IOException("Could not persist encrypted pilot session.");
        } catch (IOException exception) {
            throw exception;
        } catch (Exception exception) {
            throw new IOException("Could not securely store the pilot session.", exception);
        }
    }

    public Session load() throws IOException {
        String encoded = preferences().getString(VALUE, null);
        if (encoded == null || encoded.trim().isEmpty()) return null;
        try {
            int separator = encoded.indexOf(':');
            if (separator <= 0 || separator == encoded.length() - 1) {
                throw new IOException("Stored pilot session is malformed.");
            }
            byte[] iv = Base64.decode(encoded.substring(0, separator), Base64.NO_WRAP);
            byte[] ciphertext = Base64.decode(encoded.substring(separator + 1), Base64.NO_WRAP);
            if (iv.length != 12 || ciphertext.length < 16) {
                throw new IOException("Stored pilot session has invalid encryption parameters.");
            }
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(),
                    new GCMParameterSpec(GCM_TAG_BITS, iv));
            String plaintext = new String(cipher.doFinal(ciphertext), StandardCharsets.UTF_8);
            JsonObject data = JsonParser.parseString(plaintext).getAsJsonObject();
            String baseUrl = PilotAuthClient.normalizeBaseUrl(requiredString(data, "base_url"));
            // Retain the non-secret origin even when the bearer token is now expired.
            saveBaseUrl(baseUrl);
            String token = requiredString(data, "access_token");
            String subject = requiredString(data, "subject");
            long expiry = data.get("expires_at_ms").getAsLong();
            if (expiry <= System.currentTimeMillis()) {
                clear();
                return null;
            }
            return new Session(baseUrl, token, subject, expiry);
        } catch (IOException exception) {
            throw exception;
        } catch (Exception exception) {
            clear();
            throw new IOException("Stored pilot session could not be authenticated locally.", exception);
        }
    }

    public void clear() {
        preferences().edit().remove(VALUE).commit();
    }

    private SharedPreferences preferences() {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    private static String requiredString(JsonObject object, String key) throws IOException {
        if (object == null || !object.has(key) || object.get(key).isJsonNull()
                || !object.get(key).isJsonPrimitive()) {
            throw new IOException("Stored pilot session is missing " + key + ".");
        }
        String value = object.get(key).getAsString();
        if (value.trim().isEmpty()) throw new IOException("Stored pilot session has empty " + key + ".");
        return value;
    }

    private static SecretKey getOrCreateKey() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (store.containsAlias(KEY_ALIAS)) {
            return ((SecretKey) store.getKey(KEY_ALIAS, null));
        }
        KeyGenerator generator = KeyGenerator.getInstance(
                KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build());
        return generator.generateKey();
    }

    public static final class Session {
        private final String baseUrl;
        private final String accessToken;
        private final String subject;
        private final long expiresAtEpochMillis;

        Session(String baseUrl, String accessToken, String subject, long expiresAtEpochMillis) {
            this.baseUrl = baseUrl;
            this.accessToken = accessToken;
            this.subject = subject;
            this.expiresAtEpochMillis = expiresAtEpochMillis;
        }

        public String getBaseUrl() { return baseUrl; }
        public String getAccessToken() { return accessToken; }
        public String getSubject() { return subject; }
        public long getExpiresAtEpochMillis() { return expiresAtEpochMillis; }
        public boolean isValidAt(long nowMillis) { return nowMillis < expiresAtEpochMillis; }
    }
}
