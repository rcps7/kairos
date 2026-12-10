// SPDX-License-Identifier: GPL-3.0-or-later
// Remote-control client: crypto vector shared with tests/test_remote_api.py, pairing links, a fake
// sealed server (MockWebServer), and an interop test against the real desktop server when available.
package org.kairos.agent

import kotlinx.serialization.json.*
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.kairos.agent.remote.*
import java.io.File
import java.util.concurrent.TimeUnit

class RemoteTest {
    private val secret = RemoteCrypto.b64e(ByteArray(32) { it.toByte() })

    @Test fun knownVectorMatchesDesktop() {
        val key = RemoteCrypto.deriveKey(secret)
        assertEquals("aa40b0756d7874a5acadca61b8b409985915c707bc7b06f7cbb6c5b4f90d228f", key.joinToString("") { "%02x".format(it) })
        assertEquals("aa609800", RemoteCrypto.keyId(key))
        val (_, c) = RemoteCrypto.seal(key, """{"op":"ping"}""".toByteArray(), RemoteCrypto.reqAad(1700000000), ByteArray(12))
        assertEquals("ofjvu6mWWm60OkaarF_gsoc2glyksuVUeRLhyWI", RemoteCrypto.b64e(c))
        assertEquals("""{"op":"ping"}""", String(RemoteCrypto.open(key, ByteArray(12), c, RemoteCrypto.reqAad(1700000000))))
        assertThrows(Exception::class.java) { RemoteCrypto.open(key, ByteArray(12), c, RemoteCrypto.reqAad(1700000001)) }
    }

    @Test fun pairingLinks() {
        val p = PairingLink.parse("kairos://pair?host=192.168.1.5&port=8766&key=$secret&name=My%20PC")
        assertEquals(Pairing("192.168.1.5", 8766, secret, "My PC"), p)
        for (bad in listOf("https://x", "kairos://pair?host=1.2.3.4&port=0&key=$secret", "kairos://pair?host=a b&port=1&key=$secret",
                "kairos://pair?host=1.2.3.4&port=80&key=short"))
            assertThrows(IllegalArgumentException::class.java) { PairingLink.parse(bad) }
        assertEquals(p, PairingLink.parse(PairingLink.build(p)))
    }

    @Test fun pairingLinkVariantsAreAccepted() {
        // A host pasted as a full URL, a `secret` alias and a port embedded in the host.
        val urlHost = PairingLink.parse(
            "kairos://pair?host=" + java.net.URLEncoder.encode("http://192.168.1.21:9000", "UTF-8") +
                "&port=8766&secret=$secret&name=Studio")
        assertEquals("192.168.1.21", urlHost.host)
        assertEquals(9000, urlHost.port)
        assertEquals("Studio", urlHost.name)

        val withPort = PairingLink.parse("kairos://pair?host=192.168.1.22:9100&port=8766&key=$secret")
        assertEquals("192.168.1.22", withPort.host)
        assertEquals(9100, withPort.port)

        val v6 = PairingLink.parse("kairos://pair?host=%5Bfe80%3A%3A1%5D&port=8766&key=$secret")
        assertEquals("fe80::1", v6.host)

        assertThrows(IllegalArgumentException::class.java) {
            PairingLink.parse("kairos://pair?host=0.0.0.0&port=8766&key=$secret")
        }
    }

    @Test fun pairingLinkExtractionFromQrText() {
        val p = Pairing("192.168.1.5", 8766, secret, "My PC")
        val link = PairingLink.build(p)
        assertEquals(p, PairingLink.extract(link))
        assertEquals(p, PairingLink.extract("Scan this:\n$link\nThanks"))
        assertEquals(p, PairingLink.extract("\"$link\""))
        // JSON payloads are accepted too.
        val json = """{"host":"192.168.1.5","port":8766,"key":"$secret","name":"My PC"}"""
        assertEquals(p, PairingLink.extract(json))
        assertNull(PairingLink.extract("just some text"))
        assertNull(PairingLink.extract("""{"host":"1.2.3.4"}"""))
    }

    @Test fun probeReportsAuthenticationAndHints() {        val s = fakeServer(v2 = true)
        try {
            val good = RemoteClient(Pairing(s.hostName, s.port, secret, "PC")).probe()
            assertTrue(good.reachable)
            assertTrue(good.authenticated)
            assertEquals(2, good.status?.protocol)

            val wrong = RemoteClient(
                Pairing(s.hostName, s.port, RemoteCrypto.b64e(ByteArray(32) { 9 }), "PC")).probe()
            assertTrue("hello should still answer", wrong.reachable)
            assertFalse(wrong.authenticated)
            assertTrue("expected a hint, got '${wrong.hint}'", wrong.hint.isNotBlank())
        } finally { s.shutdown() }

        val deadPort = java.net.ServerSocket(0).use { it.localPort }
        val dead = RemoteClient(Pairing("127.0.0.1", deadPort, secret, "PC")).probe()
        assertFalse(dead.reachable)
        assertTrue("expected an explanation, got '${dead.error}'", dead.error.isNotBlank())
    }

