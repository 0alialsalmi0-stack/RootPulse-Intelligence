package com.rootpulse.intelligence.data.reference;

import org.junit.Test;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

import static org.junit.Assert.*;

public class AgriculturalCalendarCatalogTest {

    @Test
    public void loadsSourcedHadhramautSeasonalCalendar() throws Exception {
        String json;
        try (InputStream input = getClass().getClassLoader()
                .getResourceAsStream("agricultural_calendar_hadhramaut_2018.json")) {
            assertNotNull("Bundled FAO-FSIS calendar asset must be available", input);
            json = new String(input.readAllBytes(), StandardCharsets.UTF_8);
        }

        AgriculturalCalendarCatalog catalog = AgriculturalCalendarCatalog.fromJson(json);

        assertEquals("ROOTPULSE_YEMEN_HADHRAMAUT_FSIS_2018", catalog.getCalendarId());
        assertFalse("Historical monthly reference must not authorize operational advice",
                catalog.isOperationalUseAllowed());
        assertTrue(catalog.getSources().containsKey("FAO_FSIS_HADHRAMAUT_2018"));
        assertTrue(catalog.getSources().containsKey("FAO_CROP_CALENDAR"));
        assertTrue(catalog.getSources().containsKey("FAO_DIEM_YEMEN_2023"));

        AgriculturalCalendarCatalog.CropSeason wheat = catalog.findCropSeason("WHEAT");
        assertNotNull(wheat);
        assertEquals(Arrays.asList("HARVEST"), wheat.getActivitiesForMonth(2));
        assertEquals(Arrays.asList("LAND_PREPARATION"), wheat.getActivitiesForMonth(9));
        assertEquals(Arrays.asList("PLANTING"), wheat.getActivitiesForMonth(10));
        assertEquals("FAO_FSIS_HADHRAMAUT_2018", wheat.getSourceId());

        AgriculturalCalendarCatalog.CropSeason tomato =
                catalog.findCropSeason("TOMATO_AUTUMN");
        assertNotNull(tomato);
        assertEquals(Arrays.asList("PLANTING"), tomato.getActivitiesForMonth(6));
        assertEquals(Arrays.asList("HARVEST"), tomato.getActivitiesForMonth(8));
        assertTrue(catalog.getCropSeasons().size() >= 20);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsCalendarMonthOutsideGregorianRange() {
        String json = "{\"calendar_id\":\"x\",\"title_ar\":\"x\","
                + "\"status\":\"x\",\"region\":{\"country\":\"x\","
                + "\"governorate\":\"x\",\"agro_ecological_zone\":\"x\"},"
                + "\"operational_use_allowed\":false,"
                + "\"sources\":[{\"id\":\"s\",\"citation\":\"c\","
                + "\"url\":\"https://example.org\",\"scope\":\"x\","
                + "\"evidence_class\":\"x\"}],"
                + "\"crops\":[{\"code\":\"x\",\"name_ar\":\"x\","
                + "\"name_en\":\"x\",\"season\":\"x\","
                + "\"activities\":{\"13\":[\"PLANTING\"]}}]}";
        AgriculturalCalendarCatalog.fromJson(json);
    }
}
