RootPulse crop reference matrix — scientific implementation note
Version: 1.0.0
Region: Hadramout, Yemen
Status: Published-reference baseline only; not locally calibrated; not approved for autonomous irrigation decisions.
1. Files and purpose
Machine-readable catalog:
android/rootpulse/src/main/assets/crop_reference_catalog.json
The catalog records Arabic/English crop names, crop coefficients, effective rooting-depth ranges, depletion fractions, crop height where available, source identifiers, and explicit missing values.
Each parameter is labelled as a published standard, published range, crop-group approximation, harvest-condition-dependent value, or missing. A null value means that the selected sources do not support a defensible number.
2. Scientific basis
FAO-56 Table 12 — crop coefficients
Table 12 reports single crop coefficients for non-stressed, well-managed crops under a standardized sub-humid climate (approximately RHmin 45% and wind speed at 2 m of 2 m/s). These are reference values, not Yemen-specific constants.
FAO-56 requires Kc_mid and Kc_end corrections when minimum relative humidity, wind speed and crop height differ from the standard conditions:
Kc = Kc_table + [0.04(u2 - 2) - 0.004(RHmin - 45)](h/3)^0.3
Kc_ini is particularly sensitive to wetting interval, wetted fraction, irrigation method and rainfall. FAO-56 describes tabulated Kc_ini as approximate planning values. Group-derived Kc_ini values are explicitly labelled as approximations.
FAO-56 Table 22 — root depth and depletion fraction
Table 22 supplies maximum effective rooting-depth ranges and p values for ETc near 5 mm/day. The larger rooting-depth values apply only where soil layering does not restrict roots; smaller values are more suitable for irrigation scheduling.
The depletion fraction changes with ETc:
p = p_table22 + 0.04(5 - ETc)
subject to FAO-56 limits 0.1–0.8. The catalog records p at ETc approximately 5 mm/day, not as an immutable constant.
Date palm
FAO-56 provides date-palm rooting depth and p references. A separate FAO date-palm chapter includes a Kc schedule example for Naute, Namibia. That location-specific example is deliberately not transferred as a Hadramout default. Date-palm Kc therefore remains null until an appropriate local source or field calibration is available.
3. Crop coverage
Reference parameters available in the selected FAO-56 tables: maize grain, grain sorghum, spring wheat, sesame, alfalfa hay (averaged cutting effects), potato, tomato, dry-bulb onion, garlic, radish, watermelon, and date palm (root depth and p only).
Registered but not yet parameterized: coconut/Al-Kazab, mango, papaya, lemon, pomegranate, guava, sidr, samar and qaradh. These crops remain visible in the catalog with null values; the software must not silently borrow coefficients from unrelated species.
4. Important integration constraint
The existing Java CropProfile model requires one numeric value for each Kc, stage duration, root depth and p. It is unsafe to load this reference matrix directly into CropProfile as though every crop were ready for operational calculation.
This JSON is a separate evidence/reference layer. An operational profile may be created only after:
the crop/cultivar and production purpose are identified;
a specific value is selected from any published range with a documented reason;
growth-stage dates/durations are observed or locally justified;
root depth and soil hydraulic values are selected for the actual field;
climate and irrigation wetting corrections are evaluated; and
provenance is retained for every parameter.
Do not mark any profile locally calibrated without field observations and validation.
5. Operational safety rules
Never replace null with zero, a midpoint or a guessed default.
Never collapse a published range without recording the selection rule.
Satellite vegetation indices and land-surface temperature are not direct measurements of root-zone soil water.
Do not calculate irrigation duration without a verified system flow rate.
Keep ETc, effective rainfall, net irrigation and gross irrigation separate.
This catalog is a scientific reference inventory, not a validated irrigation schedule for Hadramout.
6. Primary references
Allen, R.G., Pereira, L.S., Raes, D. and Smith, M. (1998). Crop Evapotranspiration — Guidelines for Computing Crop Water Requirements. FAO Irrigation and Drainage Paper 56. Tables 12 and 22.
https://www.wcc.nrcs.usda.gov/ftpref/wntsc/waterMgt/irrigation/fao56.pdf
FAO. Date Palm Irrigation, Chapter VII.
https://www.fao.org/4/Y4360E/y4360e0b.htm
7. Release gate
Validate JSON syntax and run repository CI after adding the asset. Passing CI confirms file/build integrity only; it does not establish agronomic suitability or local calibration.
