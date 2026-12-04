
package com.rootpulse.intelligence.models;

import java.util.ArrayList;
import java.util.Collections;
import java.util.EnumMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Immutable, thread-safe registry of scientific crop profiles.
 *
 * A crop may have multiple cultivars. Each profile is uniquely
 * identified by the combination of cropCode and cultivar.
 *
 * The catalog contains no invented crop coefficients or defaults.
 */
public final class CropCatalog {

    private final Map<String, Map<String, CropProfile>> profilesByCrop;
    private final Map<CropProfile.CropCategory, List<CropProfile>>
            profilesByCategory;
    private final List<CropProfile> allProfiles;

    /**
     * Creates an immutable catalog.
     *
     * An empty list is valid and creates an empty catalog.
     * Null lists, null profiles and duplicate crop/cultivar
     * combinations are rejected.
     */
    public CropCatalog(List<CropProfile> profiles) {

        if (profiles == null) {
            throw new IllegalArgumentException(
                    "Crop profile list cannot be null."
            );
        }

        Map<String, Map<String, CropProfile>> cropIndex =
                new LinkedHashMap<>();

        EnumMap<CropProfile.CropCategory, List<CropProfile>>
                categoryIndex =
                new EnumMap<>(CropProfile.CropCategory.class);

        for (CropProfile.CropCategory category
                : CropProfile.CropCategory.values()) {
            categoryIndex.put(category, new ArrayList<>());
        }

        List<CropProfile> orderedProfiles = new ArrayList<>();

        for (CropProfile profile : profiles) {

            if (profile == null) {
                throw new IllegalArgumentException(
                        "Crop catalog cannot contain null profiles."
                );
            }

            String cropCode = normalizeCropCode(
                    profile.getCropCode()
            );

            String cultivar = normalizeCultivar(
                    profile.getCultivar()
            );

            Map<String, CropProfile> cultivarIndex =
                    cropIndex.get(cropCode);

            if (cultivarIndex == null) {
                cultivarIndex = new LinkedHashMap<>();
                cropIndex.put(cropCode, cultivarIndex);
            }

            if (cultivarIndex.containsKey(cultivar)) {
                throw new IllegalArgumentException(
                        "Duplicate crop profile: "
                                + cropCode
                                + ", cultivar: "
                                + cultivar
                );
            }

            cultivarIndex.put(cultivar, profile);

            categoryIndex.get(profile.getCategory())
                    .add(profile);

            orderedProfiles.add(profile);
        }

        Map<String, Map<String, CropProfile>> immutableCropIndex =
                new LinkedHashMap<>();

        for (Map.Entry<String, Map<String, CropProfile>> entry
                : cropIndex.entrySet()) {

            immutableCropIndex.put(
                    entry.getKey(),
                    Collections.unmodifiableMap(
                            new LinkedHashMap<>(entry.getValue())
                    )
            );
        }

        this.profilesByCrop = Collections.unmodifiableMap(
                immutableCropIndex
        );

        EnumMap<CropProfile.CropCategory, List<CropProfile>>
                immutableCategoryIndex =
                new EnumMap<>(CropProfile.CropCategory.class);

        for (Map.Entry<CropProfile.CropCategory, List<CropProfile>>
                entry : categoryIndex.entrySet()) {

            immutableCategoryIndex.put(
                    entry.getKey(),
                    Collections.unmodifiableList(
                            new ArrayList<>(entry.getValue())
                    )
            );
        }

        this.profilesByCategory =
                Collections.unmodifiableMap(
                        immutableCategoryIndex
                );

        this.allProfiles = Collections.unmodifiableList(
                new ArrayList<>(orderedProfiles)
        );
    }

    /**
     * Finds an exact crop profile by crop code and cultivar.
     *
     * A null or blank cultivar identifies the profile whose
     * cultivar is unspecified.
     *
     * Returns null when no matching profile exists.
     */
    public CropProfile get(
            String cropCode,
            String cultivar
    ) {
        String normalizedCode = normalizeCropCode(cropCode);
        String normalizedCultivar = normalizeCultivar(cultivar);

        Map<String, CropProfile> cultivarIndex =
                profilesByCrop.get(normalizedCode);

        if (cultivarIndex == null) {
            return null;
        }

        return cultivarIndex.get(normalizedCultivar);
    }

    /**
     * Returns all profiles registered under one crop code.
     *
     * The returned list is immutable.
     */
    public List<CropProfile> getAllByCropCode(
            String cropCode
    ) {
        String normalizedCode = normalizeCropCode(cropCode);

        Map<String, CropProfile> cultivarIndex =
                profilesByCrop.get(normalizedCode);

        if (cultivarIndex == null) {
            return Collections.emptyList();
        }

        return Collections.unmodifiableList(
                new ArrayList<>(cultivarIndex.values())
        );
    }

    /**
     * Returns all profiles belonging to a crop category.
     *
     * The returned list is immutable.
     */
    public List<CropProfile> getByCategory(
            CropProfile.CropCategory category
    ) {
        if (category == null) {
            throw new IllegalArgumentException(
                    "Crop category is required."
            );
        }

        return profilesByCategory.get(category);
    }

    /**
     * Returns every registered crop profile.
     *
     * The returned list is immutable.
     */
    public List<CropProfile> getAll() {
        return allProfiles;
    }

    /**
     * Checks whether an exact crop/cultivar combination exists.
     */
    public boolean contains(
            String cropCode,
            String cultivar
    ) {
        return get(cropCode, cultivar) != null;
    }

    /**
     * Checks whether at least one cultivar exists for a crop code.
     */
    public boolean containsCrop(String cropCode) {
        String normalizedCode = normalizeCropCode(cropCode);

        Map<String, CropProfile> cultivarIndex =
                profilesByCrop.get(normalizedCode);

        return cultivarIndex != null && !cultivarIndex.isEmpty();
    }

    /**
     * Returns the total number of registered profiles.
     */
    public int size() {
        return allProfiles.size();
    }

    /**
     * Returns the number of distinct crop codes.
     */
    public int getDistinctCropCount() {
        return profilesByCrop.size();
    }

    /**
     * Indicates whether the catalog contains no profiles.
     */
    public boolean isEmpty() {
        return allProfiles.isEmpty();
    }

    private static String normalizeCropCode(String value) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException(
                    "Crop code is required."
            );
        }

        return value.trim().toUpperCase(Locale.ROOT);
    }

    private static String normalizeCultivar(String value) {
        if (value == null) {
            return "";
        }

        return value.trim().toLowerCase(Locale.ROOT);
    }
}
