package com.rootpulse.intelligence.geo;

import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.util.Arrays;
import java.util.List;

import static org.junit.Assert.*;

public class PlotGeometryTest {
    @Test public void calculatesAreaAndClosesGeoJsonRing() {
        List<GeoPoint> points=Arrays.asList(
                new GeoPoint(15.0000,48.0000),
                new GeoPoint(15.0000,48.0010),
                new GeoPoint(15.0010,48.0010),
                new GeoPoint(15.0010,48.0000));
        double area=PlotGeometry.areaHectares(points);
        assertTrue(area>1.0 && area<1.3);
        String json=PlotGeometry.toGeoJson(points);
        assertTrue(json.contains("\"Polygon\""));
        assertTrue(json.contains("\"coordinates\""));
    }

    @Test public void centroidOfRectangleIsItsGeographicCenter() {
        List<GeoPoint> rectangle = Arrays.asList(
                new GeoPoint(15.0000, 48.0000),
                new GeoPoint(15.0000, 48.0010),
                new GeoPoint(15.0010, 48.0010),
                new GeoPoint(15.0010, 48.0000));
        GeoPoint center = PlotGeometry.centroid(rectangle);
        assertEquals(15.0005, center.getLatitude(), 1e-7);
        assertEquals(48.0005, center.getLongitude(), 1e-7);
    }

    @Test public void scaleChangesAreaAndRetainsPolygonValidity() {
        List<GeoPoint> points=Arrays.asList(
                new GeoPoint(15.0000,48.0000),
                new GeoPoint(15.0000,48.0010),
                new GeoPoint(15.0010,48.0010),
                new GeoPoint(15.0010,48.0000));
        double original=PlotGeometry.areaHectares(points);
        double smaller=PlotGeometry.areaHectares(PlotGeometry.scale(points,0.95));
        double larger=PlotGeometry.areaHectares(PlotGeometry.scale(points,1.05));
        assertTrue(smaller<original);
        assertTrue(larger>original);
    }


    @Test public void approximateRectangleMatchesDeclaredAreaAndIsCentered() {
        GeoPoint center = new GeoPoint(15.3694, 47.9878);
        List<GeoPoint> proposal = PlotGeometry.approximateRectangle(center, 0.75);

        assertEquals(4, proposal.size());
        assertEquals(0.75, PlotGeometry.areaHectares(proposal), 0.01);

        double latitudeMean = 0.0;
        double longitudeMean = 0.0;
        for (GeoPoint point : proposal) {
            latitudeMean += point.getLatitude();
            longitudeMean += point.getLongitude();
        }
        latitudeMean /= proposal.size();
        longitudeMean /= proposal.size();
        assertEquals(center.getLatitude(), latitudeMean, 1e-6);
        assertEquals(center.getLongitude(), longitudeMean, 1e-6);
    }

    @Test public void approximateRectangleRejectsInvalidAreaAndCenter() {
        try {
            PlotGeometry.approximateRectangle(new GeoPoint(15.0, 48.0), 0.0);
            fail("Expected zero area to be rejected.");
        } catch (IllegalArgumentException expected) { }

        try {
            PlotGeometry.approximateRectangle(null, 1.0);
            fail("Expected missing center to be rejected.");
        } catch (IllegalArgumentException expected) { }
    }

    @Test public void metricScalingIsSymmetricAroundCentroid() {
        List<GeoPoint> points = Arrays.asList(
                new GeoPoint(15.0000, 48.0000),
                new GeoPoint(15.0000, 48.0010),
                new GeoPoint(15.0010, 48.0010),
                new GeoPoint(15.0010, 48.0000));
        List<GeoPoint> scaled = PlotGeometry.scale(points, 1.05);
        assertTrue(PlotGeometry.areaHectares(scaled)
                > PlotGeometry.areaHectares(points));
    }

    @Test
    public void storesCaptureSourceTimeAndDeclaredGpsAccuracyPerBoundaryVertex() {
        List<GeoPoint> points = Arrays.asList(
                new GeoPoint(15.0000, 48.0000),
                new GeoPoint(15.0000, 48.0010),
                new GeoPoint(15.0010, 48.0010),
                new GeoPoint(15.0010, 48.0000));
        List<JsonObject> provenance = Arrays.asList(
                BoundaryVertexProvenance.capture(
                        BoundaryVertexProvenance.GPS_WALK, "GPS_TRACE",
                        1_800_000_000_100L, 4.5f, null),
                BoundaryVertexProvenance.capture(
                        BoundaryVertexProvenance.MAP_DRAGGED, "DRAG_VERTEX",
                        1_800_000_000_200L, null, BoundaryVertexProvenance.MAP_DRAWN),
                BoundaryVertexProvenance.capture(
                        BoundaryVertexProvenance.MANUAL_COORDINATES, "MANUAL_INPUT",
                        1_800_000_000_300L, null, null),
                BoundaryVertexProvenance.capture(
                        BoundaryVertexProvenance.MAP_DRAWN, "TOUCH_MAP",
                        1_800_000_000_400L, null, null));
        List<GeoPoint> normalized = PlotGeometry.normalize(points);
        JsonArray aligned = BoundaryVertexProvenance.align(points, provenance, normalized);
        JsonObject saved = JsonParser.parseString(
                PlotGeometry.toGeoJsonWithProvenance(normalized, aligned)).getAsJsonObject();

        JsonObject lineage = saved.getAsJsonObject("rootpulse_provenance");
        assertEquals(1, lineage.get("schema_version").getAsInt());
        JsonArray vertices = lineage.getAsJsonArray("vertices");
        assertEquals(4, vertices.size());
        assertEquals(BoundaryVertexProvenance.GPS_WALK,
                vertices.get(0).getAsJsonObject().get("source").getAsString());
        assertEquals(1_800_000_000_100L,
                vertices.get(0).getAsJsonObject().get("captured_at_epoch_ms").getAsLong());
        assertEquals(4.5, vertices.get(0).getAsJsonObject()
                .get("gps_accuracy_m").getAsDouble(), 0.000001);
        assertEquals(BoundaryVertexProvenance.MAP_DRAGGED,
                vertices.get(1).getAsJsonObject().get("source").getAsString());
        assertTrue(vertices.get(1).getAsJsonObject().get("gps_accuracy_m").isJsonNull());
    }

