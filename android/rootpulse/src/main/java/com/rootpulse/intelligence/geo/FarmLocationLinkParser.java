package com.rootpulse.intelligence.geo;

import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Extracts WGS84 latitude/longitude from user-supplied map links.
 * It performs no network request and never follows shortened URLs.
 */
public final class FarmLocationLinkParser {
    private static final Pattern[] LINK_PATTERNS = new Pattern[] {
            Pattern.compile("@\\s*(-?\\d{1,2}(?:\\.\\d+)?)\\s*,\\s*(-?\\d{1,3}(?:\\.\\d+)?)"),
            Pattern.compile("!3d(-?\\d{1,2}(?:\\.\\d+)?)!4d(-?\\d{1,3}(?:\\.\\d+)?)"),
            Pattern.compile("(?:[?&]|^)q=(-?\\d{1,2}(?:\\.\\d+)?)%?2?c?%?2?c?(-?\\d{1,3}(?:\\.\\d+)?)"),
            Pattern.compile("(?:[?&]|&)(?:ll|center|query)=(-?\\d{1,2}(?:\\.\\d+)?),\\s*(-?\\d{1,3}(?:\\.\\d+)?)"),
            Pattern.compile("geo:(-?\\d{1,2}(?:\\.\\d+)?),\\s*(-?\\d{1,3}(?:\\.\\d+)?)")
    };

    private FarmLocationLinkParser() { }

    public static GeoPoint parse(String raw) {
        if (raw == null || raw.trim().isEmpty()) {
            throw new IllegalArgumentException("ألصق رابط الموقع أولاً.");
        }
        String value = normalize(raw.trim());
        String decoded = decode(value);
        GeoPoint direct = parsePair(decoded);
        if (direct != null) return validate(direct);
        for (Pattern pattern : LINK_PATTERNS) {
            Matcher matcher = pattern.matcher(decoded);
            if (matcher.find()) {
                try {
                    return validate(new GeoPoint(
                            Double.parseDouble(matcher.group(1)),
                            Double.parseDouble(matcher.group(2))));
                } catch (NumberFormatException invalid) {
                    throw new IllegalArgumentException("تعذر قراءة إحداثيات رابط الموقع.");
                }
            }
        }
        throw new IllegalArgumentException(
                "لم نجد إحداثيات في هذا الرابط. افتح خرائط Google واختر مشاركة ثم انسخ رابط الموقع الكامل، أو استخدم اختيار الموقع من الخريطة.");
    }

    private static GeoPoint parsePair(String value) {
        String candidate = value.replace("٫", ".").replace("،", ",").trim();
        Matcher matcher = Pattern.compile(
                "^\\s*(-?\\d{1,2}(?:\\.\\d+)?)\\s*[,; ]\\s*(-?\\d{1,3}(?:\\.\\d+)?)\\s*$")
                .matcher(candidate);
        if (!matcher.matches()) return null;
        try {
            return new GeoPoint(Double.parseDouble(matcher.group(1)),
                    Double.parseDouble(matcher.group(2)));
        } catch (NumberFormatException invalid) {
            return null;
        }
    }

    private static GeoPoint validate(GeoPoint point) {
        double lat = point.getLatitude();
        double lon = point.getLongitude();
        if (!Double.isFinite(lat) || !Double.isFinite(lon)
                || lat < -90.0 || lat > 90.0 || lon < -180.0 || lon > 180.0) {
            throw new IllegalArgumentException("إحداثيات الموقع خارج النطاق الجغرافي الصحيح.");
        }
        return point;
    }

    private static String normalize(String value) {
        StringBuilder result = new StringBuilder(value.length());
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c >= '٠' && c <= '٩') c = (char) ('0' + c - '٠');
            else if (c >= '۰' && c <= '۹') c = (char) ('0' + c - '۰');
            if (c == '٫') c = '.';
            else if (c == '،') c = ',';
            result.append(c);
        }
        return result.toString();
    }

    private static String decode(String value) {
        try {
            return URLDecoder.decode(value, StandardCharsets.UTF_8.name())
                    .replace("%2C", ",").replace("%2c", ",");
        } catch (Exception ignored) {
            return value;
        }
    }
}
