import org.gradle.api.tasks.Copy
import org.gradle.api.tasks.testing.Test

plugins {
    id("com.android.application")
}

val robolectricRuntimeDependencies = configurations.create("robolectricRuntimeDependencies") {
    isCanBeResolved = true
    isCanBeConsumed = false
}
listOf(
    "9-robolectric-4913185-2-i7", // Robolectric 4.14.1 default SDK (API 28).
    "15-robolectric-12650502-i7" // Android API 35 used by current activity tests.
).forEach { version ->
    dependencies.add(
        robolectricRuntimeDependencies.name,
        "org.robolectric:android-all-instrumented:$version"
    )
}
val prefetchRobolectricRuntime = tasks.register<Copy>("prefetchRobolectricRuntime") {
    from(robolectricRuntimeDependencies)
    into(layout.buildDirectory.dir("robolectric-runtime"))
}
tasks.withType<Test>().configureEach {
    dependsOn(prefetchRobolectricRuntime)
    systemProperty(
        "robolectric.dependency.dir",
        layout.buildDirectory.dir("robolectric-runtime").get().asFile.absolutePath
    )
    systemProperty("robolectric.offline", "true")
}

val rootPulseApiBaseUrl = providers.gradleProperty("ROOTPULSE_API_BASE_URL").orElse("").get()
val escapedRootPulseApiBaseUrl = rootPulseApiBaseUrl.replace("\\", "\\\\").replace("\"", "\\\"")
val openMeteoDirectAccessMode = providers.gradleProperty("ROOTPULSE_OPEN_METEO_DIRECT_ACCESS_MODE").orElse("NON_COMMERCIAL").get().trim().uppercase()
if (openMeteoDirectAccessMode !in setOf("DISABLED", "NON_COMMERCIAL")) {
    throw GradleException("ROOTPULSE_OPEN_METEO_DIRECT_ACCESS_MODE must be DISABLED or NON_COMMERCIAL.")
}
val escapedOpenMeteoDirectAccessMode = openMeteoDirectAccessMode.replace("\\", "\\\\").replace("\"", "\\\"")

android {
    namespace = "com.rootpulse.intelligence"
    compileSdk = 35

    buildFeatures {
        buildConfig = true
    }

    defaultConfig {
        applicationId = "com.rootpulse.intelligence"
        minSdk = 23
        targetSdk = 35
        versionCode = 3
        versionName = "0.3.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("String", "ROOTPULSE_API_BASE_URL", "\"$escapedRootPulseApiBaseUrl\"")
        buildConfigField("String", "OPEN_METEO_DIRECT_ACCESS_MODE", "\"$escapedOpenMeteoDirectAccessMode\"")
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
        unitTests.isIncludeAndroidResources = true
    }

    sourceSets {
        getByName("test") {
            resources.srcDir("src/main/assets")
        }
    }
}

dependencies {
    implementation("com.google.code.gson:gson:2.11.0")
    implementation("androidx.work:work-runtime:2.10.1")
    implementation("org.maplibre.gl:android-sdk:13.6.1")
    implementation("org.maplibre.gl:android-plugin-annotation:4.0.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("androidx.test:core:1.6.1")
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("androidx.work:work-testing:2.10.1")

    androidTestImplementation("androidx.test:core:1.6.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}