    /** Minimal server implementing v1, plus the additive v2 operations when [v2] is set. */
    private fun fakeServer(v2: Boolean = false): MockWebServer = MockWebServer().apply {
        val key = RemoteCrypto.deriveKey(secret)
        val jobs = mutableMapOf<String, Int>()
        val features = if (v2) listOf("jobs", "job_progress", "job_cancel", "job_events",
            "plans", "plan_handoff", "media_transfer", "skills", "skill_run")
        else listOf("jobs", "plans")
        dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                if (request.path == "/v1/hello") {
                    return MockResponse().setBody(buildJsonObject {
                        put("service", "kairos-remote"); put("kid", RemoteCrypto.keyId(key))
                        putJsonObject("protocol") { put("min", 1); put("max", if (v2) 2 else 1) }
                        put("appVersion", "0.23.0"); put("platform", "desktop"); put("name", "PC")
                        putJsonArray("features") { features.forEach { add(it) } }
                    }.toString())
                }
                val env = Json.parseToJsonElement(request.body.readUtf8()).jsonObject
                if (env["kid"]!!.jsonPrimitive.content != RemoteCrypto.keyId(key)) return MockResponse().setResponseCode(401).setBody("""{"error":"unauthorized"}""")
                val n = env["n"]!!.jsonPrimitive.content
                val req = Json.parseToJsonElement(String(RemoteCrypto.open(key, RemoteCrypto.b64d(n), RemoteCrypto.b64d(env["c"]!!.jsonPrimitive.content),
                    RemoteCrypto.reqAad(env["ts"]!!.jsonPrimitive.long)))).jsonObject
                val args = req["args"]!!.jsonObject
                val result: JsonObject = when (req["op"]!!.jsonPrimitive.content) {
                    "ping" -> buildJsonObject { put("ok", true); putJsonObject("result") {
                        put("name", "PC"); put("version", "0.23.0"); put("character", "General"); put("busy", 0)
                        putJsonObject("protocol") { put("min", 1); put("max", if (v2) 2 else 1) }
                        putJsonArray("features") { features.forEach { add(it) } }
                    } }
                    "chat" -> buildJsonObject { put("ok", true); put("result", "echo: " + args["prompt"]!!.jsonPrimitive.content) }
                    "submit" -> { jobs["job-1"] = 0; buildJsonObject { put("ok", true); putJsonObject("result") { put("id", "job-1") } } }
                    "job" -> {
                        val k = jobs.merge("job-1", 1, Int::plus)!!
                        buildJsonObject { put("ok", true); putJsonObject("result") {
                            put("id", "job-1"); put("prompt", "x"); put("mode", "execute")
                            put("status", if (v2 || k >= 2) "done" else "running")
                            put("progress", "step")
                            put("output_tail", "partial output")
                            put("plan_id", "plan-1")
                            putJsonArray("steps") { addJsonObject { put("id", "s1"); put("idx", 0)
                                put("title", "do it"); put("status", "done"); put("result", "done") } }
                            put("result", "finished")
                        } }
                    }
                    "job_events" -> {
                        val after = args["after"]?.jsonPrimitive?.longOrNull ?: 0
                        val done = after >= 1
                        buildJsonObject { put("ok", true); putJsonObject("result") {
                            putJsonArray("events") {
                                if (!done) addJsonObject {
                                    put("seq", 1); put("type", "progress"); put("text", "step 1"); put("ts", 1)
                                } else addJsonObject {
                                    put("seq", 2); put("type", "output"); put("text", "finished"); put("ts", 2)
                                }
                            }
                            put("next", if (done) 2 else 1)
                            put("done", done)
                        } }
                    }
                    "jobs" -> buildJsonObject { put("ok", true); putJsonArray("result") { addJsonObject {
                        put("id", "job-1"); put("prompt", "x"); put("mode", "execute")
                        put("status", "done"); put("progress", "step"); put("created", 1)
                    } } }
                    "cancel" -> buildJsonObject { put("ok", true); put("result", "cancellation_requested") }
                    // Matches the real desktop: planner rows are [id, goal, status, created_at]
                    // and carry no steps; `plan` returns the object with steps.
                    "plans" -> buildJsonObject { put("ok", true); putJsonArray("result") {
                        addJsonArray { add("plan-1"); add("ship"); add("done")
                            add("2026-01-02T03:04:05+00:00") }
                    } }
                    "plan" -> buildJsonObject { put("ok", true); putJsonObject("result") {
                        put("id", "plan-1"); put("goal", "ship"); put("status", "done"); put("created", 1)
                        putJsonArray("steps") { addJsonObject { put("id", "s1"); put("idx", 0)
                            put("title", "do it"); put("status", "done"); put("result", "ok") } }
                    } }
                    "plan_submit" -> buildJsonObject { put("ok", true); putJsonObject("result") { put("id", "plan-2") } }
                    "media_download" -> buildJsonObject { put("ok", true); putJsonObject("result") {
                        put("id", "media-1"); put("title", "clip"); put("size", 5)
                        put("sha256", "abc"); put("transfer_token", "token"); put("expires", 99)
                    } }
                    "file_chunk" -> buildJsonObject { put("ok", true); putJsonObject("result") {
                        put("data", java.util.Base64.getEncoder().encodeToString("hello".toByteArray()))
                        put("eof", true)
                    } }
                    "skills" -> buildJsonObject { put("ok", true); putJsonArray("result") {
                        addJsonObject { put("name", "pc_skill"); put("description", "runs on the PC") }
                        add("plain_name")
                    } }
                    "skill_run" -> buildJsonObject { put("ok", true); putJsonObject("result") {
                        put("result", "ran " + args["name"]!!.jsonPrimitive.content)
                    } }
                    else -> buildJsonObject { put("ok", false); put("error", "unknown op") }
                }
                val (rn, rc) = RemoteCrypto.seal(key, result.toString().toByteArray(), RemoteCrypto.respAad(n))
                return MockResponse().setBody(buildJsonObject { put("v", 1); put("n", RemoteCrypto.b64e(rn)); put("c", RemoteCrypto.b64e(rc)) }.toString())
            }
        }
        start()
    }

    @Test fun clientAgainstFakeServer() {
        val s = fakeServer()
        try {
            val c = RemoteClient(Pairing(s.hostName, s.port, secret, "PC"))
            assertEquals("PC · Kairos 0.23.0 · General · protocol 1", c.ping())
            assertEquals(setOf("jobs", "plans"), c.status().features)
            assertEquals("echo: hi", c.chat("hi"))
            val updates = mutableListOf<String>()
            val j = c.runJob("x", "execute", pollMs = 1, onUpdate = { updates += it.status })
            assertEquals("done", j.status); assertEquals("finished", j.result); assertEquals(listOf("running", "done"), updates)
            assertEquals(1, c.jobs().size)
            assertEquals("cancellation_requested", c.cancel("job-1"))
            assertEquals("unknown op", assertThrows(RemoteError::class.java) { c.call("bogus") }.message)
            val wrong = RemoteClient(Pairing(s.hostName, s.port, RemoteCrypto.b64e(ByteArray(32) { 9 }), "PC"))
            assertTrue(assertThrows(RemoteError::class.java) { wrong.ping() }.message!!.contains("rejected"))
        } finally { s.shutdown() }
    }

    @Test fun v2EventsPlansAndMedia() {
        val s = fakeServer(v2 = true)
        try {
            val c = RemoteClient(Pairing(s.hostName, s.port, secret, "PC"))
            val hello = c.hello()
            assertEquals(2, hello.protocol)
            assertTrue("job_events" in hello.features)
            assertEquals("0.23.0", hello.version)

            val events = mutableListOf<RemoteEvent>()
            val j = c.runJob("x", "execute", pollMs = 1, onEvent = { events += it })
            assertEquals("done", j.status)
            assertEquals("finished", j.result)
            assertEquals("plan-1", j.planId)
            assertEquals("partial output", j.outputTail)
            assertEquals("do it", j.steps.single().title)
            assertEquals(listOf("step 1", "finished"), events.map { it.text })

            val plans = c.plans()
            assertEquals("plan-1", plans.single().id)
            assertEquals("ship", plans.single().goal)
            assertEquals("done", plans.single().status)
            assertTrue("created_at should parse", plans.single().createdAt > 0)
            assertTrue("list rows carry no steps", plans.single().steps.isEmpty())
            assertEquals("do it", c.plan("plan-1").steps.single().title)
            assertEquals("plan-2", c.planSubmit("ship", listOf("a", "b", "c")))
            assertEquals("plan-1", c.plan("plan-1").id)

            val media = c.mediaDownload("https://example/clip", "mp3")
            assertEquals("clip", media.title)
            assertEquals("token", media.transferToken)
            val chunk = c.fileChunk("token", 0, 5)
            assertEquals("hello", String(chunk.data))
            assertTrue(chunk.eof)

            val pcSkills = c.skills()
            assertEquals(listOf("pc_skill", "plain_name"), pcSkills.map { it.name })
            assertEquals("runs on the PC", pcSkills.first().description)
            assertEquals("", pcSkills.last().description)
            assertEquals("ran pc_skill", c.runSkill("pc_skill", mapOf("a" to "b")))
        } finally { s.shutdown() }
    }

    /**
     * Optional real v2 interop. Set KAIROS_DESKTOP_V2_REPO to the desktop checkout; CI without that
     * checkout skips this test while the v1 interop test still runs.
     */
    @Test fun interopWithDesktopV2Server() {
        val configured = System.getenv("KAIROS_DESKTOP_V2_REPO")
        assumeTrue("KAIROS_DESKTOP_V2_REPO is not set", !configured.isNullOrBlank())
        val repo = File(configured!!).canonicalFile
        assumeTrue(File(repo, "kairos/remote_api.py").isFile)
        val py = System.getenv("KAIROS_PYTHON") ?: "python3"
        assumeTrue(runCatching { ProcessBuilder(py, "-c", "import cryptography").start().waitFor() == 0 }.getOrDefault(false))
        val port = java.net.ServerSocket(0).use { it.localPort }
        val proc = ProcessBuilder(py, "-m", "kairos.remote_api", "serve-test", "--host", "127.0.0.1", "--port", "$port", "--secret", secret)
            .directory(repo).redirectErrorStream(true).start()
        try {
            val line = proc.inputStream.bufferedReader().readLine()
            assertTrue("server output: $line", line?.contains("test server") == true)
            val c = RemoteClient(Pairing("127.0.0.1", port, secret, "PC"))
            assertEquals(2, c.hello().protocol)
            assertTrue("job_events" in c.hello().features)
            val events = mutableListOf<RemoteEvent>()
            val j = c.runJob("build the report", "execute", pollMs = 100, onEvent = { events += it })
            assertEquals("done", j.status)
            assertEquals("done [execute]: build the report", j.result)
            assertTrue("progress event expected", events.any { it.type == "progress" })

            val jobId = c.planSubmit("ship it", listOf("one", "two", "three"))
            var planJob = c.job(jobId)
            for (i in 0 until 50) {
                if (planJob.status in setOf("done", "error", "cancelled")) break
                Thread.sleep(100)
                planJob = c.job(jobId)
            }
            assertEquals("done", planJob.status)
            assertTrue(!planJob.planId.isNullOrBlank())
            assertEquals(3, planJob.steps.size)

            // The real desktop lists planner rows (no steps); the serve-test echo engine lists
            // plan objects. Both must normalize, and `plan(id)` must carry the steps.
            val listed = c.plans(50).first { it.id == planJob.planId }
            assertEquals("ship it", listed.goal)
            if (listed.steps.isEmpty()) {
                assertEquals(3, c.plan(listed.id).steps.size)
            } else {
                assertEquals(3, listed.steps.size)
            }
        } finally { proc.destroy(); proc.waitFor(5, TimeUnit.SECONDS) }
    }

    /** Runs the real desktop server (kairos/remote_api.py serve-test) when Python + cryptography exist. */
    @Test fun interopWithDesktopServer() {
        val repo = File("../..").canonicalFile
        assumeTrue(File(repo, "kairos/remote_api.py").isFile)
        val py = System.getenv("KAIROS_PYTHON") ?: "python3"
        assumeTrue(runCatching { ProcessBuilder(py, "-c", "import cryptography").start().waitFor() == 0 }.getOrDefault(false))
        val port = java.net.ServerSocket(0).use { it.localPort }
        val proc = ProcessBuilder(py, "-m", "kairos.remote_api", "serve-test", "--host", "127.0.0.1", "--port", "$port", "--secret", secret)
            .directory(repo).redirectErrorStream(true).start()
        try {
            val line = proc.inputStream.bufferedReader().readLine()
            assertTrue("server output: $line", line?.contains("test server") == true)
            val c = RemoteClient(Pairing("127.0.0.1", port, secret, "PC"))
            // Do not pin the desktop app version here: the compatibility contract is the protocol,
            // and the PC line releases independently of the Android app.
            assertTrue(c.ping().contains("Kairos"))
            assertEquals("echo: hello", c.chat("hello"))
            val j = c.runJob("build the report", "execute", pollMs = 100)
            assertEquals("done", j.status)
            assertEquals("done [execute]: build the report", j.result)
            assertEquals("step 1/1", j.progress)
        } finally { proc.destroy(); proc.waitFor(5, TimeUnit.SECONDS) }
    }
}
