import java.util.Properties

// Machine-local settings (never committed). The Picovoice AccessKey for the "Hey Raghvi" wake
// word comes from local.properties (picovoice.accessKey=...) or the PICOVOICE_ACCESS_KEY
// environment variable. Without it the app builds fine and says wake word isn't set up.
val localProperties = Properties().apply {
    rootProject.file("local.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) }
}
val picovoiceAccessKey: String =
    (localProperties.getProperty("picovoice.accessKey") ?: System.getenv("PICOVOICE_ACCESS_KEY") ?: "").trim()

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}
android {
    namespace = "com.raghvi.assistant"
    compileSdk = 37
    defaultConfig {
        applicationId = "com.raghvi.assistant"
        minSdk = 26
        targetSdk = 36
        versionCode = 1
        versionName = "1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        // buildConfigField("String", "BASE_URL", "\"http://10.0.2.2:8000/\"")
        // buildConfigField("String", "BASE_URL", "\"http://127.0.0.1:8000/\"")
        // buildConfigField("String", "BASE_URL", "\"https://landfill-citizen-large.ngrok-free.dev/\"")
        buildConfigField("String", "BASE_URL", "\"https://raghvi-backend.onrender.com/\"")
        buildConfigField("String", "PICOVOICE_ACCESS_KEY", "\"$picovoiceAccessKey\"")
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}
dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.graphics)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.material.icons.extended)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.retrofit)
    implementation(libs.retrofit.converter.kotlinx.serialization)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.androidx.security.crypto)
    implementation(libs.androidx.biometric)
    implementation(libs.androidx.browser)
    implementation(platform(libs.firebase.bom))
    implementation(libs.firebase.messaging)
    implementation(libs.porcupine.android)
    testImplementation(libs.junit)
    testImplementation(libs.okhttp.mockwebserver)
    androidTestImplementation(libs.androidx.junit)
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(platform(libs.androidx.compose.bom))
    androidTestImplementation(libs.androidx.compose.ui.test.junit4)
    debugImplementation(libs.androidx.compose.ui.tooling)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
}

// Apply the Google Services plugin only when google-services.json is present,
// so the app still builds before Firebase has been configured.
if (file("google-services.json").exists()) {
    apply(plugin = "com.google.gms.google-services")
}
