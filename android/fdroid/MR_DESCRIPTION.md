New App: org.kairos.agent (KAIROS)

KAIROS is a self-evolving AI agent client for Android, a native Kotlin/Jetpack
Compose port of the desktop agent (https://github.com/rcps7/kairos).

- Licence: GPL-3.0-or-later (LICENSE and NOTICE in the repo root).
- No ads, no trackers, no Google Play Services, no Firebase. Fully FOSS
  dependencies (Compose, OkHttp, Jsoup, Jakarta Mail, Rhino, JGit, Vosk).
- Minimum Android 10 (API 29), target SDK 35.

Build notes
- Only the `fdroid` product flavour is proposed here:
  `gradle fdroid` → `app/build/outputs/apk/fdroid/release/app-fdroid-release.apk`.
- The separate `full` flavour adds `youtubedl-android` (prebuilt yt-dlp, Python
  and ffmpeg). It is distributed via GitHub Releases and IzzyOnDroid and is not
  part of this metadata.
- Gradle 8.10.2 is pinned in `android/gradle/wrapper/gradle-wrapper.properties`
  for the build server's `gradlew-fdroid`; AGP 8.7.3, JDK 17.

Things reviewers may raise
- **Vosk / JNA prebuilt native code.** Offline speech recognition uses
  `com.alphacephei:vosk-android` (Apache-2.0) and JNA, which ship prebuilt
  `.so`/jar artefacts. Voice is optional: without a downloaded model the app
  uses the system speech recogniser. If required, we can add `srclibs`, build
  the libraries from source, or make the dependency opt-in.
- **Network services.** All AI providers are user-configured OpenAI-compatible
  endpoints (local servers such as llama.cpp/Ollama work and are documented);
  Telegram, email and git are optional and only active after the user configures
  them. So no non-free service is a hard dependency.

Reproducible builds
- We publish signed APKs on GitHub Releases and pin that certificate with
  `AllowedAPKSigningKeys`. If the F-Droid build matches ours, users can move
  between the two signatures without reinstalling. We are happy to iterate on
  reproducibility; the app does not self-update.

Upstream release
- https://github.com/rcps7/kairos/releases/tag/v0.16.5-android.1
- Fastlane metadata (title, descriptions, icon, 8 screenshots, changelog) is in
  the source tree under `android/fastlane/metadata/android/en-US/`.
