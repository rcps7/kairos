# Screenshots and device checks

The app targets API 29+. Instrumented tests and screenshots need a device or emulator; the
build machine used for a release may not have one, so run these before publishing when possible.

```sh
# 1. Install the build under test
adb install -r app/build/outputs/apk/full/debug/app-full-debug.apk

# 2. Instrumented UI tests (smoke, 320 dp layouts, device flows, screenshots)
gradle connectedFullDebugAndroidTest

# 3. Pull the eight F-Droid screenshots written by ScreenshotTest
#    (01_chat, 02_provider, 03_characters, 04_library, 05_plans,
#     06_browser, 07_serial, 08_pc)
adb exec-out run-as org.kairos.agent tar -cf - -C files screenshots | tar -xf -
```

Check on a 320 dp wide device that the chat composer, citation chips, plan/playbook action rows
and the Skills / Git / Media / Mobile & Remote button rows wrap without clipping. Rotate once
and confirm the composer stays above the navigation bar, then check both the dark and light
appearance (More → Appearance).
