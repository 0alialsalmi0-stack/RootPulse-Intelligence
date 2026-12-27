package com.rootpulse.intelligence;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Color;
import android.graphics.Insets;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.ArrayAdapter;
import android.widget.TextView;
import android.widget.Toast;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;
import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.local.FarmPlotBoundaryRepository;
import com.rootpulse.intelligence.data.local.PlotRepository;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalogLoader;
import com.rootpulse.intelligence.data.reference.HadramoutReferenceDataRepository;
import com.rootpulse.intelligence.geo.PlotGeometry;
import com.rootpulse.intelligence.geo.BoundaryVertexProvenance;
import com.rootpulse.intelligence.geo.FarmLocationLinkParser;
import com.rootpulse.intelligence.geo.OfflineMapPackPolicy;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;

import org.maplibre.android.MapLibre;
import org.maplibre.android.camera.CameraUpdateFactory;
import org.maplibre.android.geometry.LatLng;
import org.maplibre.android.geometry.LatLngBounds;
import org.maplibre.android.maps.MapLibreMap;
import org.maplibre.android.maps.MapView;
import org.maplibre.android.maps.Style;
import org.maplibre.android.module.http.HttpRequestUtil;
import org.maplibre.android.offline.OfflineManager;
import org.maplibre.android.offline.OfflineRegion;
import org.maplibre.android.offline.OfflineRegionError;
import org.maplibre.android.offline.OfflineRegionStatus;
import org.maplibre.android.offline.OfflineTilePyramidRegionDefinition;
import org.maplibre.android.plugins.annotation.FillManager;
import org.maplibre.android.plugins.annotation.FillOptions;
import org.maplibre.android.plugins.annotation.LineManager;
import org.maplibre.android.plugins.annotation.LineOptions;
import org.maplibre.android.plugins.annotation.OnSymbolDragListener;
import org.maplibre.android.plugins.annotation.Symbol;
import org.maplibre.android.plugins.annotation.SymbolManager;
import org.maplibre.android.plugins.annotation.SymbolOptions;
import org.maplibre.android.utils.ColorUtils;

import com.rootpulse.intelligence.geo.GeoPoint;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import okhttp3.Dispatcher;
import okhttp3.OkHttpClient;
import okhttp3.Request;

/**
 * Farmer-first plot editor rendered with MapLibre Native and OpenFreeMap.
 * The saved polygon remains the source of truth; the map centre is only a
 * weather/location anchor when the farm has no previously recorded point.
 */
public final class PlotBoundaryActivity extends Activity {
    public static final String EXTRA_FARM_ID =
            "com.rootpulse.intelligence.EXTRA_PLOT_FARM_ID";

    private static final String MAP_STYLE_URI =
            "https://tiles.openfreemap.org/styles/liberty";
    // Neutral Yemen overview: never imply that an unlocated farm is in Sana'a
    // or use the handset's current position as a substitute.
    private static final double DEFAULT_MAP_CENTER_LAT = 15.5;
    private static final double DEFAULT_MAP_CENTER_LON = 47.5;
    private static final double DEFAULT_MAP_ZOOM = 5.0;
    private static final String VERTEX_ICON = "rootpulse-boundary-vertex";
    private static final String LOCATION_ICON = "rootpulse-device-location";
    private static final int REQUEST_LOCATION = 862;
    private static final double MAX_TRACK_ACCURACY_M = 20.0;
    private static final double MIN_TRACK_SPACING_M = 2.5;
    private static final double MAX_CENTER_ACCURACY_M = 1000.0;
    private static final long LOCATION_TIMEOUT_MS = 30000L;
    private static final long OFFLINE_MAP_MAX_RESOURCE_BYTES = 40_000_000L;
    private static final long OFFLINE_MAP_PROVIDER_TILE_LIMIT = 6000L;
    private static volatile boolean mapHttpClientConfigured;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService databaseExecutor = Executors.newSingleThreadExecutor();
    private final List<GeoPoint> vertices = new ArrayList<>();
    private final List<JsonObject> vertexProvenance = new ArrayList<>();
    private volatile boolean activityDestroyed;
    private boolean saveInProgress;
    private boolean editingLoadPending;
    private boolean activityStarted;
    private boolean activityResumed;
    private boolean locationEntryRequested;
    private boolean plotGeometryLoading;
    private String pendingEditingPlotId;
    private Button saveButton;
    private LinearLayout boundaryControls;

    private FarmRepository farms;
    private PlotRepository plots;
    private FarmPlotBoundaryRepository boundaryRepository;
    private FarmProfile farm;
    private MapView mapView;
    private MapLibreMap map;
    private Style mapStyle;
    private FillManager fillManager;
    private LineManager lineManager;
    private SymbolManager vertexSymbolManager;
    private SymbolManager deviceSymbolManager;
    private Symbol currentLocationSymbol;

    private EditText nameInput;
    private Spinner cropSelector;
    private final List<String> plotCropCodes = new ArrayList<>();
    private final List<String> plotCropLabels = new ArrayList<>();
    private ArrayAdapter<String> plotCropAdapter;
    private TextView statusText;
    private TextView areaText;
    private Button walkButton;
    private Button retryMapButton;
    private Button offlineMapButton;
    private OfflineRegion activeOfflineRegion;
    private OfflineRegion.OfflineRegionObserver activeOfflineRegionObserver;

    private LocationManager locationManager;
    private LocationListener locationListener;
    private Runnable locationTimeout;
    private boolean walking;
    private boolean acquiringLocation;
    private boolean pendingWalkStart;
    private boolean suggestedBoundary;
    private boolean userEditedBoundary;
    private boolean resumeLocationAfterSettings;
    private boolean resumeWalkAfterSettings;
    private boolean pendingAutoLocate;
    private boolean selectingFarmCenter;
    private boolean mapInitialized;
    private PlotProfile editing;
    private Bundle pendingRestoreState;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        MapLibre.getInstance(this);
        configureMapHttpClient();

        String farmId = getIntent().getStringExtra(EXTRA_FARM_ID);
        if (farmId == null || farmId.trim().isEmpty()) {
            Toast.makeText(this, "لم يتم تحديد المزرعة. ارجع إلى قائمة المزارع واخترها أولاً.",
                    Toast.LENGTH_LONG).show();
            setResult(RESULT_CANCELED);
            finish();
            return;
        }

