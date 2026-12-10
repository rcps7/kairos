// SPDX-License-Identifier: GPL-3.0-or-later
package org.kairos.agent

import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test
import org.kairos.agent.llm.ChatMessage
import org.kairos.agent.llm.LlmClient
import org.kairos.agent.llm.LlmException

class LlmClientTest {
    private val c = LlmClient()

    @Test fun parseModelsShapes() {
        assertEquals(listOf("a", "b"), c.parseModels("""{"data":[{"id":"b"},{"id":"a"},{"id":"a"}]}"""))
        assertEquals(listOf("m1"), c.parseModels("""{"models":[{"name":"m1"}]}"""))
        assertEquals(listOf("x", "y"), c.parseModels("""["y","x"]"""))
    }

    @Test fun parseSse() {
        assertEquals("Hi", c.parseSseLine("""data: {"choices":[{"delta":{"content":"Hi"}}]}"""))
        assertEquals(LlmClient.DONE, c.parseSseLine("data: [DONE]"))
        assertNull(c.parseSseLine(": keep-alive"))
    }

    @Test fun chatNonStreamingAgainstServer() = runTest {
        MockWebServer().use { s ->
            s.enqueue(MockResponse().setBody("""{"choices":[{"message":{"content":"pong"}}],"usage":{"prompt_tokens":3,"completion_tokens":1}}"""))
            s.start()
            val r = c.chat(s.url("/v1/chat/completions").toString(), "k", "m", listOf(ChatMessage("user", "ping")))
            assertEquals("pong", r.text)
            assertEquals(1, r.usage?.completionTokens)
            val req = s.takeRequest()
            assertEquals("Bearer k", req.getHeader("Authorization"))
            assertTrue(req.body.readUtf8().contains("\"model\":\"m\""))
        }
    }

    @Test fun chatStreaming() = runTest {
        MockWebServer().use { s ->
            s.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setBody(
                "data: {\"choices\":[{\"delta\":{\"content\":\"po\"}}]}\n\n" +
                    "data: {\"choices\":[{\"delta\":{\"content\":\"ng\"}}]}\n\ndata: [DONE]\n\n"))
            s.start()
            val parts = mutableListOf<String>()
            val r = c.chat(s.url("/chat/completions").toString(), "k", "m",
                listOf(ChatMessage("user", "ping")), onDelta = { parts += it })
            assertEquals("pong", r.text); assertEquals(listOf("po", "ng"), parts)
        }
    }

    @Test fun missingKeyRaises() = runTest {
        try { c.chat("https://x/chat/completions", "", "m", emptyList()); fail() } catch (e: LlmException) { }
    }

    @Test fun listModelsUsesDerivedUrl() = runTest {
        MockWebServer().use { s ->
            s.enqueue(MockResponse().setBody("""{"data":[{"id":"z"}]}""")); s.start()
            assertEquals(listOf("z"), c.listModels(s.url("/v1/chat/completions").toString(), "k"))
            assertEquals("/v1/models", s.takeRequest().path)
        }
    }

    @Test fun chatSendsTheRequestedTemperature() = runTest {
        MockWebServer().use { s ->
            s.enqueue(MockResponse().setBody("""{"choices":[{"message":{"content":"ok"}}]}"""))
            s.start()
            c.chat(s.url("/v1/chat/completions").toString(), "k", "kimi-k3",
                listOf(ChatMessage("user", "ping")), temperature = 1.0)
            val body = s.takeRequest().body.readUtf8()
            assertTrue("temperature must be 1.0 for Moonshot, body=$body",
                body.contains("\"temperature\":1.0"))
        }
    }

    @Test fun localChatWithoutKeySendsNoAuthorization() = runTest {
        MockWebServer().use { s ->
            s.enqueue(MockResponse().setBody("""{"choices":[{"message":{"content":"local ok"}}]}"""))
            s.start()
            val r = c.chat(s.url("/v1/chat/completions").toString(), "", "llama3.2",
                listOf(ChatMessage("user", "ping")), requireKey = false)
            assertEquals("local ok", r.text)
            assertNull("local servers must not receive an Authorization header",
                s.takeRequest().getHeader("Authorization"))
        }
    }

    @Test fun latencyProbeMeasuresAndRejectsFailures() = runTest {
        MockWebServer().use { s ->
            s.enqueue(MockResponse().setBody("""{"data":[{"id":"m"}]}"""))
            s.start()
            val ok = c.latency(s.url("/v1/chat/completions").toString(), "", requireKey = false)
            assertNotNull(ok)
            assertTrue("latency should be non-negative", (ok ?: -1) >= 0)
            assertTrue(s.takeRequest().path!!.endsWith("/v1/models"))

            s.enqueue(MockResponse().setResponseCode(500).setBody("nope"))
            assertNull(c.latency(s.url("/v1/chat/completions").toString(), "", requireKey = false))
            assertNull(c.latency("", "", requireKey = false))
        }
    }
}
