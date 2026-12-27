plugins {
    id("com.android.application")
}

val rootPulseApiBaseUrl = providers.gradleProperty("ROOTPULSE_API_BASE_URL").orElse("https://rootpulse-intelligence.fastapicloud.dev").get()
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
        versionCode = 5
        versionName = "0.5.0"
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
    }

    sourceSets {
        getByName("test") {
            resources.srcDir("src/main/assets")
        }
    }
}

dependencies {
    implementation(project(":android:rootpulse-integration"))
    implementation("com.google.code.gson:gson:2.11.0")
    implementation("androidx.work:work-runtime:2.10.1")
    implementation("org.maplibre.gl:android-sdk:13.6.1")
    implementation("org.maplibre.gl:android-plugin-annotation:4.0.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")

    testImplementation("junit:junit:4.13.2")

    androidTestImplementation("androidx.test:core:1.6.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:rules:1.6.1")
}