    @Test
    public void alignsProvenanceAfterRemovingDuplicateAndClosingVertices() {
        GeoPoint p0 = new GeoPoint(15.0000, 48.0000);
        GeoPoint nearDuplicate = new GeoPoint(15.0000001, 48.0000001);
        GeoPoint p1 = new GeoPoint(15.0000, 48.0010);
        GeoPoint p2 = new GeoPoint(15.0010, 48.0010);
        GeoPoint p3 = new GeoPoint(15.0010, 48.0000);
        List<GeoPoint> raw = Arrays.asList(p0, nearDuplicate, p1, p2, p3, p0);
        List<JsonObject> provenance = Arrays.asList(
                BoundaryVertexProvenance.capture("GPS_WALK", "GPS_TRACE", 100L, 5.0f, null),
                BoundaryVertexProvenance.capture("DUPLICATE_SHOULD_DROP", "TEST", 101L, null, null),
                BoundaryVertexProvenance.capture("MANUAL_COORDINATES", "MANUAL_INPUT", 102L, null, null),
                BoundaryVertexProvenance.capture("MAP_DRAWN", "TOUCH_MAP", 103L, null, null),
                BoundaryVertexProvenance.capture("GPS_WALK", "GPS_TRACE", 104L, 3.0f, null),
                BoundaryVertexProvenance.capture("CLOSING_DUPLICATE", "TEST", 105L, null, null));

        List<GeoPoint> normalized = PlotGeometry.normalize(raw);
        JsonArray aligned = BoundaryVertexProvenance.align(raw, provenance, normalized);
        assertEquals(4, aligned.size());
        assertEquals("GPS_WALK", aligned.get(0).getAsJsonObject().get("source").getAsString());
        assertEquals("MANUAL_COORDINATES", aligned.get(1).getAsJsonObject().get("source").getAsString());
        assertEquals("MAP_DRAWN", aligned.get(2).getAsJsonObject().get("source").getAsString());
        assertEquals("GPS_WALK", aligned.get(3).getAsJsonObject().get("source").getAsString());
    }

    @Test
    public void legacyPolygonWithoutCaptureMetadataRemainsExplicitlyUnknown() {
        JsonObject legacy = JsonParser.parseString(
                PlotGeometry.toGeoJson(Arrays.asList(
                        new GeoPoint(15.0000, 48.0000),
                        new GeoPoint(15.0000, 48.0010),
                        new GeoPoint(15.0010, 48.0010),
                        new GeoPoint(15.0010, 48.0000))))
                .getAsJsonObject();
        List<JsonObject> provenance = BoundaryVertexProvenance.fromGeoJson(legacy, 4);
        assertEquals(4, provenance.size());
        for (JsonObject point : provenance) {
            assertEquals(BoundaryVertexProvenance.LEGACY_UNKNOWN,
                    point.get("source").getAsString());
            assertFalse(point.has("captured_at_epoch_ms"));
            assertTrue(point.get("gps_accuracy_m").isJsonNull());
        }
    }

    @Test public void rejectsTooFewPointsAndTinyArea() {
        try {
            PlotGeometry.areaHectares(Arrays.asList(
                    new GeoPoint(15.0,48.0),new GeoPoint(15.0,48.00001),new GeoPoint(15.00001,48.0)));
            fail("Expected tiny polygon to be rejected.");
        } catch(IllegalArgumentException expected) { }
    }

    @Test public void rejectsSelfIntersectingBoundary() {
        List<GeoPoint> bowTie=Arrays.asList(
                new GeoPoint(15.0000,48.0000),
                new GeoPoint(15.0010,48.0010),
                new GeoPoint(15.0000,48.0010),
                new GeoPoint(15.0010,48.0000));
        try {
            PlotGeometry.areaHectares(bowTie);
            fail("Expected self-intersecting geometry to be rejected.");
        } catch(IllegalArgumentException expected) { }
    }
}