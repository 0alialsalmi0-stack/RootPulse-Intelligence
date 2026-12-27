package com.rootpulse.intelligence.data.remote;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** HTTPS client for the independent pilot's short-lived login endpoint. */
public final class PilotAuthClient {
    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 90000;
    private static final int MAX_RESPONSE_BYTES = 64 * 1024;

    private PilotAuthClient() { }

    public static Session login(
            String baseUrl, String username, String password) throws IOException {
        String normalized = normalizeBaseUrl(baseUrl);
        if (username == null || username.trim().isEmpty()
                || password == null || password.length() < 12) {
            throw new IllegalArgumentException("اسم المستخدم وكلمة المرور مطلوبان.");
        }

        HttpURLConnection connection = null;
        try {
            URL url = new URL(normalized + "/api/rootpulse/v1/auth/token");
            connection = (HttpURLConnection) url.openConnection();
            connection.setRequestMethod("POST");
            connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
            connection.setReadTimeout(READ_TIMEOUT_MS);
            connection.setUseCaches(false);
            connection.setInstanceFollowRedirects(false);
            connection.setDoOutput(true);
            connection.setRequestProperty("Accept", "application/json");
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");

            JsonObject request = new JsonObject();
            request.addProperty("username", username.trim());
            request.addProperty("password", password);
            byte[] body = request.toString().getBytes(StandardCharsets.UTF_8);
            connection.setFixedLengthStreamingMode(body.length);
            try (OutputStream output = connection.getOutputStream()) {
                output.write(body);
            }

            int status = connection.getResponseCode();
            InputStream stream = status >= 200 && status < 300
                    ? connection.getInputStream() : connection.getErrorStream();
            String response = readBounded(stream);
            if (status < 200 || status >= 300) {
                throw new IOException("تعذر تسجيل الدخول إلى خادم التجربة (HTTP "
                        + status + "). تحقق من بيانات الدخول وإعداد الخادم.");
            }
            return parseSessionResponse(response, System.currentTimeMillis());
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    /**
     * Verify the persistent farmer database before enabling cloud synchronization.
     * This read-only liveness/readiness probe does not send credentials or a JWT.
     */
    public static void checkFarmerDatabaseReadiness(String baseUrl) throws IOException {
        String normalized = normalizeBaseUrl(baseUrl);
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(normalized + "/readyz").openConnection();
            connection.setRequestMethod("GET");
            connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
            connection.setReadTimeout(15000);
            connection.setUseCaches(false);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("Accept", "application/json");
            int status = connection.getResponseCode();
            InputStream stream = status >= 200 && status < 300
                    ? connection.getInputStream() : connection.getErrorStream();
            assertFarmerDatabaseReady(readBounded(stream), status);
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    /** Validate the safe, credential-free /readyz response. */
    public static void assertFarmerDatabaseReady(String json, int httpStatus)
            throws IOException {
        JsonObject root;
        try {
            root = JsonParser.parseString(json == null ? "" : json).getAsJsonObject();
        } catch (RuntimeException invalid) {
            throw new IOException(httpStatus == 404
                    ? "نسخة الخادم لا تتضمن فحص جاهزية قاعدة المزارع بعد."
                    : "استجابة فحص قاعدة بيانات المزارع غير مفهومة.");
        }

        if (httpStatus == 200) {
            JsonObject checks = object(root, "checks");
            JsonObject database = object(checks, "farmer_database");
            boolean databaseReady = database != null
                    && database.has("ready")
                    && database.get("ready").isJsonPrimitive()
                    && database.get("ready").getAsBoolean();
            String latestMigration = string(database, "latest_migration_version");
            String legacyMigration = string(database, "migration_version");
            boolean requiredMigrationVerified =
                    "2026_12_24_001".equals(latestMigration)
                    || (latestMigration.isEmpty()
                    && "2026_12_24_001".equals(legacyMigration));
            if ("ready".equals(string(root, "status"))
                    && databaseReady && requiredMigrationVerified) {
                return;
            }
            throw new IOException("الخادم استجاب، لكن فحص قاعدة بيانات المزارع لم يؤكد اكتمال المخطط.");
        }

        JsonObject detail = object(root, "detail");
        JsonObject readiness = object(detail, "readiness");
        String state = string(readiness, "status");
        switch (state) {
            case "NOT_CONFIGURED":
                throw new IOException("قاعدة بيانات المزارع غير مربوطة بالخادم بعد.");
            case "UNAVAILABLE":
                throw new IOException("الخادم لا يستطيع الاتصال بقاعدة بيانات المزارع.");
            case "SCHEMA_INCOMPLETE":
                throw new IOException("جداول قاعدة بيانات المزارع غير مكتملة.");
            case "MIGRATION_MISSING":
                throw new IOException("لم يطبق ترحيل جداول المزارع على قاعدة البيانات.");
            default:
                if (httpStatus == 404) {
                    throw new IOException("نسخة الخادم لا تتضمن فحص جاهزية قاعدة المزارع بعد.");
                }
                throw new IOException("تعذر تأكيد جاهزية قاعدة بيانات المزارع (HTTP "
                        + httpStatus + ").");
        }
    }

    private static JsonObject object(JsonObject parent, String key) {
        if (parent == null || !parent.has(key) || !parent.get(key).isJsonObject()) return null;
        return parent.getAsJsonObject(key);
    }

    private static String string(JsonObject parent, String key) {
        if (parent == null || !parent.has(key) || parent.get(key).isJsonNull()
                || !parent.get(key).isJsonPrimitive()) return "";
        try { return parent.get(key).getAsString(); }
        catch (RuntimeException ignored) { return ""; }
    }

    public static Session parseSessionResponse(String json, long nowMillis)
            throws IOException {
        if (json == null || json.trim().isEmpty()) {
            throw new IOException("استجابة تسجيل الدخول فارغة.");
        }
        try {
            JsonObject root = JsonParser.parseString(json).getAsJsonObject();
            String token = requiredString(root, "access_token");
            String type = requiredString(root, "token_type");
            int expiresIn = root.get("expires_in").getAsInt();
            String scope = requiredString(root, "scope");
            if (!"Bearer".equalsIgnoreCase(type)
                    || !"rootpulse:pilot".equals(scope)
                    || expiresIn < 60 || expiresIn > 1800
                    || nowMillis <= 0) {
                throw new IOException("استجابة جلسة التجربة غير صالحة.");
            }
            String subject = subjectFromPilotToken(token, expiresIn);
            return new Session(token, subject, nowMillis + expiresIn * 1000L);
        } catch (IOException exception) {
            throw exception;
        } catch (RuntimeException exception) {
            throw new IOException("تعذر قراءة استجابة جلسة التجربة.", exception);
        }
    }

    public static String normalizeBaseUrl(String baseUrl) throws IOException {
        if (baseUrl == null || baseUrl.trim().isEmpty()) {
            throw new IOException("لم يتم ضبط عنوان خادم RootPulse.");
        }
        try {
            URI uri = URI.create(baseUrl.trim());
            if (!"https".equalsIgnoreCase(uri.getScheme())
                    || uri.getHost() == null
                    || uri.getUserInfo() != null
                    || uri.getQuery() != null
                    || uri.getFragment() != null
                    || (uri.getPath() != null && !uri.getPath().isEmpty()
                    && !"/".equals(uri.getPath()))) {
                throw new IOException("عنوان خادم RootPulse يجب أن يكون HTTPS أساسياً دون مسار أو بيانات دخول.");
            }
            return "https://" + uri.getRawAuthority();
        } catch (IllegalArgumentException exception) {
            throw new IOException("عنوان خادم RootPulse غير صالح.", exception);
        }
    }

    private static String subjectFromPilotToken(String token, int expiresIn)
            throws IOException {
        String[] parts = token.split("\\.", -1);
        if (parts.length != 3) throw new IOException("Pilot access token format is invalid.");
        try {
            byte[] payload = decodeBase64Url(parts[1]);
            JsonObject claims = JsonParser.parseString(
                    new String(payload, StandardCharsets.UTF_8)).getAsJsonObject();
            String issuer = requiredString(claims, "iss");
            String audience = requiredString(claims, "aud");
            String scope = requiredString(claims, "scope");
            String subject = requiredString(claims, "sub");
            long issuedAtSeconds = claims.get("iat").getAsLong();
            long notBeforeSeconds = claims.get("nbf").getAsLong();
            long expirySeconds = claims.get("exp").getAsLong();
            long tokenLifetimeSeconds = expirySeconds - issuedAtSeconds;
            if (!"rootpulse-independent-pilot".equals(issuer)
                    || !"rootpulse-android-pilot".equals(audience)
                    || !"rootpulse:pilot".equals(scope)
                    || issuedAtSeconds <= 0
                    || notBeforeSeconds > issuedAtSeconds + 30
                    || tokenLifetimeSeconds < 60
                    || tokenLifetimeSeconds > 1800
                    || Math.abs(tokenLifetimeSeconds - expiresIn) > 5
                    || subject.length() > 128) {
                throw new IOException("Pilot access token claims are not valid for this application.");
            }
            return subject;
        } catch (IOException exception) {
            throw exception;
        } catch (RuntimeException exception) {
            throw new IOException("Could not read the pilot account identity from the session.", exception);
        }
    }

    /** Small dependency-free base64url decoder so JWT parsing also works on API 23. */
    private static byte[] decodeBase64Url(String value) throws IOException {
        if (value == null || value.isEmpty() || value.length() > 8192
                || !value.matches("[A-Za-z0-9_-]+")) {
            throw new IOException("Pilot access token payload encoding is invalid.");
        }
        String alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
        java.io.ByteArrayOutputStream output = new java.io.ByteArrayOutputStream();
        int accumulator = 0;
        int bits = 0;
        for (int i = 0; i < value.length(); i++) {
            int digit = alphabet.indexOf(value.charAt(i));
            if (digit < 0) throw new IOException("Pilot access token payload encoding is invalid.");
            accumulator = (accumulator << 6) | digit;
            bits += 6;
            if (bits >= 8) {
                bits -= 8;
                output.write((accumulator >> bits) & 0xff);
                accumulator &= (1 << bits) - 1;
            }
        }
        if (bits == 6 || (bits > 0 && (accumulator & ((1 << bits) - 1)) != 0)) {
            throw new IOException("Pilot access token payload has invalid trailing bits.");
        }
        return output.toByteArray();
    }

    private static String requiredString(JsonObject root, String key)
            throws IOException {
        if (root == null || !root.has(key) || root.get(key).isJsonNull()
                || !root.get(key).isJsonPrimitive()) {
            throw new IOException("Missing pilot session field: " + key);
        }
        String value = root.get(key).getAsString();
        if (value.trim().isEmpty()) throw new IOException("Empty pilot session field: " + key);
        return value;
    }

    private static String readBounded(InputStream stream) throws IOException {
        if (stream == null) return "";
        try (InputStream input = stream;
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) {
                if (output.size() + count > MAX_RESPONSE_BYTES) {
                    throw new IOException("استجابة خادم التجربة تجاوزت الحجم المسموح.");
                }
                output.write(buffer, 0, count);
            }
            return new String(output.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    public static final class Session {
        private final String accessToken;
        private final String subject;
        private final long expiresAtEpochMillis;

        private Session(String accessToken, String subject, long expiresAtEpochMillis) {
            this.accessToken = accessToken;
            this.subject = subject;
            this.expiresAtEpochMillis = expiresAtEpochMillis;
        }

        public String getAccessToken() { return accessToken; }
        public String getSubject() { return subject; }
        public long getExpiresAtEpochMillis() { return expiresAtEpochMillis; }
    }
}
