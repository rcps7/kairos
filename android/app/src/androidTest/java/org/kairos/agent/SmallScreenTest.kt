// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — narrow-screen layout smoke test (320 x 616 dp).
package org.kairos.agent

import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModelProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.kairos.agent.ui.KairosRoot
import org.kairos.agent.ui.KairosTheme
import org.kairos.agent.ui.MainViewModel

@RunWith(AndroidJUnit4::class)
class SmallScreenTest {
    @get:Rule
    val compose = createAndroidComposeRule<org.kairos.agent.ui.MainActivity>()

    /**
     * Keeps the real activity (for ActivityResultRegistryOwner / LocalContext) but constrains the
     * UI to the smallest supported phone width. This catches rows that only work on a wide emulator.
     */
    @Test
    fun primaryAndMoreScreensFitAt320Dp() {
        val app = InstrumentationRegistry.getInstrumentation().targetContext.applicationContext as KairosApp
        val vm = ViewModelProvider(compose.activity)[MainViewModel::class.java]
        compose.activityRule.scenario.onActivity { activity ->
            activity.setContent {
                KairosTheme {
                    Box(Modifier.width(320.dp).height(616.dp)) {
                        KairosRoot(vm, app)
                    }
                }
            }
        }
        compose.waitForIdle()

        listOf(
            "tab_Chat" to "messages",
            "tab_Provider" to "provider",
            "tab_Characters" to "characters",
            "tab_Library" to "library",
            "tab_Plans" to "plans",
        ).forEach { (tab, screen) ->
            compose.onNodeWithTag(tab).performClick()
            compose.onNodeWithTag(screen).assertExists()
        }

        compose.onNodeWithTag("more").performClick()
        listOf("tab_Memory", "tab_Connect", "tab_Skills", "tab_Git",
            "tab_Media", "tab_PC", "tab_Browser", "tab_Serial", "tab_Operations", "tab_Update").forEach { tag ->
            compose.onNodeWithTag(tag).performScrollTo().assertExists()
        }
        compose.onNodeWithTag("tab_PC").performScrollTo().performClick()
        compose.onNodeWithTag("pc").assertExists()
    }
}
