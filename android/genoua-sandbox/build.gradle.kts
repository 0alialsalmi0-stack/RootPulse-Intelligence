plugins {
    id("com.android.application")
}

android {
    namespace = "com.rootpulse.genoua.sandbox"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.rootpulse.genoua.sandbox"
        minSdk = 23
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0-sandbox"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    implementation(project(":android:rootpulse-integration"))
    implementation("com.google.code.gson:gson:2.11.0")
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:core:1.6.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}
