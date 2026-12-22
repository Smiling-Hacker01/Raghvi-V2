plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}

// Release signing comes from environment variables (CI) or from Gradle properties
// in the user's own ~/.gradle/gradle.properties. Neither the keystore nor its
// passwords ever live in this repository.
fun releaseSetting(name: String): String? =
    (providers.environmentVariable(name).orNull ?: providers.gradleProperty(name).orNull)
        ?.trim()
        ?.takeIf { it.isNotEmpty() }

val releaseKeystore = releaseSetting("RAGHVI_KEYSTORE_FILE")?.let { file(it) }
val releaseStorePassword = releaseSetting("RAGHVI_KEYSTORE_PASSWORD")
val releaseKeyAlias = releaseSetting("RAGHVI_KEY_ALIAS")
val releaseKeyPassword = releaseSetting("RAGHVI_KEY_PASSWORD")
val releaseSigningProblem: String? = when {
    releaseKeystore == null || releaseStorePassword == null ||
        releaseKeyAlias == null || releaseKeyPassword == null ->
        "Release signing is not set up. Set RAGHVI_KEYSTORE_FILE, RAGHVI_KEYSTORE_PASSWORD, " +
            "RAGHVI_KEY_ALIAS and RAGHVI_KEY_PASSWORD as environment variables or in " +
            "~/.gradle/gradle.properties."
    !releaseKeystore.isFile -> "Release keystore not found at ${releaseKeystore.path}."
    else -> null
}

// Every build gets a higher versionCode than the one before, so testers can update
// in place: CI passes RAGHVI_VERSION_CODE, otherwise the commit count is used.
val gitCommitCount: Int? = runCatching {
    providers.exec {
        commandLine("git", "rev-list", "--count", "HEAD")
        isIgnoreExitValue = true
    }.standardOutput.asText.get().trim().toIntOrNull()
}.getOrNull()
val appVersionCode: Int = releaseSetting("RAGHVI_VERSION_CODE")?.let {
    requireNotNull(it.toIntOrNull()?.takeIf { code -> code > 0 }) {
        "RAGHVI_VERSION_CODE must be a positive whole number, got '$it'."
    }
} ?: gitCommitCount?.takeIf { it > 0 } ?: 1

android {
    namespace = "com.raghvi.assistant"
    compileSdk = 37
    defaultConfig {
        applicationId = "com.raghvi.assistant"
        minSdk = 26
        targetSdk = 36
        versionCode = appVersionCode
        versionName = "1.0.$appVersionCode"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        // buildConfigField("String", "BASE_URL", "\"http://10.0.2.2:8000/\"")
        // buildConfigField("String", "BASE_URL", "\"http://127.0.0.1:8000/\"")
        // buildConfigField("String", "BASE_URL", "\"https://landfill-citizen-large.ngrok-free.dev/\"")
        buildConfigField("String", "BASE_URL", "\"https://raghvi-backend.onrender.com/\"")
    }
    signingConfigs {
        if (releaseSigningProblem == null) {
            create("release") {
                storeFile = releaseKeystore
                storePassword = releaseStorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
            }
        }
    }
    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release")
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

// A release APK without the release key cannot be installed over a tester's copy,
// so building one is refused with the reason instead of producing an unsigned file.
if (releaseSigningProblem != null) {
    val problem = releaseSigningProblem
    tasks.matching { it.name == "packageRelease" || it.name == "bundleRelease" }
        .configureEach { doFirst { throw GradleException(problem) } }
}