        farms = new FarmRepository(this);
        plots = new PlotRepository(this);
        boundaryRepository = new FarmPlotBoundaryRepository(this);
        pendingRestoreState = state;
        setContentView(createLoadingView());
        final String requestedFarmId = farmId.trim();
        databaseExecutor.execute(() -> {
            FarmProfile loadedFarm = null;
            Exception loadError = null;
            try {
                loadedFarm = farms.getById(requestedFarmId);
            } catch (Exception exception) {
                loadError = exception;
            }
            final FarmProfile result = loadedFarm;
            final Exception error = loadError;
            mainHandler.post(() -> {
                if (activityDestroyed || isFinishing() || isDestroyed()) return;
                if (error != null || result == null) {
                    Toast.makeText(this, error == null
                                    ? "تعذر العثور على المزرعة المحددة. أعد فتحها من قائمة المزارع."
                                    : "تعذر تحميل بيانات المزرعة. حاول مرة أخرى.",
                            Toast.LENGTH_LONG).show();
                    setResult(RESULT_CANCELED);
                    finish();
                    return;
                }
                farm = result;
                initializeBoundaryEditor(state);
            });
        });
    }

    private View createLoadingView() {
        TextView loading = new TextView(this);
        loading.setText("جارٍ تحميل بيانات المزرعة...");
        loading.setTextSize(18);
        loading.setTextColor(Color.rgb(28, 65, 48));
        loading.setGravity(Gravity.CENTER);
        loading.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        loading.setBackgroundColor(Color.rgb(247, 249, 247));
        return loading;
    }

    private void initializeBoundaryEditor(Bundle state) {
        if (activityDestroyed || isFinishing() || isDestroyed()) return;
        setContentView(buildUi());
        mapView.onCreate(state);
        if (activityStarted) mapView.onStart();
        if (activityResumed) mapView.onResume();

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            getWindow().setDecorFitsSystemWindows(false);
        }
        View root = findViewById(android.R.id.content);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            int top;
            int bottom;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars());
                top = bars.top;
                bottom = bars.bottom;
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
            }
            view.setPadding(dp(10), top + dp(6), dp(10), bottom + dp(6));
            return insets;
        });
        root.requestApplyInsets();
        mapView.addOnDidFailLoadingMapListener(errorMessage -> {
            if (activityDestroyed || isFinishing() || statusText == null) return;
            statusText.setText("تعذر تحميل خرائط OpenFreeMap. تحقق من الإنترنت ثم اضغط «إعادة تحميل الخريطة». "
                    + "يمكنك استخدام GPS للمشي، لكن يلزم ظهور الخريطة لمراجعة الرسم يدوياً.");
            if (retryMapButton != null) {
                retryMapButton.setEnabled(true);
                retryMapButton.setVisibility(View.VISIBLE);
            }
        });
        // Never center a farm map on the handset automatically. The handset may be
        // hundreds of kilometres away; location is used only after an explicit choice.
        mapView.getMapAsync(mapLibreMap -> {
            if (activityDestroyed || isFinishing() || isDestroyed()) return;
            map = mapLibreMap;
            map.getUiSettings().setRotateGesturesEnabled(false);
            map.getUiSettings().setTiltGesturesEnabled(false);
            map.addOnMapClickListener(point -> {
                if (saveInProgress || walking || fillManager == null) return false;
                if (selectingFarmCenter) {
                    selectingFarmCenter = false;
                    persistFarmCenter(new GeoPoint(point.getLatitude(), point.getLongitude()),
                            FarmProfile.LOCATION_MANUAL);
                    return true;
                }
                if (suggestedBoundary) {
                    clearVertexData();
                    suggestedBoundary = false;
                    statusText.setText("بدأ رسم حدود جديدة. أضف نقاط الزوايا بالترتيب.");
                }
                userEditedBoundary = true;
                appendVertex(new GeoPoint(point.getLatitude(), point.getLongitude()),
                        BoundaryVertexProvenance.capture(
                                BoundaryVertexProvenance.MAP_DRAWN, "TOUCH_MAP",
                                System.currentTimeMillis(), null, null));
                refreshBoundary();
                return true;
            });
            loadMapStyle();
        });
    }

    private void loadMapStyle() {
        if (map == null) return;
        if (fillManager != null) fillManager.onDestroy();
        if (lineManager != null) lineManager.onDestroy();
        if (vertexSymbolManager != null) vertexSymbolManager.onDestroy();
        if (deviceSymbolManager != null) deviceSymbolManager.onDestroy();
        fillManager = null;
        lineManager = null;
        vertexSymbolManager = null;
        deviceSymbolManager = null;
        mapStyle = null;
        map.setStyle(new Style.Builder().fromUri(MAP_STYLE_URI), style -> {
            if (activityDestroyed || isFinishing() || isDestroyed()) return;
            mapStyle = style;
            configureMapStyle();
            configureAnnotationManagers();

            if (!mapInitialized) {
                if (pendingRestoreState != null) {
                    restoreVertices(pendingRestoreState);
                    pendingRestoreState = null;
                } else {
                    boolean hasFarmCenter = farm.getLatitude() != null
                            && farm.getLongitude() != null;
                    LatLng center = hasFarmCenter
                            ? new LatLng(farm.getLatitude(), farm.getLongitude())
                            : new LatLng(DEFAULT_MAP_CENTER_LAT, DEFAULT_MAP_CENTER_LON);
                    map.moveCamera(CameraUpdateFactory.newLatLngZoom(
                            center, hasFarmCenter ? 17.5 : DEFAULT_MAP_ZOOM));
                    // A farm centre is only a location anchor. Never invent plot geometry from it.
                }
                mapInitialized = true;
            }
            refreshBoundary();
            if (retryMapButton != null) {
                retryMapButton.setVisibility(View.GONE);
                retryMapButton.setEnabled(true);
            }
            if (pendingAutoLocate && hasAnyLocationPermission()) {
                pendingAutoLocate = false;
                acquireCurrentLocation();
            } else if (statusText != null && !suggestedBoundary
                    && vertices.size() < 3) {
                boolean hasFarmCenter = farm.getLatitude() != null
                        && farm.getLongitude() != null;
                statusText.setText(hasFarmCenter
                        ? "الخريطة جاهزة عند موقع المزرعة. قرّب إلى أرضك ثم أضف زوايا القطعة."
                        : "الخريطة تعرض اليمن على نطاق عام. قرّب إلى منطقة مزرعتك أولاً؛ لا نستخدم موقع الهاتف ولا نفترض أن المزرعة في صنعاء.");
            }
        });
    }

    private View buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        root.setBackgroundColor(Color.rgb(247, 249, 247));
        root.setClipToPadding(false);

        TextView title = new TextView(this);
        title.setText("حدود القطعة الزراعية");
        title.setTextColor(Color.rgb(28, 65, 48));
        title.setTextSize(19);
        title.setTypeface(null, android.graphics.Typeface.BOLD);
        title.setGravity(Gravity.CENTER_VERTICAL);
        title.setPadding(dp(4), 0, dp(4), dp(5));
        root.addView(title, new LinearLayout.LayoutParams(-1, dp(42)));

        FrameLayout mapFrame = new FrameLayout(this);
        mapView = new MapView(this);
        mapView.setContentDescription("خريطة تفاعلية. انقر لإضافة زوايا القطعة واسحب العلامات لتعديلها.");
        mapFrame.addView(mapView, new FrameLayout.LayoutParams(-1, -1));

        Button locate = button("موقعي", true);
        FrameLayout.LayoutParams locateParams = new FrameLayout.LayoutParams(
                -2, dp(44), Gravity.TOP | Gravity.END);
        locateParams.setMargins(dp(8), dp(8), dp(8), 0);
        mapFrame.addView(locate, locateParams);
        locate.setText("موقعي الآن");
        locate.setOnClickListener(v -> confirmUseDeviceLocation());

        LinearLayout zoomControls = new LinearLayout(this);
        zoomControls.setOrientation(LinearLayout.VERTICAL);
        FrameLayout.LayoutParams zoomParams = new FrameLayout.LayoutParams(
                dp(48), dp(96), Gravity.BOTTOM | Gravity.END);
        zoomParams.setMargins(0, 0, dp(8), dp(34));
        Button zoomIn = button("+", false);
        zoomIn.setTextSize(22);
        zoomIn.setOnClickListener(v -> {
            if (map != null) map.animateCamera(CameraUpdateFactory.zoomIn(), 180);
        });
        Button zoomOut = button("−", false);
        zoomOut.setTextSize(22);
        zoomOut.setOnClickListener(v -> {
            if (map != null) map.animateCamera(CameraUpdateFactory.zoomOut(), 180);
        });
        zoomControls.addView(zoomIn, new LinearLayout.LayoutParams(-1, 0, 1f));
        zoomControls.addView(zoomOut, new LinearLayout.LayoutParams(-1, 0, 1f));
        mapFrame.addView(zoomControls, zoomParams);

        TextView attribution = new TextView(this);
        attribution.setText("© OpenFreeMap • © OpenStreetMap contributors • OpenMapTiles");
        attribution.setTextSize(9);
        attribution.setTextColor(Color.DKGRAY);
        attribution.setBackgroundColor(0xddffffff);
        attribution.setPadding(dp(5), dp(2), dp(5), dp(2));
        FrameLayout.LayoutParams attributionParams = new FrameLayout.LayoutParams(
                -2, -2, Gravity.BOTTOM | Gravity.START);
        attributionParams.setMargins(dp(6), 0, 0, dp(6));
        mapFrame.addView(attribution, attributionParams);

        root.addView(mapFrame, new LinearLayout.LayoutParams(-1, 0, 1f));

        ScrollView controlsScroll = new ScrollView(this);
        controlsScroll.setFillViewport(false);
        controlsScroll.setVerticalScrollBarEnabled(false);
        LinearLayout controls = new LinearLayout(this);
        boundaryControls = controls;
        controls.setOrientation(LinearLayout.VERTICAL);
        controls.setPadding(0, dp(5), 0, dp(2));
        controlsScroll.addView(controls);
        root.addView(controlsScroll, new LinearLayout.LayoutParams(-1, dp(224)));

        nameInput = new EditText(this);
        nameInput.setSingleLine(true);
        nameInput.setTextSize(15);
        nameInput.setMinHeight(dp(46));
        nameInput.setPadding(dp(12), dp(6), dp(12), dp(6));
        nameInput.setHint("اسم القطعة — مثال: الحقل الشمالي");
        nameInput.setTextDirection(View.TEXT_DIRECTION_RTL);
        controls.addView(nameInput, new LinearLayout.LayoutParams(-1, dp(48)));

        addPlotCropSelector(controls);

        areaText = smallText("المساحة: أضف الحدود أو راجع الاقتراح الأولي.");
        controls.addView(areaText);
        statusText = smallText("جارٍ تحميل خريطة OpenFreeMap...");
        statusText.setTextColor(Color.rgb(64, 86, 72));
        controls.addView(statusText);
        retryMapButton = button("إعادة تحميل الخريطة", false);
        retryMapButton.setVisibility(View.GONE);
        retryMapButton.setOnClickListener(v -> {
            retryMapButton.setEnabled(false);
            statusText.setText("جارٍ إعادة تحميل الخريطة...");
            loadMapStyle();
        });
        controls.addView(retryMapButton, new LinearLayout.LayoutParams(-1, dp(42)));

        Button farmCenterButton = button(
                farm.getLatitude() != null && farm.getLongitude() != null
                        ? "تعديل موقع المزرعة" : "تحديد موقع المزرعة", false);
        farmCenterButton.setOnClickListener(v -> beginFarmCenterMapSelection());
        controls.addView(farmCenterButton, new LinearLayout.LayoutParams(-1, dp(44)));

        offlineMapButton = button("تحميل خريطة المزرعة دون إنترنت", false);
        offlineMapButton.setOnClickListener(v -> confirmOfflineMapDownload());
        controls.addView(offlineMapButton, new LinearLayout.LayoutParams(-1, dp(42)));

        LinearLayout row1 = row();
        walkButton = button("كيف تريد تحديد الأرض؟", true);
        walkButton.setOnClickListener(v -> {
            if (walking) stopWalking(); else showBoundaryMethods();
        });
        addWeighted(row1, walkButton);
        controls.addView(row1);

        LinearLayout row2 = row();
        Button undo = button("تراجع عن آخر نقطة", false);
        undo.setOnClickListener(v -> {
            if (!vertices.isEmpty()) {
                vertices.remove(vertices.size() - 1);
                if (!vertexProvenance.isEmpty()) {
                    vertexProvenance.remove(vertexProvenance.size() - 1);
                }
                suggestedBoundary = false;
                userEditedBoundary = true;
                refreshBoundary();
            }
        });
        Button clear = button("مسح الرسم", false);
        clear.setOnClickListener(v -> {
            if (walking) stopWalking();
            clearVertexData();
            suggestedBoundary = false;
            userEditedBoundary = true;
            refreshBoundary();
            statusText.setText("تم مسح الرسم. افتح «كيف تريد تحديد الأرض؟» لاختيار طريقة جديدة.");
        });
        Button existing = button("قطعة محفوظة", false);
        existing.setOnClickListener(v -> chooseExistingPlot());
        addWeighted(row2, undo);
        addWeighted(row2, clear);
        addWeighted(row2, existing);
        controls.addView(row2);

        saveButton = button("حفظ حدود القطعة", true);
        saveButton.setTextSize(16);
        saveButton.setMinHeight(dp(50));
        saveButton.setOnClickListener(v -> savePlot());
        root.addView(saveButton, new LinearLayout.LayoutParams(-1, dp(52)));
        return root;
    }


    private void confirmOfflineMapDownload() {
        if (offlineMapButton == null || map == null || saveInProgress) {
            Toast.makeText(this, "انتظر حتى تجهز الخريطة أولاً.", Toast.LENGTH_LONG).show();
            return;
        }
        GeoPoint farmCenter = farm.getLatitude() != null && farm.getLongitude() != null
                ? new GeoPoint(farm.getLatitude(), farm.getLongitude()) : null;
        final OfflineMapPackPolicy.Bounds bounds;
        final long estimatedTiles;
        try {
            bounds = OfflineMapPackPolicy.aroundFarmOrPlot(vertices, farmCenter);
            if (bounds == null) {
                Toast.makeText(this,
                        "حدّد موقع المزرعة أولاً، أو ارسم حدود القطعة، ثم اطلب تنزيل الخريطة.",
                        Toast.LENGTH_LONG).show();
                return;
            }
            estimatedTiles = OfflineMapPackPolicy.estimateTileCount(
                    bounds, OfflineMapPackPolicy.MIN_ZOOM, OfflineMapPackPolicy.MAX_ZOOM);
        } catch (IllegalArgumentException invalid) {
            Toast.makeText(this, "تعذر تحديد مساحة آمنة لتنزيل الخريطة.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        if (estimatedTiles > OfflineMapPackPolicy.MAX_ESTIMATED_TILES) {
            Toast.makeText(this,
                    "المساحة كبيرة لتنزيل آمن واحد. استخدم حدود قطعة أصغر أو قرّب نطاق المزرعة.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("تنزيل خريطة المزرعة")
                .setMessage("سيتم تنزيل خريطة المنطقة المحيطة بالمزرعة أو القطعة الحالية فقط. "
                        + "التقدير المحافظ: " + estimatedTiles + " بلاطة عبر مستويات تقريب 12–17. "
                        + "يُسمح لكل تنزيل بحد أقصى 3,000 بلاطة و50 ميغابايت؛ "
                        + "يوقف RootPulse الحزمة عند 40 ميغابايت كهامش أمان. "
                        + "قد يحتاج التنزيل إلى اتصال ووقت، ويُحفظ على هذا الهاتف فقط. "
                        + "هذا ليس تنزيل خريطة محافظة أو دولة كاملة.")
                .setNegativeButton("إلغاء", null)
                .setPositiveButton("تنزيل على هذا الهاتف",
                        (dialog, which) -> beginOfflineMapDownload(bounds))
                .show();
    }

    private void beginOfflineMapDownload(OfflineMapPackPolicy.Bounds bounds) {
        if (offlineMapButton != null) offlineMapButton.setEnabled(false);
        statusText.setText("يجري فحص الخرائط المحفوظة لهذا الهاتف...");
        OfflineManager manager = OfflineManager.getInstance(getApplicationContext());
        manager.setOfflineMapboxTileCountLimit(OFFLINE_MAP_PROVIDER_TILE_LIMIT);
        final String boundsKey = String.format(Locale.ROOT, "%.5f,%.5f,%.5f,%.5f",
                bounds.south, bounds.west, bounds.north, bounds.east);
        manager.listOfflineRegions(new OfflineManager.ListOfflineRegionsCallback() {
            @Override
            public void onList(OfflineRegion[] regions) {
                if (regions != null) {
                    for (OfflineRegion region : regions) {
                        if (offlineRegionBelongsToFarm(region, boundsKey)) {
                            attachOfflineMapObserver(region);
                            region.getStatus(new OfflineRegion.OfflineRegionStatusCallback() {
                                @Override
                                public void onStatus(OfflineRegionStatus status) {
                                    if (status != null && status.isComplete()) {
                                        region.setDownloadState(OfflineRegion.STATE_INACTIVE);
                                        updateOfflineMapStatus(
                                                "خريطة هذه المنطقة محفوظة بالفعل دون إنترنت.",
                                                true);
                                    } else {
                                        region.setDownloadState(OfflineRegion.STATE_ACTIVE);
                                        updateOfflineMapStatus(
                                                "استئناف تنزيل خريطة المنطقة المحفوظة سابقاً...",
                                                false);
                                    }
                                }

                                @Override
                                public void onError(String error) {
                                    updateOfflineMapStatus(
                                            "تعذر قراءة حالة الخريطة المحفوظة. أعد المحاولة عند توفر الاتصال.",
                                            true);
                                }
                            });
                            return;
                        }
                    }
                }
                createOfflineMapRegion(manager, bounds, boundsKey);
            }

            @Override
            public void onError(String error) {
                updateOfflineMapStatus(
                        "تعذر فحص مساحة الخرائط المحفوظة. لم يبدأ أي تنزيل.",
                        true);
            }
        });
    }

    private boolean offlineRegionBelongsToFarm(OfflineRegion region, String boundsKey) {
        if (region == null || region.getMetadata() == null) return false;
        try {
            JsonObject metadata = JsonParser.parseString(
                    new String(region.getMetadata(), StandardCharsets.UTF_8)).getAsJsonObject();
            return metadata.has("application")
                    && "RootPulse".equals(metadata.get("application").getAsString())
                    && metadata.has("farm_id")
                    && farm.getFarmId().equals(metadata.get("farm_id").getAsString())
                    && metadata.has("bounds_key")
                    && boundsKey.equals(metadata.get("bounds_key").getAsString());
        } catch (RuntimeException invalidMetadata) {
            return false;
        }
    }

    private static synchronized void configureMapHttpClient() {
        if (mapHttpClientConfigured) return;
        Dispatcher dispatcher = new Dispatcher();
        dispatcher.setMaxRequests(4);
        dispatcher.setMaxRequestsPerHost(4);
        OkHttpClient client = new OkHttpClient.Builder()
                .dispatcher(dispatcher)
                .addInterceptor(chain -> {
                    Request identified = chain.request().newBuilder()
                            .header("User-Agent", "RootPulse-Android/1.0 (OpenFreeMap offline maps)")
                            .build();
                    return chain.proceed(identified);
                })
                .build();
        HttpRequestUtil.setOkHttpClient(client);
        mapHttpClientConfigured = true;
    }

    private void createOfflineMapRegion(
            OfflineManager manager, OfflineMapPackPolicy.Bounds bounds, String boundsKey) {
        LatLngBounds mapBounds = new LatLngBounds.Builder()
                .include(new LatLng(bounds.north, bounds.east))
                .include(new LatLng(bounds.south, bounds.west))
                .build();
        OfflineTilePyramidRegionDefinition definition =
                new OfflineTilePyramidRegionDefinition(
                        MAP_STYLE_URI, mapBounds,
                        OfflineMapPackPolicy.MIN_ZOOM,
                        OfflineMapPackPolicy.MAX_ZOOM, 1.0f);
        JsonObject metadata = new JsonObject();
        metadata.addProperty("application", "RootPulse");
        metadata.addProperty("schema_version", 1);
        metadata.addProperty("farm_id", farm.getFarmId());
        metadata.addProperty("bounds_key", boundsKey);
        metadata.addProperty("created_at_epoch_ms", System.currentTimeMillis());
        manager.createOfflineRegion(
                definition, metadata.toString().getBytes(StandardCharsets.UTF_8),
                new OfflineManager.CreateOfflineRegionCallback() {
                    @Override
                    public void onCreate(OfflineRegion region) {
                        attachOfflineMapObserver(region);
                        region.setDownloadState(OfflineRegion.STATE_ACTIVE);
                        updateOfflineMapStatus(
                                "بدأ تنزيل خريطة المزرعة. يمكنك متابعة التقدم هنا؛ ستبقى بيانات المزرعة محفوظة محلياً.",
                                false);
                    }

                    @Override
                    public void onError(String error) {
                        updateOfflineMapStatus(
                                "تعذر بدء تنزيل الخريطة. تحقق من الاتصال ثم حاول مجدداً.",
                                true);
                    }
                });
    }

    private void attachOfflineMapObserver(OfflineRegion region) {
        activeOfflineRegion = region;
        activeOfflineRegionObserver = new OfflineRegion.OfflineRegionObserver() {
            @Override
            public void onStatusChanged(OfflineRegionStatus status) {
                if (status == null) return;
                long bytes = status.getCompletedResourceSize();
                if (bytes >= OFFLINE_MAP_MAX_RESOURCE_BYTES) {
                    deleteIncompleteOfflineMapRegion(region,
                            "أوقف RootPulse التنزيل عند بلوغ حد الأمان 40 ميغابايت، "
                                    + "وحذف الحزمة غير المكتملة لتحرير المساحة. "
                                    + "جرّب تحديد نطاق أصغر.");
                    return;
                }
                if (status.isComplete()) {
                    region.setDownloadState(OfflineRegion.STATE_INACTIVE);
                    long megabytes = bytes / (1024L * 1024L);
                    updateOfflineMapStatus(
                            "اكتمل حفظ خريطة المنطقة على هذا الهاتف (" + megabytes
                                    + " ميغابايت). ستظهر عند توفر حزمة الخرائط دون إنترنت.",
                            true);
                    return;
                }
                long megabytes = bytes / (1024L * 1024L);
                updateOfflineMapStatus(
                        "تنزيل الخريطة جارٍ: " + status.getCompletedTileCount()
                                + " بلاطة مكتملة، " + megabytes + " ميغابايت.",
                        false);
            }

            @Override
            public void onError(OfflineRegionError error) {
                updateOfflineMapStatus(
                        "تعذر تحميل بعض عناصر الخريطة. سيحاول MapLibre استعادتها عند عودة الاتصال.",
                        true);
            }

            @Override
            public void mapboxTileCountLimitExceeded(long limit) {
                deleteIncompleteOfflineMapRegion(region,
                        "بلغ تخزين الخرائط على الهاتف الحد المتاح (" + limit
                                + "). حُذفت الحزمة الجزئية ولم تُعرض كخريطة جاهزة.");
            }
        };
        region.setObserver(activeOfflineRegionObserver);
    }

    private void deleteIncompleteOfflineMapRegion(
            OfflineRegion region, String completionMessage) {
        if (region == null) {
            updateOfflineMapStatus(completionMessage, true);
            return;
        }
        if (activeOfflineRegion == region) {
            activeOfflineRegion = null;
            activeOfflineRegionObserver = null;
        }
        try {
            region.setDownloadState(OfflineRegion.STATE_INACTIVE);
            region.setObserver(null);
            region.delete(new OfflineRegion.OfflineRegionDeleteCallback() {
                @Override
                public void onDelete() {
                    updateOfflineMapStatus(completionMessage, true);
                }

                @Override
                public void onError(String error) {
                    updateOfflineMapStatus(
                            completionMessage + " تعذر حذف سجل الحزمة الجزئية تلقائياً؛ "
                                    + "لا تعتبرها خريطة Offline مكتملة.",
                            true);
                }
            });
        } catch (RuntimeException cleanupFailure) {
            updateOfflineMapStatus(
                    completionMessage + " تعذر تنظيف سجل الحزمة تلقائياً؛ "
                            + "لا تعتبرها خريطة Offline مكتملة.",
                    true);
        }
    }

    private void updateOfflineMapStatus(String message, boolean allowRetry) {
        mainHandler.post(() -> {
            if (activityDestroyed || isFinishing() || isDestroyed()) return;
            if (statusText != null) statusText.setText(message);
            if (offlineMapButton != null) offlineMapButton.setEnabled(allowRetry);
        });
    }

    private void addPlotCropSelector(LinearLayout parent) {
        parent.addView(smallText("محصول هذه القطعة"));
        cropSelector = new Spinner(this);
        cropSelector.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        cropSelector.setMinimumHeight(dp(52));
        cropSelector.setContentDescription("المحصول الخاص بهذه القطعة");

        plotCropCodes.clear();
        plotCropLabels.clear();
        plotCropCodes.add("");
        plotCropLabels.add("🌱 اختر محصول القطعة");
        try {
            CropReferenceCatalog catalog = CropReferenceCatalogLoader.load(
                    getAssets(), HadramoutReferenceDataRepository.CROP_ASSET);
            List<CropReferenceCatalog.CropReferenceRecord> crops =
                    new ArrayList<>(catalog.getCrops().values());
            Collections.sort(crops, new Comparator<CropReferenceCatalog.CropReferenceRecord>() {
                @Override
                public int compare(
                        CropReferenceCatalog.CropReferenceRecord first,
                        CropReferenceCatalog.CropReferenceRecord second) {
                    String a = first.getNameArabic();
                    String b = second.getNameArabic();
                    if (a == null) return b == null ? 0 : 1;
                    if (b == null) return -1;
                    return a.compareToIgnoreCase(b);
                }
            });
            for (CropReferenceCatalog.CropReferenceRecord crop : crops) {
                addPlotCropOption(crop.getCode(),
                        crop.getNameArabic() == null ? crop.getCode() : crop.getNameArabic());
            }
        } catch (Exception unavailable) {
            // Keep the selector explicit and fail closed; never substitute the farm crop
            // when the reference catalogue cannot be loaded.
        }
        ensurePlotCropOption(farm.getCropCode(), "محصول المزرعة المسجل");
        plotCropAdapter = new ArrayAdapter<>(
                this, android.R.layout.simple_spinner_item, plotCropLabels);
        plotCropAdapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        cropSelector.setAdapter(plotCropAdapter);
        cropSelector.setEnabled(plotCropCodes.size() > 1);
        parent.addView(cropSelector, new LinearLayout.LayoutParams(-1, dp(52)));
        selectPlotCropCode(farm.getCropCode());
    }

    private void addPlotCropOption(String code, String label) {
        if (code == null || code.trim().isEmpty() || plotCropCodes.contains(code)) return;
        plotCropCodes.add(code);
        plotCropLabels.add("🌱 " + label);
    }

    private void ensurePlotCropOption(String code, String labelPrefix) {
        if (code == null || code.trim().isEmpty() || plotCropCodes.contains(code)) return;
        addPlotCropOption(code, labelPrefix + ": " + code);
        if (plotCropAdapter != null) plotCropAdapter.notifyDataSetChanged();
    }

    private void selectPlotCropCode(String code) {
        if (cropSelector == null || code == null || code.trim().isEmpty()) return;
        ensurePlotCropOption(code, "المحصول المسجل سابقاً");
        int index = plotCropCodes.indexOf(code);
        if (index > 0) cropSelector.setSelection(index);
    }

    private String selectedPlotCropCodeOrNull() {
        if (cropSelector == null) return null;
        int position = cropSelector.getSelectedItemPosition();
        return position > 0 && position < plotCropCodes.size()
                ? plotCropCodes.get(position) : null;
    }

    private String selectedPlotCropCode() {
        String code = selectedPlotCropCodeOrNull();
        if (code == null) {
            throw new IllegalArgumentException("اختر محصول هذه القطعة من القائمة.");
        }
        return resolveSelectedPlotCropCode(plotCropCodes,
                cropSelector == null ? 0 : cropSelector.getSelectedItemPosition());
    }

    static String resolveSelectedPlotCropCode(List<String> codes, int position) {
        if (codes == null || position <= 0 || position >= codes.size()
                || codes.get(position) == null || codes.get(position).trim().isEmpty()) {
            throw new IllegalArgumentException("اختر محصول هذه القطعة من القائمة.");
        }
        return codes.get(position);
    }

    private void appendVertex(GeoPoint point, JsonObject provenance) {
        vertices.add(point);
        vertexProvenance.add(provenance == null
                ? BoundaryVertexProvenance.legacyUnknown() : provenance.deepCopy());
    }

    private void clearVertexData() {
        vertices.clear();
        vertexProvenance.clear();
    }

    private void replaceAllVertices(
            List<GeoPoint> points, String source, String method,
            long capturedAtEpochMillis, Float gpsAccuracyMeters) {
        clearVertexData();
        for (GeoPoint point : points) {
            appendVertex(point, BoundaryVertexProvenance.capture(
                    source, method, capturedAtEpochMillis, gpsAccuracyMeters, null));
        }
    }

    private String encodeVertexProvenance() {
        JsonArray array = new JsonArray();
        for (int i = 0; i < vertices.size(); i++) {
            JsonObject item = i < vertexProvenance.size()
                    ? vertexProvenance.get(i).deepCopy()
                    : BoundaryVertexProvenance.legacyUnknown();
            item.addProperty("vertex_index", i);
            array.add(item);
        }
        return array.toString();
    }

    private JsonArray alignVertexProvenance(
            List<GeoPoint> rawVertices,
            List<JsonObject> rawProvenance,
            List<GeoPoint> normalizedVertices) {
        List<JsonObject> safe = new ArrayList<>();
        for (int i = 0; i < rawVertices.size(); i++) {
            safe.add(i < rawProvenance.size()
                    ? rawProvenance.get(i).deepCopy()
                    : BoundaryVertexProvenance.legacyUnknown());
        }
        return BoundaryVertexProvenance.align(rawVertices, safe, normalizedVertices);
    }

    private void configureMapStyle() {
        if (mapStyle == null) return;
        mapStyle.addImage(VERTEX_ICON, createDotBitmap(Color.rgb(21, 110, 68)), false);
        mapStyle.addImage(LOCATION_ICON, createDotBitmap(Color.rgb(32, 110, 220)), false);
    }

    private Bitmap createDotBitmap(int color) {
        Bitmap bitmap = Bitmap.createBitmap(dp(32), dp(32), Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(bitmap);
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setColor(Color.WHITE);
        canvas.drawCircle(dp(16), dp(16), dp(15), paint);
        paint.setColor(color);
        canvas.drawCircle(dp(16), dp(16), dp(10), paint);
        paint.setColor(Color.WHITE);
        canvas.drawCircle(dp(16), dp(16), dp(3), paint);
        return bitmap;
    }

    private void configureAnnotationManagers() {
        fillManager = new FillManager(mapView, map, mapStyle);
        lineManager = new LineManager(mapView, map, mapStyle);
        vertexSymbolManager = new SymbolManager(mapView, map, mapStyle);
        deviceSymbolManager = new SymbolManager(mapView, map, mapStyle);
        vertexSymbolManager.setIconAllowOverlap(true);
        vertexSymbolManager.setIconIgnorePlacement(true);
        deviceSymbolManager.setIconAllowOverlap(true);
        deviceSymbolManager.setIconIgnorePlacement(true);

        vertexSymbolManager.addClickListener(symbol -> true);
        vertexSymbolManager.addDragListener(new OnSymbolDragListener() {
            @Override public void onAnnotationDragStarted(Symbol symbol) {
                if (saveInProgress) return;
                statusText.setText("تحريك زاوية الحدود...");
            }
            @Override public void onAnnotationDrag(Symbol symbol) { }
            @Override public void onAnnotationDragFinished(Symbol symbol) {
                if (saveInProgress) return;
                try {
                    int index = symbol.getData().getAsInt();
                    if (index >= 0 && index < vertices.size()) {
                        LatLng point = symbol.getLatLng();
                        vertices.set(index, new GeoPoint(point.getLatitude(), point.getLongitude()));
                        String previousSource = index < vertexProvenance.size()
                                && vertexProvenance.get(index).has("source")
                                ? vertexProvenance.get(index).get("source").getAsString()
                                : BoundaryVertexProvenance.LEGACY_UNKNOWN;
                        JsonObject edited = BoundaryVertexProvenance.capture(
                                BoundaryVertexProvenance.MAP_DRAGGED, "DRAG_VERTEX",
                                System.currentTimeMillis(), null, previousSource);
                        while (vertexProvenance.size() <= index) {
                            vertexProvenance.add(BoundaryVertexProvenance.legacyUnknown());
                        }
                        vertexProvenance.set(index, edited);
                        suggestedBoundary = false;
                        userEditedBoundary = true;
                        refreshBoundary();
                    }
                } catch (Exception invalid) {
                    statusText.setText("تعذر تحديث موضع الزاوية. حاول سحبها مرة أخرى.");
                }
            }
        });
    }

    private LinearLayout row() {
        LinearLayout result = new LinearLayout(this);
        result.setOrientation(LinearLayout.HORIZONTAL);
        result.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        return result;
    }

    private void addWeighted(LinearLayout parent, View child) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, dp(44), 1f);
        params.setMargins(dp(2), dp(2), dp(2), dp(2));
        parent.addView(child, params);
    }

    private Button button(String label, boolean primary) {
        Button result = new Button(this);
        result.setText(label);
        result.setTextSize(13);
        result.setAllCaps(false);
        result.setMinHeight(dp(42));
        result.setPadding(dp(4), 0, dp(4), 0);
        result.setTextColor(primary ? Color.WHITE : Color.rgb(30, 83, 57));
        result.setBackgroundTintList(android.content.res.ColorStateList.valueOf(
                primary ? Color.rgb(29, 105, 68) : Color.rgb(226, 239, 230)));
        result.setContentDescription(label);
        return result;
    }

    private TextView smallText(String value) {
        TextView result = new TextView(this);
        result.setText(value);
        result.setTextSize(12);
        result.setTextColor(Color.rgb(67, 78, 70));
        result.setPadding(dp(4), dp(3), dp(4), dp(3));
        return result;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private List<LatLng> toLatLngs(List<GeoPoint> points, boolean closeRing) {
        List<LatLng> result = new ArrayList<>();
        for (GeoPoint point : points) {
            result.add(new LatLng(point.getLatitude(), point.getLongitude()));
        }
        if (closeRing && !result.isEmpty()) result.add(result.get(0));
        return result;
    }

    private void refreshBoundary() {
        if (map == null || fillManager == null) return;

        fillManager.deleteAll();
        lineManager.deleteAll();
        vertexSymbolManager.deleteAll();

        if (vertices.size() >= 3) {
            List<LatLng> ring = toLatLngs(vertices, true);
            List<List<LatLng>> rings = new ArrayList<>();
            rings.add(ring);
            fillManager.create(new FillOptions()
                    .withLatLngs(rings)
                    .withFillColor(ColorUtils.colorToRgbaString(Color.rgb(32, 145, 88)))
                    .withFillOpacity(0.20f));
            lineManager.create(new LineOptions()
                    .withLatLngs(ring)
                    .withLineColor(ColorUtils.colorToRgbaString(Color.rgb(20, 107, 67)))
                    .withLineWidth(3.0f));
        }

        for (int i = 0; i < vertices.size(); i++) {
            GeoPoint point = vertices.get(i);
            vertexSymbolManager.create(new SymbolOptions()
                    .withLatLng(new LatLng(point.getLatitude(), point.getLongitude()))
                    .withIconImage(VERTEX_ICON)
                    .withIconSize(1.0f)
                    .withDraggable(true)
                    .withData(new JsonPrimitive(i)));
        }

        if (vertices.size() < 3) {
            areaText.setText("النقاط: " + vertices.size()
                    + " من 3 على الأقل — المساحة تظهر بعد اكتمال المضلع.");
        } else {
            try {
                double hectares = PlotGeometry.areaHectares(vertices);
                areaText.setText(String.format(Locale.ROOT,
                        "المساحة التقريبية: %.4f هكتار (%.0f م²) • %d نقطة",
                        hectares, hectares * 10000.0, vertices.size()));
            } catch (IllegalArgumentException invalid) {
                areaText.setText("المساحة غير صالحة: " + invalid.getMessage());
            }
        }

        if (suggestedBoundary) {
            statusText.setText("اقتراح أولي تقريبي مبني على نقطة الموقع والمساحة المسجلة؛ ليس حدوداً مستخرجة آلياً. عدّله قبل الحفظ.");
        } else if (!walking && vertices.size() >= 3 && userEditedBoundary) {
            statusText.setText("راجع شكل الحدود. اسحب العلامات لتعديلها أو أضف نقاطاً أو احذف آخر نقطة.");
        }
    }

    private void showBoundaryMethods() {
        new AlertDialog.Builder(this)
                .setTitle("كيف تريد تحديد حدود أرضك؟")
                .setItems(new String[]{
                        "أرسم حدود أرضي على الصورة",
                        "أمشي حول الأرض لتسجيل حدودها"
                }, (dialog, which) -> {
                    if (which == 0) {
                        if (walking) stopWalking();
                        else stopLocationUpdates();
                        statusText.setText("المس زوايا أرضك بالترتيب. يمكنك سحب أي زاوية لتعديلها.");
                    } else if (which == 1) {
                        requestWalkPermission();
                    }
                })
                .setNeutralButton("طرق أخرى", (dialog, which) -> showOtherBoundaryMethods())
                .setNegativeButton("إلغاء", null)
                .show();
    }

    private void showOtherBoundaryMethods() {
        new AlertDialog.Builder(this)
                .setTitle("طرق أخرى")
                .setItems(new String[]{
                        "لدي ملف أو نقاط لحدود الأرض",
                        "لدي رابط موقع من خرائط Google",
                        "لدي إحداثيات موقع المزرعة",
                        "أنا داخل المزرعة الآن"
                }, (dialog, which) -> {
                    if (which == 0) {
                        enterBoundaryCoordinates();
                    } else if (which == 1) {
                        importSharedFarmLocation();
                    } else if (which == 2) {
                        chooseFarmCenter();
                    } else if (which == 3) {
                        confirmUseDeviceLocation();
                    }
                })
                .setNegativeButton("رجوع", null)
                .show();
    }

    private void beginFarmCenterMapSelection() {
        if (map == null || saveInProgress) {
            statusText.setText("انتظر حتى تجهز الخريطة ثم حاول مرة أخرى.");
            return;
        }
        if (walking) stopWalking();
        stopLocationUpdates();
        selectingFarmCenter = true;
        statusText.setText("حرّك الخريطة إلى مزرعتك، ثم اضغط مرة واحدة على وسطها. هذه نقطة للموقع وليست حدود الأرض.");
        Toast.makeText(this, "قرّب إلى مزرعتك ثم اضغط على وسطها مرة واحدة.", Toast.LENGTH_LONG).show();
    }

    private void importSharedFarmLocation() {
        EditText linkInput = new EditText(this);
        linkInput.setSingleLine(true);
        linkInput.setInputType(InputType.TYPE_CLASS_TEXT
                | InputType.TYPE_TEXT_VARIATION_URI);
        linkInput.setHint("ألصق رابط الموقع أو الإحداثيات");
        new AlertDialog.Builder(this)
                .setTitle("استخدام رابط موقع المزرعة")
                .setMessage("من خرائط Google اضغط «مشاركة» ثم «نسخ الرابط». سنقرأ الإحداثيات من الرابط دون فتحه أو إرسال موقعك.")
                .setView(linkInput)
                .setNegativeButton("إلغاء", null)
                .setPositiveButton("معاينة الموقع", (dialog, which) -> {
                    try {
                        GeoPoint point = FarmLocationLinkParser.parse(
                                linkInput.getText().toString());
                        new AlertDialog.Builder(this)
                                .setTitle("تأكيد موقع المزرعة")
                                .setMessage(String.format(Locale.ROOT,
                                        "خط العرض: %.7f\nخط الطول: %.7f\n\nهل هذا موقع مزرعتك؟",
                                        point.getLatitude(), point.getLongitude()))
                                .setNegativeButton("تعديل", null)
                                .setPositiveButton("نعم، احفظ الموقع", (confirm, selected) ->
                                        persistFarmCenter(point, FarmProfile.LOCATION_MANUAL))
                                .show();
                    } catch (IllegalArgumentException invalid) {
                        Toast.makeText(this, invalid.getMessage(), Toast.LENGTH_LONG).show();
                    }
                })
                .show();
    }

    private void confirmUseDeviceLocation() {
        new AlertDialog.Builder(this)
                .setTitle("استخدام موقع الهاتف")
                .setMessage("استخدم هذا الخيار فقط إذا كنت واقفاً داخل المزرعة. إذا كانت المزرعة في محافظة أو مدينة أخرى، اختر موقع المزرعة من الخريطة أو أدخل إحداثياتها.")
                .setNegativeButton("إلغاء", null)
                .setPositiveButton("أنا داخل المزرعة", (dialog, which) -> requestCurrentLocation())
                .show();
    }

    private void chooseFarmCenter() {
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(18), dp(8), dp(18), dp(4));
        EditText latitudeInput = new EditText(this);
        latitudeInput.setSingleLine(true);
        latitudeInput.setInputType(InputType.TYPE_CLASS_NUMBER
                | InputType.TYPE_NUMBER_FLAG_DECIMAL | InputType.TYPE_NUMBER_FLAG_SIGNED);
        latitudeInput.setHint("خط العرض (Latitude)");
        EditText longitudeInput = new EditText(this);
        longitudeInput.setSingleLine(true);
        longitudeInput.setInputType(InputType.TYPE_CLASS_NUMBER
                | InputType.TYPE_NUMBER_FLAG_DECIMAL | InputType.TYPE_NUMBER_FLAG_SIGNED);
        longitudeInput.setHint("خط الطول (Longitude)");
        if (farm.getLatitude() != null && farm.getLongitude() != null) {
            latitudeInput.setText(String.format(Locale.ROOT, "%.7f", farm.getLatitude()));
            longitudeInput.setText(String.format(Locale.ROOT, "%.7f", farm.getLongitude()));
        }
        form.addView(latitudeInput);
        form.addView(longitudeInput);
        new AlertDialog.Builder(this)
                .setTitle("أين تقع المزرعة؟")
                .setMessage("أدخل إحداثيات المزرعة نفسها، وليس موقع هاتفك إذا كنت بعيداً عنها.")
                .setView(form)
                .setNegativeButton("إلغاء", null)
                .setNeutralButton("اختيار من الخريطة", (dialog, which) -> {
                    selectingFarmCenter = true;
                    statusText.setText("حرّك الخريطة حتى تصل إلى المزرعة، ثم انقر مرة واحدة على وسطها.");
                    Toast.makeText(this, "انقر على وسط المزرعة في الخريطة.", Toast.LENGTH_LONG).show();
                })
                .setPositiveButton("حفظ الموقع", (dialog, which) -> {
                    try {
                        double lat = parseCoordinate(latitudeInput.getText().toString());
                        double lon = parseCoordinate(longitudeInput.getText().toString());
                        persistFarmCenter(new GeoPoint(lat, lon), FarmProfile.LOCATION_MANUAL);
                    } catch (IllegalArgumentException invalid) {
                        Toast.makeText(this, invalid.getMessage(), Toast.LENGTH_LONG).show();
                    }
                })
                .show();
    }

    private double parseCoordinate(String raw) {
        String value = normalizeCoordinateText(raw).trim();
        if (value.isEmpty()) throw new IllegalArgumentException("أدخل الإحداثيات أولاً.");
        final double parsed;
        try {
            parsed = Double.parseDouble(value);
        } catch (NumberFormatException invalid) {
            throw new IllegalArgumentException("صيغة الإحداثيات غير صحيحة. استخدم أرقاماً عشرية مثل 15.8889596.");
        }
        if (Double.isNaN(parsed) || Double.isInfinite(parsed)) {
            throw new IllegalArgumentException("الإحداثيات غير صالحة.");
        }
        return parsed;
    }

    private String normalizeCoordinateText(String raw) {
        StringBuilder normalized = new StringBuilder();
        for (int i = 0; i < raw.length(); i++) {
            char c = raw.charAt(i);
            if (c >= '٠' && c <= '٩') c = (char) ('0' + (c - '٠'));
            else if (c >= '۰' && c <= '۹') c = (char) ('0' + (c - '۰'));
            if (c == '٫') c = '.';
            if (c == '،') c = ',';
            if (c != '٬') normalized.append(c);
        }
        return normalized.toString();
    }

    private void persistFarmCenter(GeoPoint center, String source) {
        if (center.getLatitude() < -90.0 || center.getLatitude() > 90.0
                || center.getLongitude() < -180.0 || center.getLongitude() > 180.0) {
            Toast.makeText(this, "خط العرض يجب أن يكون بين -90 و90، وخط الطول بين -180 و180.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        statusText.setText("جارٍ حفظ موقع المزرعة...");
        FarmProfile updated = farm.withLocation(
                center.getLatitude(), center.getLongitude(), source);
        databaseExecutor.execute(() -> {
            Exception failure = null;
            try {
                if (farms.update(updated) != 1) {
                    throw new IllegalStateException("لم يتم تحديث موقع المزرعة.");
                }
            } catch (Exception error) {
                failure = error;
            }
            final Exception error = failure;
            mainHandler.post(() -> {
                if (activityDestroyed || isFinishing() || isDestroyed()) return;
                if (error != null) {
                    statusText.setText("تعذر حفظ موقع المزرعة. لم تتغير البيانات المحفوظة.");
                    Toast.makeText(this, "تعذر حفظ موقع المزرعة.", Toast.LENGTH_LONG).show();
                    return;
                }
                farm = updated;
                map.animateCamera(CameraUpdateFactory.newLatLngZoom(
                        new LatLng(center.getLatitude(), center.getLongitude()), 17.0), 500);
                statusText.setText("تم حفظ موقع المزرعة. هذا مركز مرجعي فقط؛ حدود القطعة تحتاج تحديداً مستقلاً.");
            });
        });
    }

    private void enterBoundaryCoordinates() {
        EditText input = new EditText(this);
        input.setGravity(Gravity.TOP | Gravity.START);
        input.setMinLines(5);
        input.setMaxLines(10);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        input.setHint("أدخل نقطة في كل سطر بهذا الترتيب: خط العرض، خط الطول\n15.8889000, 48.5616000\n15.8890000, 48.5620000\n15.8885000, 48.5621000");
        new AlertDialog.Builder(this)
                .setTitle("إدخال زوايا الأرض")
                .setMessage("أدخل 3 نقاط على الأقل، نقطة واحدة في كل سطر، بالترتيب حول حدود الأرض. لا تدخل نقطة المركز هنا.")
                .setView(input)
                .setNegativeButton("إلغاء", null)
                .setPositiveButton("مراجعة النقاط", (dialog, which) -> {
                    try {
                        List<GeoPoint> entered = new ArrayList<>();
                        String[] lines = input.getText().toString().split("\\r?\\n");
                        for (String line : lines) {
                            String cleaned = normalizeCoordinateText(line)
                                    .replace("[", "").replace("]", "")
                                    .replace("(", "").replace(")", "").trim();
                            if (cleaned.isEmpty()) continue;
                            String[] pair = cleaned.split("[,\\s]+");
                            if (pair.length != 2) {
                                throw new IllegalArgumentException("كل سطر يجب أن يحتوي خط العرض ثم خط الطول، مفصولين بفاصلة.");
                            }
                            entered.add(new GeoPoint(
                                    Double.parseDouble(pair[0]), Double.parseDouble(pair[1])));
                        }
                        List<GeoPoint> checked = PlotGeometry.normalize(entered);
                        PlotGeometry.areaHectares(checked);
                        replaceAllVertices(checked,
                                BoundaryVertexProvenance.MANUAL_COORDINATES,
                                "PASTED_OR_TYPED_COORDINATES",
                                System.currentTimeMillis(), null);
                        suggestedBoundary = false;
                        userEditedBoundary = true;
                        zoomToBoundary();
                        refreshBoundary();
                        statusText.setText("تم إدخال النقاط والتحقق من شكلها. راجع تطابقها مع الأرض قبل الحفظ.");
                    } catch (Exception invalid) {
                        String message = invalid.getMessage() == null
                                ? "تعذر قراءة نقاط الحدود." : invalid.getMessage();
                        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
                    }
                })
                .show();
    }

    private void requestLocationOnEntryOnce() {
        if (!activityResumed || mapView == null || locationEntryRequested) return;
        locationEntryRequested = true;
        requestLocationOnEntry();
    }

    private void requestLocationOnEntry() {
        if (hasAnyLocationPermission()) {
            if (map == null) pendingAutoLocate = true;
            else acquireCurrentLocation();
        } else {
            requestLocationPermission(false);
        }
    }

    private boolean hasAnyLocationPermission() {
        return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED
                || checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
    }

    private boolean hasPreciseLocationPermission() {
        return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
    }

    private void requestCurrentLocation() {
        if (walking) {
            statusText.setText("أوقف تسجيل المسار أولاً قبل إعادة تحديد موقعك.");
            return;
        }
        if (!hasAnyLocationPermission()) {
            requestLocationPermission(false);
            return;
        }
        acquireCurrentLocation();
    }

    private void requestWalkPermission() {
        if (!hasPreciseLocationPermission()) {
            pendingWalkStart = true;
            requestLocationPermission(true);
            return;
        }
        confirmAndStartWalking();
    }

    private void requestLocationPermission(boolean forWalk) {
        boolean rationale = shouldShowRequestPermissionRationale(
                Manifest.permission.ACCESS_FINE_LOCATION)
                || shouldShowRequestPermissionRationale(
                Manifest.permission.ACCESS_COARSE_LOCATION);
        if (rationale) {
            new AlertDialog.Builder(this)
                    .setTitle("السماح بتحديد موقع المزرعة")
                    .setMessage(forWalk
                            ? "نحتاج الموقع الدقيق أثناء استخدام هذه الشاشة لتسجيل مسار حدود القطعة. لا نطلب تتبعاً في الخلفية."
                            : "نحتاج موقعك أثناء استخدام الشاشة لتوسيط الخريطة. يمكنك الرسم يدوياً إذا لم تسمح بالموقع.")
                    .setNegativeButton("ليس الآن", (d, w) -> {
                        pendingWalkStart = false;
                        statusText.setText("يمكنك متابعة الرسم اليدوي دون GPS.");
                    })
                    .setPositiveButton("متابعة", (d, w) -> launchLocationPermissionRequest())
                    .show();
        } else {
            launchLocationPermissionRequest();
        }
    }

    private void launchLocationPermissionRequest() {
        requestPermissions(new String[]{
                Manifest.permission.ACCESS_FINE_LOCATION,
                Manifest.permission.ACCESS_COARSE_LOCATION
        }, REQUEST_LOCATION);
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQUEST_LOCATION) return;

        boolean fine = hasPreciseLocationPermission();
        boolean coarse = checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
        if (fine || coarse) {
            acquireCurrentLocation();
            if (pendingWalkStart) {
                pendingWalkStart = false;
                if (fine) confirmAndStartWalking();
                else statusText.setText("تم السماح بالموقع التقريبي فقط. تسجيل المسار بالمشي يحتاج اختيار الموقع الدقيق من أذونات التطبيق.");
            }
        } else {
            pendingWalkStart = false;
            statusText.setText("لم يُمنح إذن الموقع. لا يزال بإمكانك رسم الحدود يدوياً.");
        }
    }

    private void acquireCurrentLocation() {
        if (!hasAnyLocationPermission()) return;
        if (map == null) {
            pendingAutoLocate = true;
            statusText.setText("يجري تجهيز الخريطة. سيبدأ تحديد الموقع فور جاهزيتها.");
            return;
        }
        stopLocationUpdates();
        locationManager = (LocationManager) getSystemService(LOCATION_SERVICE);
        if (locationManager == null) {
            statusText.setText("خدمة الموقع غير متاحة. يمكنك الرسم يدوياً.");
            return;
        }

        Location best = null;
        String[] providers = {LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER};
        for (String provider : providers) {
            try {
                if (!locationManager.isProviderEnabled(provider)) continue;
                Location candidate = locationManager.getLastKnownLocation(provider);
                if (isFreshUsableLocation(candidate)
                        && (best == null || candidate.getAccuracy() < best.getAccuracy())) {
                    best = candidate;
                }
            } catch (SecurityException ignored) {
                // Try the other provider if only approximate location was granted.
            }
        }
        if (best != null) {
            acceptCurrentLocation(best);
            return;
        }

        boolean providerEnabled = false;
        for (String provider : providers) {
            try {
                if (locationManager.isProviderEnabled(provider)) {
                    providerEnabled = true;
                    locationManager.requestLocationUpdates(provider, 1000L, 0f,
                            getLocationListener(), Looper.getMainLooper());
                }
            } catch (SecurityException | IllegalArgumentException ignored) {
                // Continue with the other provider.
            }
        }
        if (!providerEnabled) {
            statusText.setText("خدمة تحديد الموقع مغلقة. فعّلها أو تابع بالرسم اليدوي.");
            new AlertDialog.Builder(this)
                    .setTitle("تشغيل الموقع")
                    .setMessage("لتوسيط الخريطة تلقائياً، فعّل خدمة الموقع في الهاتف. يمكنك الاستمرار يدوياً دونها.")
                    .setPositiveButton("فتح إعدادات الموقع", (d, w) -> {
                            resumeLocationAfterSettings = true;
                            startActivity(new Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS));
                    })
                    .setNegativeButton("رسم يدوي", null)
                    .show();
            return;
        }

        acquiringLocation = true;
        statusText.setText("نبحث عن موقع حديث لتوسيط الخريطة. يمكنك البدء بالرسم أثناء الانتظار.");
        locationTimeout = () -> {
            if (acquiringLocation) {
                acquiringLocation = false;
                stopLocationUpdates();
                statusText.setText("لم تصل قراءة GPS مناسبة خلال 30 ثانية. انتقل إلى مكان مفتوح أو تابع بالرسم اليدوي.");
            }
        };
        mainHandler.postDelayed(locationTimeout, LOCATION_TIMEOUT_MS);
    }

    private LocationListener getLocationListener() {
        if (locationListener != null) return locationListener;
        locationListener = new LocationListener() {
            @Override
            public void onLocationChanged(Location location) {
                if (location == null) return;
                if (walking) {
                    recordTrackPoint(location);
                } else if (acquiringLocation && isFreshUsableLocation(location)) {
                    acceptCurrentLocation(location);
                } else if (acquiringLocation) {
                    statusText.setText("دقة الموقع الحالية " + Math.round(location.getAccuracy())
                            + " م؛ ننتظر قراءة أوضح لتوسيط الخريطة.");
                }
            }
            @Override public void onProviderDisabled(String provider) {
                if (walking) {
                    stopWalking();
                    statusText.setText("تم إيقاف GPS؛ أوقفنا تسجيل المسار.");
                }
            }
            @Override public void onProviderEnabled(String provider) { }
            @Override public void onStatusChanged(String provider, int state, Bundle extras) { }
        };
        return locationListener;
    }

    private boolean hasLocationAccuracy(Location location) {
        return location != null && (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? location.hasAccuracy() : location.getAccuracy() > 0f);
    }

    private boolean isFreshUsableLocation(Location location) {
        if (!hasLocationAccuracy(location)
                || Double.isNaN(location.getLatitude()) || Double.isInfinite(location.getLatitude())
                || Double.isNaN(location.getLongitude()) || Double.isInfinite(location.getLongitude())
                || location.getLatitude() < -90 || location.getLatitude() > 90
                || location.getLongitude() < -180 || location.getLongitude() > 180
                || location.getAccuracy() < 0 || location.getAccuracy() > MAX_CENTER_ACCURACY_M) {
            return false;
        }
        long age = System.currentTimeMillis() - location.getTime();
        return location.getTime() > 0 && age >= 0 && age <= 120000L;
    }

    private void acceptCurrentLocation(Location location) {
        acquiringLocation = false;
        cancelLocationTimeout();
        stopLocationUpdates();
        GeoPoint devicePoint = new GeoPoint(location.getLatitude(), location.getLongitude());
        showCurrentLocation(devicePoint);

        map.animateCamera(CameraUpdateFactory.newLatLngZoom(
                new LatLng(devicePoint.getLatitude(), devicePoint.getLongitude()), 18.0), 500);
        statusText.setText("تم تحديد موقع الهاتف بدقة تقريبية ±"
                + Math.round(location.getAccuracy())
                + " م. راجع الموقع ثم ارسم حدود الأرض؛ لم ننشئ حدوداً تلقائياً.");
    }

    private void showCurrentLocation(GeoPoint point) {
        if (deviceSymbolManager == null) return;
        if (currentLocationSymbol != null) deviceSymbolManager.delete(currentLocationSymbol);
        currentLocationSymbol = deviceSymbolManager.create(new SymbolOptions()
                .withLatLng(new LatLng(point.getLatitude(), point.getLongitude()))
                .withIconImage(LOCATION_ICON)
                .withIconSize(1.0f));
    }

    private void zoomToBoundary() {
        if (map == null || vertices.isEmpty()) return;
        if (mapView == null || mapView.getWidth() <= 0 || mapView.getHeight() <= 0) {
            if (mapView != null) mapView.post(this::zoomToBoundary);
            return;
        }
        LatLngBounds.Builder bounds = new LatLngBounds.Builder();
        for (GeoPoint point : vertices) {
            bounds.include(new LatLng(point.getLatitude(), point.getLongitude()));
        }
        map.animateCamera(CameraUpdateFactory.newLatLngBounds(bounds.build(), dp(60)), 500);
    }

    private void confirmAndStartWalking() {
        if (!hasPreciseLocationPermission()) {
            statusText.setText("تسجيل المسار يحتاج إذن الموقع الدقيق أثناء استخدام التطبيق.");
            return;
        }
        if (vertices.size() >= 3) {
            new AlertDialog.Builder(this)
                    .setTitle("بدء تسجيل مسار جديد؟")
                    .setMessage("سيستبدل المسار الجديد الحدود المعروضة حالياً. احفظها أولاً إذا كنت تريد الاحتفاظ بها.")
                    .setNegativeButton("إلغاء", null)
                    .setPositiveButton("بدء المشي", (d, w) -> beginWalking())
                    .show();
        } else {
            beginWalking();
        }
    }

    private void beginWalking() {
        locationManager = (LocationManager) getSystemService(LOCATION_SERVICE);
        if (locationManager == null || !locationManager.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
            statusText.setText("خدمة GPS مغلقة. فعّلها ثم أعد بدء تسجيل المسار.");
            new AlertDialog.Builder(this)
                    .setMessage("يحتاج تسجيل حدود القطعة بالمشي إلى تشغيل GPS.")
                    .setPositiveButton("فتح إعدادات الموقع", (d, w) -> {
                            resumeWalkAfterSettings = true;
                            startActivity(new Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS));
                    })
                    .setNegativeButton("إلغاء", null)
                    .show();
            return;
        }

        stopLocationUpdates();
        clearVertexData();
        suggestedBoundary = false;
        userEditedBoundary = true;
        walking = true;
        walkButton.setText("إيقاف تسجيل المشي");
        statusText.setText("بدأ التسجيل. امشِ حول حد القطعة ببطء، وابقَ في مكان مفتوح للحصول على إشارة أفضل.");
        refreshBoundary();
        try {
            locationManager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000L, 0f,
                    getLocationListener(), Looper.getMainLooper());
        } catch (SecurityException | IllegalArgumentException error) {
            stopWalking();
            statusText.setText("تعذر تشغيل GPS. تحقق من إذن الموقع الدقيق وإعدادات الهاتف.");
        }
    }

    private void recordTrackPoint(Location location) {
        if (!walking) return;
        if (!isFreshTrackLocation(location)) {
            statusText.setText("قراءة GPS قديمة أو غير صالحة؛ لم نضفها إلى حدود القطعة. ننتظر قراءة حديثة بدقة 20 م أو أفضل.");
            return;
        }
        GeoPoint point = new GeoPoint(location.getLatitude(), location.getLongitude());
        if (vertices.isEmpty()
                || vertices.get(vertices.size() - 1).distanceToAsDouble(point) >= MIN_TRACK_SPACING_M) {
            appendVertex(point, BoundaryVertexProvenance.capture(
                    BoundaryVertexProvenance.GPS_WALK, "GPS_TRACE",
                    location.getTime() > 0L ? location.getTime() : System.currentTimeMillis(),
                    location.hasAccuracy() && location.getAccuracy() > 0.0f
                            ? location.getAccuracy() : null,
                    null));
            refreshBoundary();
            map.animateCamera(CameraUpdateFactory.newLatLng(
                    new LatLng(point.getLatitude(), point.getLongitude())), 250);
            statusText.setText("تسجيل المسار جارٍ — " + vertices.size()
                    + " نقطة. أكمل دورة كاملة حول القطعة ثم أوقف التسجيل.");
        }
    }

    private boolean isFreshTrackLocation(Location location) {
        if (!hasLocationAccuracy(location)
                || (Double.isNaN(location.getLatitude()) || Double.isInfinite(location.getLatitude()))
                || (Double.isNaN(location.getLongitude()) || Double.isInfinite(location.getLongitude()))
                || location.getLatitude() < -90.0 || location.getLatitude() > 90.0
                || location.getLongitude() < -180.0 || location.getLongitude() > 180.0
                || (Float.isNaN(location.getAccuracy()) || Float.isInfinite(location.getAccuracy()))
                || location.getAccuracy() <= 0f
                || location.getAccuracy() > MAX_TRACK_ACCURACY_M) {
            return false;
        }
        long timestamp = location.getTime();
        long age = System.currentTimeMillis() - timestamp;
        return timestamp > 0L && age >= 0L && age <= 15000L;
    }

    private void stopWalking() {
        walking = false;
        if (walkButton != null) walkButton.setText("كيف تريد تحديد الأرض؟");
        stopLocationUpdates();
        if (vertices.size() < 3) {
            statusText.setText("أوقف التسجيل. يلزم ثلاث نقاط على الأقل لتكوين حدود صالحة.");
        } else {
            statusText.setText("اكتمل تسجيل المسار مبدئياً. راجع النقاط والمساحة وصحّح أي انحراف قبل الحفظ.");
        }
        refreshBoundary();
    }

    private void stopLocationUpdates() {
        acquiringLocation = false;
        cancelLocationTimeout();
        if (locationManager != null && locationListener != null) {
            try {
                locationManager.removeUpdates(locationListener);
            } catch (SecurityException ignored) {
                // Permission may have been revoked.
            }
        }
        locationListener = null;
    }

    private void cancelLocationTimeout() {
        if (locationTimeout != null) {
            mainHandler.removeCallbacks(locationTimeout);
            locationTimeout = null;
        }
    }

    private void setBoundaryInputsEnabled(boolean enabled) {
        setBoundaryInputsEnabled(boundaryControls, enabled);
    }

    private void setBoundaryInputsEnabled(View view, boolean enabled) {
        if (view == null) return;
        if (view instanceof Button || view instanceof EditText) {
            view.setEnabled(enabled);
        }
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) view;
            for (int i = 0; i < group.getChildCount(); i++) {
                setBoundaryInputsEnabled(group.getChildAt(i), enabled);
            }
        }
    }

    private void scaleBoundary(double factor) {
        if (saveInProgress || plotGeometryLoading) return;
        try {
            List<GeoPoint> scaled = PlotGeometry.scale(vertices, factor);
            List<JsonObject> previous = new ArrayList<>();
            for (JsonObject item : vertexProvenance) previous.add(item.deepCopy());
            clearVertexData();
            long transformedAt = System.currentTimeMillis();
            for (int i = 0; i < scaled.size(); i++) {
                String previousSource = i < previous.size() && previous.get(i).has("source")
                        ? previous.get(i).get("source").getAsString()
                        : BoundaryVertexProvenance.LEGACY_UNKNOWN;
                appendVertex(scaled.get(i), BoundaryVertexProvenance.capture(
                        BoundaryVertexProvenance.GEOMETRIC_TRANSFORM,
                        "SCALE_AROUND_CENTROID", transformedAt, null, previousSource));
            }
            suggestedBoundary = false;
            userEditedBoundary = true;
            refreshBoundary();
        } catch (IllegalArgumentException invalid) {
            Toast.makeText(this, invalid.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    private void chooseExistingPlot() {
        if (activityDestroyed || isFinishing()) return;
        final String farmId = farm.getFarmId();
        statusText.setText("جارٍ تحميل القطع المحفوظة...");
        databaseExecutor.execute(() -> {
            List<PlotProfile> loaded = null;
            Exception loadError = null;
            try {
                loaded = plots.getByFarmId(farmId);
            } catch (Exception exception) {
                loadError = exception;
            }
            final List<PlotProfile> list = loaded;
            final Exception error = loadError;
            mainHandler.post(() -> {
                if (activityDestroyed || isFinishing() || isDestroyed()) return;
                if (error != null) {
                    statusText.setText("تعذر تحميل القطع المحفوظة.");
                    Toast.makeText(this, "تعذر تحميل القطع المحفوظة.", Toast.LENGTH_LONG).show();
                    return;
                }
                if (list == null || list.isEmpty()) {
                    statusText.setText("لا توجد قطع محفوظة لهذه المزرعة.");
                    Toast.makeText(this, "لا توجد قطع محفوظة لهذه المزرعة.", Toast.LENGTH_SHORT).show();
                    return;
                }
                String[] labels = new String[list.size()];
                for (int i = 0; i < list.size(); i++) {
                    labels[i] = list.get(i).getName() + " — "
                            + String.format(Locale.ROOT, "%.3f",
                            list.get(i).getAreaHectares()) + " هكتار";
                }
                new AlertDialog.Builder(this)
                        .setTitle("اختر قطعة لتعديل حدودها")
                        .setItems(labels, (d, which) -> loadPlot(list.get(which)))
                        .setNegativeButton("إغلاق", null)
                        .show();
            });
        });
    }

    private void loadPlot(PlotProfile plot) {
        if (plotGeometryLoading || saveInProgress || editingLoadPending) return;
        plotGeometryLoading = true;
        setBoundaryInputsEnabled(false);
        saveButton.setEnabled(false);
        statusText.setText("جارٍ تحميل هندسة القطعة المحفوظة...");
        databaseExecutor.execute(() -> {
            List<GeoPoint> loadedVertices = new ArrayList<>();
            List<JsonObject> loadedProvenance = new ArrayList<>();
            Exception loadError = null;
            try {
                if (!farm.getFarmId().equals(plot.getFarmId())) {
                    throw new IllegalArgumentException("Selected plot belongs to another farm.");
                }
                JsonObject json = JsonParser.parseString(
                        plot.getGeometryGeoJson()).getAsJsonObject();
                if (!"Polygon".equals(json.get("type").getAsString())) {
                    throw new IllegalArgumentException("Saved plot geometry is not a Polygon.");
                }
                JsonArray coordinates = json.getAsJsonArray("coordinates");
                if (coordinates == null || coordinates.size() != 1) {
                    throw new IllegalArgumentException("Saved polygon must contain one exterior ring.");
                }
                JsonArray ring = coordinates.get(0).getAsJsonArray();
                if (ring.size() < 4) {
                    throw new IllegalArgumentException("Saved polygon ring has fewer than four coordinates.");
                }
                for (int i = 0; i < ring.size() - 1; i++) {
                    JsonArray xy = ring.get(i).getAsJsonArray();
                    if (xy.size() < 2) {
                        throw new IllegalArgumentException("Saved polygon coordinate is incomplete.");
                    }
                    loadedVertices.add(new GeoPoint(
                            xy.get(1).getAsDouble(), xy.get(0).getAsDouble()));
                }
                PlotGeometry.areaHectares(loadedVertices);
                loadedProvenance = BoundaryVertexProvenance.fromGeoJson(
                        json, loadedVertices.size());
            } catch (Exception invalid) {
                loadError = invalid;
            }
            final List<GeoPoint> result = loadedVertices;
            final List<JsonObject> resultProvenance = loadedProvenance;
            final Exception error = loadError;
            mainHandler.post(() -> {
                if (activityDestroyed || isFinishing() || isDestroyed()) return;
                plotGeometryLoading = false;
                if (error != null) {
                    setBoundaryInputsEnabled(true);
                    saveButton.setEnabled(true);
                    statusText.setText("تعذر تحميل حدود القطعة المحفوظة. لم نغيّر الرسم الحالي.");
                    Toast.makeText(this, "تعذر تحميل حدود القطعة المحفوظة.",
                            Toast.LENGTH_LONG).show();
                    return;
                }
                editing = plot;
                pendingEditingPlotId = null;
                nameInput.setText(plot.getName());
                selectPlotCropCode(plot.getCropCode());
                clearVertexData();
                vertices.addAll(result);
                for (JsonObject item : resultProvenance) {
                    vertexProvenance.add(item.deepCopy());
                }
                suggestedBoundary = false;
                userEditedBoundary = true;
                setBoundaryInputsEnabled(true);
                saveButton.setEnabled(true);
                zoomToBoundary();
                refreshBoundary();
            });
        });
    }

    private void savePlot() {
        if (walking) stopWalking();
        if (saveInProgress || editingLoadPending || plotGeometryLoading) return;
        if (suggestedBoundary && !userEditedBoundary) {
            statusText.setText("هذا شكل تقريبي فقط، وليس حدود أرضك. عدّل الزوايا على الخريطة أو ارسم حدود الأرض قبل الحفظ.");
            Toast.makeText(this,
                    "لا يمكن حفظ الشكل التقريبي كحدود حقيقية. راجع الزوايا وعدّلها أولاً.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        final String requestedName = nameInput.getText().toString().trim();
        final String requestedCropCode;
        try {
            requestedCropCode = selectedPlotCropCode();
        } catch (IllegalArgumentException invalidCrop) {
            statusText.setText(invalidCrop.getMessage());
            Toast.makeText(this, invalidCrop.getMessage(), Toast.LENGTH_LONG).show();
            return;
        }
        final FarmProfile farmSnapshot = farm;
        final PlotProfile editingSnapshot = editing;
        final List<GeoPoint> boundarySnapshot = new ArrayList<>(vertices);
        final List<JsonObject> provenanceSnapshot = new ArrayList<>();
        for (JsonObject item : vertexProvenance) provenanceSnapshot.add(item.deepCopy());
        saveInProgress = true;
        setBoundaryInputsEnabled(false);
        saveButton.setEnabled(false);
        saveButton.setText("جارٍ التحقق والحفظ...");
        statusText.setText("جارٍ التحقق من صحة المضلع وحفظ الحدود محلياً...");
        databaseExecutor.execute(() -> {
            String resolvedName = requestedName;
            boolean createdWeatherAnchor = false;
            GeoPoint weatherAnchor = null;
            PlotProfile result = null;
            Exception saveError = null;
            try {
                if (resolvedName.isEmpty()) {
                    resolvedName = editingSnapshot == null
                            ? farmSnapshot.getName() + " - قطعة "
                            + (plots.getByFarmId(farmSnapshot.getFarmId()).size() + 1)
                            : editingSnapshot.getName();
                }

                List<GeoPoint> checked = PlotGeometry.normalize(boundarySnapshot);
                double area = PlotGeometry.areaHectares(checked);
                JsonArray alignedProvenance = alignVertexProvenance(
                        boundarySnapshot, provenanceSnapshot, checked);
                String geometry = PlotGeometry.toGeoJsonWithProvenance(
                        checked, alignedProvenance);

                if (editingSnapshot == null) {
                    result = PlotProfile.create(
                            farmSnapshot.getFarmId(), resolvedName, geometry, area,
                            requestedCropCode, farmSnapshot.getCultivar(),
                            farmSnapshot.getPlantingDateIso(), "", farmSnapshot.getSoilType(),
                            farmSnapshot.getFieldCapacity(), farmSnapshot.getWiltingPoint(),
                            farmSnapshot.getSoilParameterSource(),
                            farmSnapshot.getIrrigationMethod(),
                            farmSnapshot.getFlowRateM3PerHour(),
                            farmSnapshot.getApplicationEfficiency());
                } else {
                    result = new PlotProfile(
                            editingSnapshot.getPlotId(), farmSnapshot.getFarmId(),
                            resolvedName, geometry, area,
                            requestedCropCode, editingSnapshot.getCultivar(),
                            editingSnapshot.getPlantingDateIso(),
                            editingSnapshot.getCropStageCode(), editingSnapshot.getSoilType(),
                            editingSnapshot.getFieldCapacity(), editingSnapshot.getWiltingPoint(),
                            editingSnapshot.getSoilParameterSource(),
                            editingSnapshot.getSoilParameterQuality(),
                            editingSnapshot.getIrrigationMethod(),
                            editingSnapshot.getFlowRateM3PerHour(),
                            editingSnapshot.getApplicationEfficiency(),
                            editingSnapshot.getCreatedAtEpochMillis(),
                            System.currentTimeMillis());
                }

                weatherAnchor = farmSnapshot.getLatitude() == null
                        || farmSnapshot.getLongitude() == null
                        ? PlotGeometry.centroid(checked) : null;
                createdWeatherAnchor = boundaryRepository.save(
                        result, editingSnapshot != null, weatherAnchor);
            } catch (Exception exception) {
                saveError = exception;
            }
            final String savedName = resolvedName;
            final boolean anchorCreated = createdWeatherAnchor;
            final GeoPoint anchor = weatherAnchor;
            final Exception error = saveError;
            mainHandler.post(() -> {
                if (activityDestroyed || isFinishing() || isDestroyed()) return;
                saveInProgress = false;
                if (error != null) {
                    setBoundaryInputsEnabled(true);
                    saveButton.setEnabled(true);
                    saveButton.setText("حفظ حدود القطعة");
                    String message = error.getMessage() == null
                            ? "تعذر حفظ القطعة. تحقق من الحدود وحاول مرة أخرى."
                            : error.getMessage();
                    statusText.setText(message);
                    Toast.makeText(this, message, Toast.LENGTH_LONG).show();
                    return;
                }
                if (anchorCreated && anchor != null) {
                    farm = farmSnapshot.withLocation(
                            anchor.getLatitude(), anchor.getLongitude(),
                            FarmProfile.LOCATION_BOUNDARY_CENTROID);
                }
                Toast.makeText(this, anchorCreated
                        ? "تم حفظ الحدود وتحديد مركز المزرعة من المضلع لربط الطقس."
                        : "تم حفظ حدود " + savedName + " محلياً بنجاح.",
                        Toast.LENGTH_LONG).show();
                setResult(RESULT_OK);
                finish();
            });
        });
    }

    private void restoreVertices(Bundle state) {
        double[] latitudes = state.getDoubleArray("boundary_lat");
        double[] longitudes = state.getDoubleArray("boundary_lon");
        if (latitudes != null && longitudes != null && latitudes.length == longitudes.length) {
            for (int i = 0; i < latitudes.length; i++) {
                vertices.add(new GeoPoint(latitudes[i], longitudes[i]));
            }
        }
        vertexProvenance.addAll(BoundaryVertexProvenance.fromJsonArray(
                state.getString("boundary_vertex_provenance"), vertices.size()));
        suggestedBoundary = state.getBoolean("suggested_boundary", false);
        userEditedBoundary = state.getBoolean("user_edited_boundary", false);
        nameInput.setText(state.getString("plot_name", ""));
        selectPlotCropCode(state.getString("plot_crop_code", farm.getCropCode()));
        String editingId = state.getString("editing_plot_id");
        if (editingId != null) {
            pendingEditingPlotId = editingId;
            editingLoadPending = true;
            if (saveButton != null) saveButton.setEnabled(false);
            statusText.setText("جارٍ استعادة بيانات القطعة المحفوظة...");
            databaseExecutor.execute(() -> {
                PlotProfile loaded = null;
                Exception loadError = null;
                try {
                    loaded = plots.getById(editingId);
                    if (loaded != null && !farm.getFarmId().equals(loaded.getFarmId())) {
                        throw new IllegalStateException("Restored plot belongs to another farm.");
                    }
                } catch (Exception exception) {
                    loadError = exception;
                }
                final PlotProfile restoredPlot = loaded;
                final Exception error = loadError;
                mainHandler.post(() -> {
                    if (activityDestroyed || isFinishing() || isDestroyed()) return;
                    editingLoadPending = false;
                    if (error != null || restoredPlot == null) {
                        statusText.setText("تعذر استعادة سجل القطعة. راجع الحدود قبل الحفظ.");
                        if (saveButton != null) saveButton.setEnabled(false);
                        return;
                    }
                    editing = restoredPlot;
                    pendingEditingPlotId = null;
                    selectPlotCropCode(restoredPlot.getCropCode());
                    if (saveButton != null) saveButton.setEnabled(true);
                    statusText.setText("تمت استعادة بيانات القطعة. راجع الحدود قبل الحفظ.");
                });
            });
        }

        boolean hasFarmCenter = farm.getLatitude() != null && farm.getLongitude() != null;
        LatLng center = !vertices.isEmpty()
                ? new LatLng(vertices.get(0).getLatitude(), vertices.get(0).getLongitude())
                : hasFarmCenter
                ? new LatLng(farm.getLatitude(), farm.getLongitude())
                : new LatLng(DEFAULT_MAP_CENTER_LAT, DEFAULT_MAP_CENTER_LON);
        map.moveCamera(CameraUpdateFactory.newLatLngZoom(
                center, vertices.isEmpty() && !hasFarmCenter ? DEFAULT_MAP_ZOOM : 18.0));
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        double[] latitudes = new double[vertices.size()];
        double[] longitudes = new double[vertices.size()];
        for (int i = 0; i < vertices.size(); i++) {
            latitudes[i] = vertices.get(i).getLatitude();
            longitudes[i] = vertices.get(i).getLongitude();
        }
        out.putDoubleArray("boundary_lat", latitudes);
        out.putDoubleArray("boundary_lon", longitudes);
        out.putString("boundary_vertex_provenance", encodeVertexProvenance());
        out.putBoolean("suggested_boundary", suggestedBoundary);
        out.putBoolean("user_edited_boundary", userEditedBoundary);
        out.putString("plot_name", nameInput == null ? "" : nameInput.getText().toString());
        out.putString("plot_crop_code", selectedPlotCropCodeOrNull());
        out.putString("editing_plot_id", editing != null
                ? editing.getPlotId() : pendingEditingPlotId);
        if (mapView != null) mapView.onSaveInstanceState(out);
    }

    @Override protected void onStart() {
        super.onStart();
        activityStarted = true;
        if (mapView != null) mapView.onStart();
    }

    @Override protected void onResume() {
        super.onResume();
        activityResumed = true;
        if (mapView != null) mapView.onResume();
        if (resumeWalkAfterSettings || resumeLocationAfterSettings) {
            mainHandler.post(() -> {
                if (resumeWalkAfterSettings) {
                    resumeWalkAfterSettings = false;
                    if (hasPreciseLocationPermission() && locationManager != null
                            && locationManager.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
                        beginWalking();
                    } else {
                        statusText.setText("فعّل GPS ثم اضغط تسجيل بالمشي للمحاولة مرة أخرى.");
                    }
                } else if (resumeLocationAfterSettings) {
                    resumeLocationAfterSettings = false;
                    if (hasAnyLocationPermission()) acquireCurrentLocation();
                }
            });
        }
    }

    @Override protected void onPause() {
        activityResumed = false;
        if (walking) {
            walking = false;
            if (walkButton != null) walkButton.setText("كيف تريد تحديد الأرض؟");
        }
        stopLocationUpdates();
        if (mapView != null) mapView.onPause();
        super.onPause();
    }

    @Override protected void onStop() {
        activityStarted = false;
        if (mapView != null) mapView.onStop();
        super.onStop();
    }

    @Override public void onLowMemory() {
        super.onLowMemory();
        if (mapView != null) mapView.onLowMemory();
    }

    @Override protected void onDestroy() {
        if (activeOfflineRegion != null) {
            try { activeOfflineRegion.setObserver(null); } catch (RuntimeException ignored) { }
        }
        activityDestroyed = true;
        stopLocationUpdates();
        if (fillManager != null) fillManager.onDestroy();
        if (lineManager != null) lineManager.onDestroy();
        if (vertexSymbolManager != null) vertexSymbolManager.onDestroy();
        if (deviceSymbolManager != null) deviceSymbolManager.onDestroy();
        if (mapView != null) mapView.onDestroy();
        try {
            databaseExecutor.execute(() -> {
                if (farms != null) farms.close();
                if (plots != null) plots.close();
                if (boundaryRepository != null) boundaryRepository.close();
                farms = null;
                plots = null;
                boundaryRepository = null;
            });
        } catch (java.util.concurrent.RejectedExecutionException ignored) {
            // All accepted database operations already completed or are closing.
        }
        databaseExecutor.shutdown();
        super.onDestroy();
    }
}
