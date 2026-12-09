# Screenshots and device checks

The app targets API 29+. Instrumented tests and screenshots need a device or emulator; the
build machine used for a release may not have one, so run these before publishing when possible.

```sh
# 1. Install the build under test
adb install -r app/build/outputs/apk/full/debug/app-full-debug.apk

# 2. Instrumented UI tests (Chat, Skills, Operations, Automations, Routing)
gradle connectedFullDebugAndroidTest

# 3. Capture the main screens
for screen in chat plans skills operations automations routing; do
  adb shell screencap -p "/sdcard/kairos-$screen.png"
  adb pull "/sdcard/kairos-$screen.png" "docs/screenshots/$screen.png"
done
```

Check on a 320 dp wide device that the chat composer, the citation chips and the plan action
rows do not clip. Rotate once and confirm the composer stays above the navigation bar.
