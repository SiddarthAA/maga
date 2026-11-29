plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "ai.maga.app"
    compileSdk = 35
    defaultConfig {
        applicationId = "ai.maga.app"
        minSdk = 30
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }   // Pixel + emulator; sherpa-onnx ships 4 ABIs
    }
    // Release signing: the key lives outside the repo. Set MAGA_KEYSTORE (path to the .jks), MAGA_KEYSTORE_PASSWORD and
    // optionally MAGA_KEY_ALIAS / MAGA_KEY_PASSWORD, then `./gradlew assembleRelease`. Without them a release build is unsigned.
    val keystore = System.getenv("MAGA_KEYSTORE")
    signingConfigs {
        if (keystore != null) create("release") {
            storeFile = file(keystore)
            storePassword = System.getenv("MAGA_KEYSTORE_PASSWORD")
            keyAlias = System.getenv("MAGA_KEY_ALIAS") ?: "maga"
            keyPassword = System.getenv("MAGA_KEY_PASSWORD") ?: System.getenv("MAGA_KEYSTORE_PASSWORD")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            if (keystore != null) signingConfig = signingConfigs.getByName("release")
        }
    }
    buildFeatures { compose = true }
    androidResources { noCompress += "onnx" }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    val bom = platform("androidx.compose:compose-bom:2024.12.01")
    implementation(bom)
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.github.k2-fsa.sherpa-onnx:sherpa-onnx:v2.0.2@aar")   // "Hey Maga" keyword spotting
    val camerax = "1.4.1"
    implementation("androidx.camera:camera-camera2:$camerax")
    implementation("androidx.camera:camera-lifecycle:$camerax")
    implementation("androidx.camera:camera-view:$camerax")
    implementation("com.google.zxing:core:3.5.3")   // pairing QR
    testImplementation("junit:junit:4.13.2")
}
