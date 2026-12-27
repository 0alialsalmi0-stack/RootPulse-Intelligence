package com.rootpulse.intelligence.geo;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;

public class FarmLocationLinkParserTest {
    @Test
    public void parsesGoogleMapsAtCoordinates() {
        GeoPoint point = FarmLocationLinkParser.parse(
                "https://www.google.com/maps/@15.8889596,48.5616115,17z");
        assertPoint(point, 15.8889596, 48.5616115);
    }

    @Test
    public void parsesGoogleMapsPlaceCoordinates() {
        GeoPoint point = FarmLocationLinkParser.parse(
                "https://www.google.com/maps/place/Farm/data=!3d15.8889596!4d48.5616115");
        assertPoint(point, 15.8889596, 48.5616115);
    }

    @Test
    public void parsesEncodedGoogleMapsSearchCoordinates() {
        GeoPoint point = FarmLocationLinkParser.parse(
                "https://www.google.com/maps/search/?api=1&query=15.8889596%2C48.5616115");
        assertPoint(point, 15.8889596, 48.5616115);
    }

    @Test
    public void parsesArabicNumeralsAndDecimalSeparator() {
        GeoPoint point = FarmLocationLinkParser.parse("١٥٫٨٨٨٩٥٩٦، ٤٨٫٥٦١٦١١٥");
        assertPoint(point, 15.8889596, 48.5616115);
    }

    @Test
    public void rejectsShortLinkWithoutEmbeddedCoordinates() {
        expectInvalid("https://maps.app.goo.gl/abc123");
    }

    @Test
    public void rejectsCoordinatesOutsideWgs84Range() {
        expectInvalid("https://www.google.com/maps/@115.0,48.0,17z");
    }

    private static void assertPoint(GeoPoint point, double latitude, double longitude) {
        assertEquals(latitude, point.getLatitude(), 0.0000001);
        assertEquals(longitude, point.getLongitude(), 0.0000001);
    }

    private static void expectInvalid(String value) {
        try {
            FarmLocationLinkParser.parse(value);
            fail("Expected invalid location input.");
        } catch (IllegalArgumentException expected) {
            // Expected.
        }
    }
}
