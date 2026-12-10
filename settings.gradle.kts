pluginManagement {
    repositories {
        google()
        // Google-hosted Maven Central mirror reduces transient 429 responses
        // from repo.maven.apache.org on shared CI runners.
        maven {
            url = uri("https://maven-central.storage-download.googleapis.com/maven2/")
        }
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)

    repositories {
        google()
        // Keep Maven Central as a fallback; do not remove upstream provenance.
        maven {
            url = uri("https://maven-central.storage-download.googleapis.com/maven2/")
        }
        mavenCentral()
    }
}

rootProject.name = "RootPulse-Intelligence"

include(":android:rootpulse")
