// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Captures screenshots of the main screens for the
// F-Droid listing. Run on an emulator/device; the PNGs are written to the app's internal
// files dir and pulled by CI (see .github/workflows/android.yml).
package org.kairos.agent

import android.graphics.Bitmap
import android.view.View
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import kotlin.concurrent.thread

@RunWith(AndroidJUnit4::class)
class ScreenshotTest {
    @get:Rule
    val compose = createAndroidComposeRule<org.kairos.agent.ui.MainActivity>()

    private var n = 0
    private val dir: File by lazy {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        // Internal files dir: pulled from CI with `adb exec-out run-as` (works on scoped storage).
        File(ctx.filesDir, "screenshots").apply {
            mkdirs()
            listFiles()?.forEach { it.delete() }
        }
    }

    private fun shot(name: String) {
        compose.waitForIdle()
        runCatching {
            val bmp = compose.onRoot().captureToImage().asAndroidBitmap()
            File(dir, "%02d_%s.png".format(++n, name)).outputStream()
                .use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
        }
    }

    private fun tab(tag: String) {
        compose.onNodeWithTag(tag).performClick()
        compose.waitForIdle()
    }

    private fun moreTab(tag: String) {
        compose.onNodeWithTag("more").performClick()
        compose.onNodeWithTag(tag).performClick()
        compose.waitForIdle()
    }

    /** Serve a small self-contained page over loopback so the Browser shot has real content. */
    private fun withLocalPage(block: (String) -> Unit) {
        val server = ServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        val page = """
            <!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1">
            <style>
              body{margin:0;font-family:system-ui,sans-serif;background:#0e1116;color:#e6edf3}
              .bar{padding:14px 16px;border-bottom:1px solid #262e39;color:#00e676;font-weight:600}
              .wrap{padding:18px 16px}
              h1{font-size:20px;margin:0 0 8px}
              p{color:#b6c2cf;line-height:1.5;font-size:13px}
              .card{background:#151a21;border:1px solid #262e39;border-radius:12px;padding:14px;margin-top:14px}
              .tag{display:inline-block;background:#0a3d1f;color:#9dffc4;border-radius:20px;
                   padding:3px 10px;font-size:11px;margin:6px 6px 0 0}
            </style></head><body>
            <div class="bar">Kairos · Browser agent</div>
            <div class="wrap">
              <h1>Page under agent control</h1>
              <p>Kairos reads this page, clicks links and fills forms. You can watch every step and
                 solve a CAPTCHA yourself when one appears.</p>
              <div class="card">
                <b>Session</b>
                <p>http://127.0.0.1 · sandbox demo</p>
                <span class="tag">read DOM</span><span class="tag">click</span>
                <span class="tag">fill form</span><span class="tag">screenshot</span>
              </div>
            </div></body></html>
        """.trimIndent().toByteArray()
        thread(isDaemon = true) {
            runCatching {
                while (true) {
                    server.accept().use { s ->
                        runCatching { s.getInputStream().read(ByteArray(4096)) }
                        val head = "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n" +
                            "Content-Length: ${page.size}\r\nConnection: close\r\n\r\n"
                        s.getOutputStream().apply {
                            write(head.toByteArray()); write(page); flush()
                        }
                    }
                }
            }
        }
        try {
            block("http://127.0.0.1:${server.localPort}/")
        } finally {
            runCatching { server.close() }
        }
    }

    @Test
    fun captureMainScreens() {
        val app = InstrumentationRegistry.getInstrumentation().targetContext
            .applicationContext as KairosApp
        compose.waitUntil(10000) {
            app.settings.activeSessionId.isNotBlank() && app.sessions.all().isNotEmpty()
        }
        shot("chat")
        tab("tab_Provider"); shot("provider")
        tab("tab_Characters"); shot("characters")
        tab("tab_Library"); shot("library")
        tab("tab_Plans"); shot("plans")
        moreTab("tab_Browser")
        withLocalPage { url ->
            runCatching { kotlinx.coroutines.runBlocking { app.browserPage.load(url) } }
            // WebView ignores the canvas translation when drawing into a bitmap; force a
            // software layer for the capture so it lands inside its bounds.
            val web = app.browserPage.view()
            InstrumentationRegistry.getInstrumentation().runOnMainSync { web.setLayerType(View.LAYER_TYPE_SOFTWARE, null) }
            shot("browser")
            InstrumentationRegistry.getInstrumentation().runOnMainSync { web.setLayerType(View.LAYER_TYPE_HARDWARE, null) }
        }
        moreTab("tab_Serial"); shot("serial")
        moreTab("tab_PC"); shot("pc")
        val files = dir.listFiles()?.filter { it.extension == "png" }?.sortedBy { it.name } ?: emptyList()
        assertEquals("expected the eight F-Droid screenshots: ${files.map { it.name }}", 8, files.size)
        assertEquals(
            listOf("01_chat.png", "02_provider.png", "03_characters.png", "04_library.png",
                "05_plans.png", "06_browser.png", "07_serial.png", "08_pc.png"),
            files.map { it.name },
        )
        assertTrue("screenshots are empty", files.all { it.length() > 0 })
    }
}
