// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. On-device UI smoke tests: every screen opens,
// the menus are navigable, and the chat/provider/memory/voice controls stay wired.
package org.kairos.agent

import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class UiSmokeTest {
    @get:Rule
    val compose = createAndroidComposeRule<org.kairos.agent.ui.MainActivity>()

    private val app: KairosApp
        get() = InstrumentationRegistry.getInstrumentation().targetContext.applicationContext as KairosApp

    /** Open "More", scroll the menu if needed, and select [tag]. */
    private fun moreTo(tag: String) {
        compose.onNodeWithTag("more").performClick()
        compose.onNodeWithTag(tag).assertExists()
        compose.onNodeWithTag(tag).performScrollTo()
        compose.onNodeWithTag(tag).performClick()
        compose.waitForIdle()
    }

    @Test
    fun everyTabOpens() {
        // Primary bottom-bar tabs.
        listOf(
            "tab_Chat" to "messages",
            "tab_Provider" to "provider",
            "tab_Characters" to "characters",
            "tab_Library" to "library",
            "tab_Plans" to "plans",
        ).forEach { (tag, screen) ->
            compose.onNodeWithTag(tag).performClick()
            compose.onNodeWithTag(screen).assertExists()
        }

        // Every secondary destination is in the More menu and reachable (it scrolls).
        val more = listOf(
            "tab_Memory" to "memory",
            "tab_Connect" to "connect",
            "tab_Skills" to "skills",
            "tab_Git" to "git",
            "tab_Media" to "media",
            "tab_PC" to "pc",
            "tab_Browser" to "browser",
            "tab_Serial" to "serial",
            "tab_Operations" to "operations",
            "tab_Update" to "update",
        )
        compose.onNodeWithTag("more").performClick()
        more.forEach { (tag, _) -> compose.onNodeWithTag(tag).assertExists() }
        compose.onNodeWithTag("tab_Memory").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("memory").assertExists()
        more.drop(1).forEach { (tag, screen) ->
            moreTo(tag)
            compose.onNodeWithTag(screen).assertExists()
        }
    }

    @Test
    fun providerModelPickerSelectsAModel() {
        compose.onNodeWithTag("tab_Provider").performClick()
        compose.onNodeWithTag("provider_card_deepseek").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("api_url").assertTextContains("deepseek", substring = true)

        val available = app.settings.cachedModels("deepseek")
        assertTrue("no models offered for deepseek", available.isNotEmpty())
        val candidate = available.firstOrNull { it != app.settings.model("deepseek") }
            ?: available.first()

        compose.onNodeWithTag("choose_model").performScrollTo().performClick()
        compose.onNodeWithTag("model_sheet").assertExists()
        compose.onNodeWithTag("model_$candidate").assertExists()
        compose.onNodeWithTag("model_$candidate").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("model_field").assertTextContains(candidate, substring = true)
    }

    @Test
    fun chatModeAndClearWork() {
        compose.waitUntil(10000) {
            app.settings.activeSessionId.isNotBlank() && app.sessions.all().isNotEmpty()
        }
        compose.onNodeWithTag("tab_Chat").performClick()
        compose.onNodeWithTag("mode_plan").performClick()
        compose.waitForIdle()
        assertEquals("plan", app.settings.agentMode)
        compose.onNodeWithTag("mode_chat").performClick()
        compose.waitForIdle()
        assertEquals("chat", app.settings.agentMode)

        compose.onNodeWithTag("clear_chat").performClick()
        compose.onNodeWithText("Clear conversation?", substring = true).assertExists()
        compose.onNodeWithTag("confirm_clear").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("Hi, I'm Kairos", substring = true).assertExists()
    }

    @Test
    fun memoryPcAndVoiceControlsWork() {
        val unique = "smoke-memory-" + System.currentTimeMillis()

        moreTo("tab_Memory")
        compose.onNodeWithTag("memory_input").performTextInput(unique)
        compose.onNodeWithTag("memory_add").performClick()
        compose.waitForIdle()
        compose.onNodeWithText(unique, substring = true).assertExists()
        app.store.allMemories().firstOrNull { it.content == unique }?.let { app.store.forget(it.id) }

        moreTo("tab_PC")
        compose.onNodeWithTag("pc_link").performTextInput("not-a-pairing-link")
        compose.onNodeWithText("doesn't look like a valid pairing link", substring = true)
            .assertExists()
        compose.onNodeWithTag("pc_link").performTextClearance()

        moreTo("tab_Media")
        compose.onNodeWithTag("choose_media_folder").assertExists()
        compose.onNodeWithTag("media").performScrollToNode(hasTestTag("voice_vosk"))
        val before = app.settings.voiceEngine
        compose.onNodeWithTag("voice_vosk")
            .performSemanticsAction(androidx.compose.ui.semantics.SemanticsActions.OnClick)
        compose.waitForIdle()
        assertEquals("vosk", app.settings.voiceEngine)
        app.settings.voiceEngine = before
    }
}
