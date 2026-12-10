// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Client for the desktop remote API (kairos/remote_api.py):
// pairing link, HKDF-SHA256 key derivation and AES-256-GCM sealed requests/responses, so the phone
// can chat with and run jobs on a PC agent over the LAN. Uses only javax.crypto (no new dependency).
package org.kairos.agent.remote

import kotlinx.serialization.json.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.URLDecoder
import java.net.UnknownHostException
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import java.util.concurrent.TimeUnit
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import javax.net.ssl.SSLException

object RemoteCrypto {
    private val SALT = "kairos-remote".toByteArray()
    private val INFO = "kairos-remote-v1 aes-256-gcm".toByteArray()
    private val rng = SecureRandom()

    fun b64e(b: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(b)
    fun b64d(s: String): ByteArray = Base64.getUrlDecoder().decode(s.trim().trimEnd('='))

    private fun hmac(key: ByteArray, data: ByteArray): ByteArray =
        Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key, "HmacSHA256")) }.doFinal(data)

    /** RFC 5869 HKDF-SHA256 for a 32-byte output (one expand block). */
    fun deriveKey(secret: String): ByteArray {
        val ikm = b64d(secret)
        require(ikm.size >= 32) { "Pairing key is too short." }
        val prk = hmac(SALT, ikm)
        return hmac(prk, INFO + byteArrayOf(1)).copyOf(32)
    }

    fun keyId(key: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(key).joinToString("") { "%02x".format(it) }.take(8)

    fun seal(key: ByteArray, plaintext: ByteArray, aad: ByteArray, nonce: ByteArray = ByteArray(12).also { rng.nextBytes(it) }): Pair<ByteArray, ByteArray> {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        c.updateAAD(aad)
        return nonce to c.doFinal(plaintext)
    }

    fun open(key: ByteArray, nonce: ByteArray, ciphertext: ByteArray, aad: ByteArray): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        c.updateAAD(aad)
        return c.doFinal(ciphertext)
    }

    fun reqAad(ts: Long) = "kairos-remote-v1|req|$ts".toByteArray()
    fun respAad(nonceB64: String) = "kairos-remote-v1|resp|$nonceB64".toByteArray()
}

data class Pairing(val host: String, val port: Int, val key: String, val name: String)

object PairingLink {
    /**
     * Parse `kairos://pair?host=..&port=..&key=..&name=..` (from `python -m kairos.remote_api pair`).
     * Also accepts a URL-encoded host, a `secret` alias for `key`, `H:MM`-style ports missing from
     * the host, and links where the host is a full `http://ip:port` URL.
     */
    fun parse(link: String): Pairing {
        val t = link.trim()
        require(t.startsWith("kairos://pair", ignoreCase = true)) { "Not a Kairos pairing link." }
        val query = t.substringAfter('?', "")
        require(query.isNotBlank()) { "The pairing link has no parameters." }
        val q = query.split('&').filter { '=' in it }.associate {
            it.substringBefore('=').lowercase() to URLDecoder.decode(it.substringAfter('='), "UTF-8")
        }
        val (rawHost, urlPort) = normalizeHost(q["host"].orEmpty(), q["port"]?.toIntOrNull())
        val host = rawHost.trim().trim('[', ']')
        require(host.isNotEmpty()) { "The pairing link has no host." }
        require(Regex("^[A-Za-z0-9.:\\-\\[\\]%]{1,100}$").matches(host)) {
            "Invalid host in pairing link."
        }
        require(host != "0.0.0.0" && host != "::") {
            "The pairing link points at 0.0.0.0. Run `python -m kairos.remote_api pair` on the PC " +
                "so it prints its LAN address."
        }
        val port = urlPort?.takeIf { it in 1..65535 }
            ?: throw IllegalArgumentException("Invalid port in pairing link.")
        val key = q["key"] ?: q["secret"].orEmpty()
        require(runCatching { RemoteCrypto.b64d(key).size >= 32 }.getOrDefault(false)) {
            "Invalid key in pairing link."
        }
        return Pairing(host, port, key, q["name"].orEmpty().ifBlank { host })
    }

    /** Builds the canonical link, used when the user edits the PC address. */
    fun build(p: Pairing): String {
        fun enc(s: String) = java.net.URLEncoder.encode(s, "UTF-8")
        return "kairos://pair?host=${enc(p.host)}&port=${p.port}&key=${enc(p.key)}&name=${enc(p.name)}"
    }

    /**
     * Pulls pairing data out of whatever a QR code contains: the plain `kairos://pair...` link
     * (possibly surrounded by text), or a JSON object with host/port/key. Returns null otherwise.
     */
    fun extract(text: String): Pairing? {
        val t = text.trim()
        val idx = t.indexOf("kairos://pair", ignoreCase = true)
        if (idx >= 0) {
            var candidate = t.substring(idx)
            val stop = candidate.indexOfFirst { it.isWhitespace() || it == '"' || it == '\'' || it == '>' }
            if (stop > 0) candidate = candidate.substring(0, stop)
            return runCatching { parse(candidate) }.getOrNull()
        }
        val json = runCatching { Json.parseToJsonElement(t).jsonObject }.getOrNull() ?: return null
        fun str(key: String) = json[key]?.jsonPrimitive?.contentOrNull
        val host = str("host").orEmpty()
        val port = str("port")?.toIntOrNull() ?: return null
        val key = str("key") ?: str("secret") ?: return null
        val name = str("name").orEmpty().ifBlank { host }
        return runCatching { parse(build(Pairing(host, port, key, name))) }.getOrNull()
    }

    /** Returns host without scheme/path/brackets and the effective port. */
    private fun normalizeHost(raw: String, port: Int?): Pair<String, Int?> {
        var host = raw.trim()
        if (host.isEmpty()) return host to port
        if (host.contains("://")) {
            val uri = runCatching { java.net.URI(host) }.getOrNull()
            if (uri?.host != null) {
                return uri.host to (uri.port.takeIf { it in 1..65535 } ?: port)
            }
        }
        if (host.startsWith("[")) {
            val end = host.indexOf(']')
            if (end > 0) {
                val h = host.substring(1, end)
                val rest = host.substring(end + 1).removePrefix(":")
                return h to (rest.toIntOrNull()?.takeIf { it in 1..65535 } ?: port)
            }
        }
        if (host.count { it == ':' } == 1) {
            val h = host.substringBefore(':')
            val p = host.substringAfter(':').toIntOrNull()
            if (p in 1..65535) return h to p
        }
        if (host.contains('/')) host = host.substringBefore('/')
        return host.trim('[', ']') to port
    }
}

class RemoteError(msg: String) : Exception(msg)

/** Result of a connection test; never throws so the UI can show actionable guidance. */
data class RemoteProbe(
    val reachable: Boolean,
    val authenticated: Boolean,
    val latencyMs: Long,
    val status: RemoteStatus? = null,
    val error: String = "",
    val hint: String = "",
)

data class RemoteStep(
    val id: String,
    val idx: Int,
    val title: String,
    val status: String,
    val result: String = "",
)

data class RemoteJob(
    val id: String,
    val prompt: String,
    val mode: String,
    val status: String,
    val progress: String = "",
    val result: String? = null,
    val error: String? = null,
    val outputTail: String = "",
    val planId: String? = null,
    val steps: List<RemoteStep> = emptyList(),
    val created: Long = 0,
    val finished: Long? = null,
)

data class RemoteEvent(val seq: Long, val type: String, val text: String, val ts: Long)
data class RemoteEvents(val events: List<RemoteEvent>, val next: Long, val done: Boolean)
data class RemotePlan(
    val id: String,
    val goal: String,
    val status: String,
    val createdAt: Long,
    val steps: List<RemoteStep> = emptyList(),
)
data class RemoteMedia(
    val id: String,
    val title: String,
    val size: Long,
    val sha256: String,
    val transferToken: String,
    val expires: Long,
)
data class RemoteChunk(val data: ByteArray, val eof: Boolean)

/** A skill advertised by the paired desktop (`skills` op). */
data class RemoteSkill(val name: String, val description: String = "")

/** Desktop identity and negotiated capabilities (new fields are optional for old servers). */
data class RemoteStatus(
    val name: String,
    val version: String,
    val character: String?,
    val busy: Int,
    val protocol: Int? = null,
    val features: Set<String> = emptySet(),
) {
    fun display(): String = "$name · Kairos $version" + (character?.let { " · $it" } ?: "") +
        (protocol?.let { " · protocol $it" } ?: "")
}

/** Talks to a paired PC. Calls are blocking; run them off the main thread. */
class RemoteClient(
    private val pairing: Pairing,
    private val http: OkHttpClient = OkHttpClient.Builder().connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(5, TimeUnit.MINUTES).build(),
    private val clock: () -> Long = { System.currentTimeMillis() / 1000 },
) {
    private val key = RemoteCrypto.deriveKey(pairing.key)
    private val kid = RemoteCrypto.keyId(key)
    private val base = "http://${if (':' in pairing.host && !pairing.host.startsWith("[")) "[${pairing.host}]" else pairing.host}:${pairing.port}"

    fun call(op: String, args: JsonObject = JsonObject(emptyMap())): JsonElement {
        val ts = clock()
        val plain = buildJsonObject {
            put("op", op)
            putJsonObject("args") {
                put("client_name", "KAIROS Android")
                args.forEach { (k, v) -> put(k, v) }
            }
        }.toString().toByteArray()
        val (nonce, ct) = RemoteCrypto.seal(key, plain, RemoteCrypto.reqAad(ts))
        val n = RemoteCrypto.b64e(nonce)
        val env = buildJsonObject { put("v", 1); put("kid", kid); put("ts", ts); put("n", n); put("c", RemoteCrypto.b64e(ct)) }
        val req = Request.Builder().url("$base/v1/rpc").post(env.toString().toRequestBody("application/json".toMediaType())).build()
        val r = try {
            http.newCall(req).execute()
        } catch (e: Exception) {
            throw transportError(e)
        }
        r.use {
            val body = r.body?.string().orEmpty()
            if (r.code != 200) {
                val msg = runCatching { Json.parseToJsonElement(body).jsonObject["error"]?.jsonPrimitive?.content }.getOrNull()
                throw RemoteError(when (r.code) {
                    401 -> if (msg?.contains("stale") == true)
                        "The PC rejected the request because the clocks differ. Enable automatic date & time on both devices."
                    else "PC rejected the request (${msg ?: "unauthorized"}). Pair again if the PC was re-paired."
                    403 -> "PC only accepts phones on the same local network (turn off the VPN/mobile data)."
                    404 -> "The PC does not expose the remote API at this address (HTTP 404). Check the port and that remote.enabled is true."
                    413 -> "The request was too large for the PC."
                    429 -> "Too many failed attempts; wait a minute."
                    else -> "PC error ${r.code}: ${msg ?: body.take(200)}"
                })
            }
            val o = Json.parseToJsonElement(body).jsonObject
            val out = try {
                RemoteCrypto.open(key, RemoteCrypto.b64d(o["n"]!!.jsonPrimitive.content), RemoteCrypto.b64d(o["c"]!!.jsonPrimitive.content), RemoteCrypto.respAad(n))
            } catch (e: Exception) { throw RemoteError("Response failed verification. Pair again if the PC was re-paired.") }
            val res = Json.parseToJsonElement(String(out)).jsonObject
            if (res["ok"]?.jsonPrimitive?.booleanOrNull != true) throw RemoteError(res["error"]?.jsonPrimitive?.contentOrNull ?: "PC error")
            return res["result"] ?: JsonNull
        }
    }

    /** Actionable text for transport failures, with the address already included. */
    private fun transportError(e: Exception): RemoteError {
        if (e is RemoteError) return e
        val where = "${pairing.host}:${pairing.port}"
        val text = when (e) {
            is UnknownHostException ->
                "Cannot resolve \"$where\". Use the PC's numeric LAN address; .local names are not always resolvable on Android."
            is ConnectException ->
                "The PC refused the connection at $where. Start KAIROS on the PC with remote.enabled=true, allow port ${pairing.port} in the firewall, and keep both devices on the same Wi-Fi."
            is SocketTimeoutException ->
                "Timed out reaching $where. Check Wi-Fi/AP isolation and the PC firewall."
            is SSLException ->
                "$where answered with TLS, but pairing links use plain HTTP. Paste the kairos://pair link again."
            is java.io.IOException ->
                "Network error reaching $where: ${e.message ?: e.javaClass.simpleName}"
            else -> e.message ?: e.toString()
        }
        val hint = if (pairing.host in setOf("localhost", "127.0.0.1", "::1")) {
            " This address is the phone itself; edit the PC address to the PC's LAN IP."
        } else ""
        return RemoteError(text + hint)
    }

    /** Proves reachability and authentication without throwing; used by the PC screen test. */
    fun probe(): RemoteProbe {
        val started = System.nanoTime()
        fun elapsed() = (System.nanoTime() - started) / 1_000_000
        val hello = try { hello() } catch (e: Exception) { null }
        if (hello == null) {
            return try {
                val s = status()
                RemoteProbe(true, true, elapsed(), s)
            } catch (e: Exception) {
                val msg = (e as? RemoteError)?.message ?: transportError(e).message.orEmpty()
                RemoteProbe(false, false, elapsed(), error = msg, hint = hintFor(msg))
            }
        }
        return try {
            val s = status()
            RemoteProbe(true, true, elapsed(), s)
        } catch (e: Exception) {
            val msg = (e as? RemoteError)?.message ?: transportError(e).message.orEmpty()
            RemoteProbe(true, false, elapsed(), hello, error = msg, hint = hintFor(msg))
        }
    }

    private fun hintFor(message: String): String = when {
        message.contains("clock", true) || message.contains("stale", true) ->
            "Turn on automatic date & time on the phone and the PC."
        message.contains("same local network", true) ->
            "Disable VPNs/mobile data and join the same Wi-Fi as the PC."
        message.contains("rejected", true) || message.contains("verification", true) ->
            "Run `python -m kairos.remote_api pair` again and scan/paste the new link."
        message.contains("refused", true) || message.contains("Timed out", true) ->
            "Start KAIROS with remote.enabled=true and allow the port in the PC firewall."
        message.contains("resolve", true) ->
            "Edit the PC address and use the numeric IP shown by ipconfig."
        else -> ""
    }

    private fun parseStatus(o: JsonObject): RemoteStatus {
        val protocol = when (val p = o["protocol"]) {
            is JsonObject -> p["max"]?.jsonPrimitive?.intOrNull ?: p["min"]?.jsonPrimitive?.intOrNull
            else -> p?.jsonPrimitive?.intOrNull
        }
        val features = (o["features"] as? JsonArray)
            ?.mapNotNull { it.jsonPrimitive.contentOrNull }?.toSet().orEmpty()
        return RemoteStatus(
            name = o["name"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            version = (o["version"] ?: o["appVersion"])?.jsonPrimitive?.contentOrNull.orEmpty(),
            character = o["character"]?.jsonPrimitive?.contentOrNull,
            busy = o["busy"]?.jsonPrimitive?.intOrNull ?: 0,
            protocol = protocol,
            features = features,
        )
    }

    fun status(): RemoteStatus = parseStatus(call("ping").jsonObject)

    /** Unauthenticated v2 discovery; older servers still answer this endpoint. */
    fun hello(): RemoteStatus {
        val req = Request.Builder().url("$base/v1/hello")
            .header("User-Agent", "KAIROS-Android")
            .get().build()
        val response = try {
            http.newCall(req).execute()
        } catch (e: Exception) {
            throw transportError(e)
        }
        response.use {
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) throw RemoteError(
                "PC hello failed: HTTP ${response.code}. Check the address and port.")
            return parseStatus(Json.parseToJsonElement(body).jsonObject)
        }
    }

    fun ping(): String = status().display()

    fun chat(prompt: String): String = call("chat", buildJsonObject { put("prompt", prompt) }).jsonPrimitive.content

    fun submit(prompt: String, mode: String? = null): String =
        call("submit", buildJsonObject { put("prompt", prompt); mode?.let { put("mode", it) } }).jsonObject["id"]!!.jsonPrimitive.content

    fun job(id: String): RemoteJob = parseJob(call("job", buildJsonObject { put("id", id) }).jsonObject)

    fun jobs(): List<RemoteJob> = call("jobs").jsonArray.map { parseJob(it.jsonObject) }

    fun kill(): String = call("kill", buildJsonObject { put("confirm", true) }).jsonPrimitive.content

    /** Best-effort cancellation; servers that do not implement it return an error. */
    fun cancel(id: String): String {
        val result = call("cancel", buildJsonObject { put("id", id) })
        return when (result) {
            is JsonPrimitive -> result.contentOrNull ?: result.toString()
            is JsonObject -> result["status"]?.jsonPrimitive?.contentOrNull ?: result.toString()
            else -> result.toString()
        }
    }

    /**
     * The desktop `plans` op lists rows as `[id, goal, status, created_at]` (from SQLite) and does
     * not include steps; other servers return plan objects. Both shapes are accepted here, and
     * callers fetch `plan(id)` when they need the steps.
     */
    fun plans(limit: Int = 20): List<RemotePlan> =
        call("plans", buildJsonObject { put("limit", limit.coerceIn(1, 200)) }).jsonArray
            .mapNotNull { el ->
                when (el) {
                    is JsonObject -> parsePlan(el)
                    is JsonArray -> parsePlanRow(el)
                    else -> null
                }
            }

    fun plan(id: String): RemotePlan =
        parsePlan(call("plan", buildJsonObject { put("id", id) }).jsonObject)

    fun planSubmit(goal: String, steps: List<String>, mode: String = "execute"): String =
        call("plan_submit", buildJsonObject {
            put("goal", goal)
            putJsonArray("steps") { steps.forEach { add(it) } }
            put("mode", mode)
        }).jsonObject["id"]?.jsonPrimitive?.contentOrNull
            ?: throw RemoteError("PC did not return a plan id.")

    fun jobEvents(id: String, after: Long = 0): RemoteEvents {
        val o = call("job_events", buildJsonObject {
            put("id", id)
            put("after", after)
        }).jsonObject
        val events = (o["events"] as? JsonArray)?.mapNotNull { el ->
            val e = el as? JsonObject ?: return@mapNotNull null
            RemoteEvent(
                seq = e["seq"]?.jsonPrimitive?.longOrNull ?: return@mapNotNull null,
                type = e["type"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                text = (e["text"] ?: e["message"])?.jsonPrimitive?.contentOrNull.orEmpty(),
                ts = e["ts"]?.jsonPrimitive?.longOrNull ?: 0,
            )
        }.orEmpty()
        return RemoteEvents(
            events = events,
            next = o["next"]?.jsonPrimitive?.longOrNull
                ?: events.lastOrNull()?.seq ?: after,
            done = o["done"]?.jsonPrimitive?.booleanOrNull == true,
        )
    }

    /**
     * Skills exposed by the paired desktop. Accepts a bare list or `{skills:[...]}`, and items as
     * strings or `{name, description}` objects. Desktop 0.23.0 does not implement this op yet, so
     * callers should feature-gate on the hello `features` list.
     */
    fun skills(): List<RemoteSkill> {
        val el = call("skills")
        val items = when (el) {
            is JsonArray -> el
            is JsonObject -> el["skills"] as? JsonArray ?: JsonArray(emptyList())
            else -> JsonArray(emptyList())
        }
        return items.mapNotNull { item ->
            when (item) {
                is JsonPrimitive -> item.contentOrNull?.takeIf { it.isNotBlank() }
                    ?.let { RemoteSkill(it, "") }
                is JsonObject -> {
                    val name = listOf("name", "id", "skill").firstNotNullOfOrNull { k ->
                        item[k]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() }
                    }
                    name?.let {
                        RemoteSkill(it, item["description"]?.jsonPrimitive?.contentOrNull.orEmpty())
                    }
                }
                else -> null
            }
        }
    }

    /** Runs a skill on the paired desktop and returns its textual result. */
    fun runSkill(name: String, args: Map<String, String> = emptyMap()): String {
        require(name.isNotBlank()) { "Skill name is required." }
        val res = call("skill_run", buildJsonObject {
            put("name", name)
            putJsonObject("args") { args.forEach { (k, v) -> put(k, v) } }
        })
        return when (res) {
            is JsonPrimitive -> res.contentOrNull ?: res.toString()
            is JsonObject -> listOf("result", "output", "text").firstNotNullOfOrNull { k ->
                res[k]?.jsonPrimitive?.contentOrNull
            } ?: res.toString()
            else -> res.toString()
        }
    }

    fun mediaDownload(url: String, format: String = "mp4"): RemoteMedia {        val o = call("media_download", buildJsonObject {
            put("url", url)
            put("format", format)
        }).jsonObject
        return RemoteMedia(
            id = o["id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            title = o["title"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            size = o["size"]?.jsonPrimitive?.longOrNull ?: 0,
            sha256 = o["sha256"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            transferToken = o["transfer_token"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            expires = o["expires"]?.jsonPrimitive?.longOrNull ?: 0,
        )
    }

    fun fileChunk(token: String, offset: Long, length: Int): RemoteChunk {
        require(token.isNotBlank()) { "A transfer token is required." }
        require(offset >= 0) { "Invalid transfer offset." }
        require(length in 1..256 * 1024) { "File chunks must be between 1 byte and 256 KiB." }
        val o = call("file_chunk", buildJsonObject {
            put("token", token)
            put("offset", offset)
            put("length", length)
        }).jsonObject
        val encoded = o["data"]?.jsonPrimitive?.contentOrNull
            ?: o["chunk"]?.jsonPrimitive?.contentOrNull
            ?: throw RemoteError("PC returned no chunk data.")
        val bytes = runCatching { Base64.getDecoder().decode(encoded) }
            .getOrElse { Base64.getUrlDecoder().decode(encoded.trimEnd('=')) }
        return RemoteChunk(bytes, o["eof"]?.jsonPrimitive?.booleanOrNull == true)
    }

    /**
     * Submit and poll until the job finishes (or [timeoutMs]). v2 servers are polled through
     * job_events; v1 servers keep the original job endpoint. Event polling is additive and falls
     * back to job polling if the feature is not actually implemented.
     */
    fun runJob(prompt: String, mode: String? = null, timeoutMs: Long = 10 * 60_000, pollMs: Long = 1000,
               onSubmitted: (String) -> Unit = {}, onUpdate: (RemoteJob) -> Unit = {},
               onEvent: ((RemoteEvent) -> Unit)? = null): RemoteJob {
        val id = submit(prompt, mode)
        onSubmitted(id)
        val end = System.currentTimeMillis() + timeoutMs
        val features = runCatching { status().features }.getOrDefault(emptySet())
        if ("job_events" in features) {
            runCatching {
                var after = 0L
                while (true) {
                    val page = jobEvents(id, after)
                    page.events.forEach { event ->
                        if (event.seq > after) {
                            after = event.seq
                            onEvent?.invoke(event)
                        }
                    }
                    if (page.done) {
                        val j = job(id); onUpdate(j)
                        if (j.status in TERMINAL_JOB_STATES) return j
                    }
                    if (System.currentTimeMillis() > end) throw RemoteError("Timed out waiting for job $id")
                    Thread.sleep(pollMs)
                }
                @Suppress("UNREACHABLE_CODE")
                error("unreachable")
            }.onFailure { error ->
                // A server that advertises but does not implement job_events is still usable through
                // the v1 job endpoint. Connection/authentication errors are handled by submit().
                if (error is RemoteError && error.message?.contains("Timed out") == true) throw error
            }
        }
        while (true) {
            val j = job(id); onUpdate(j)
            if (j.status in TERMINAL_JOB_STATES) return j
            if (System.currentTimeMillis() > end) throw RemoteError("Timed out waiting for job $id")
            Thread.sleep(pollMs)
        }
    }

    private fun parseStep(o: JsonObject) = RemoteStep(
        id = o["id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
        idx = o["idx"]?.jsonPrimitive?.intOrNull ?: 0,
        title = o["title"]?.jsonPrimitive?.contentOrNull.orEmpty(),
        status = o["status"]?.jsonPrimitive?.contentOrNull.orEmpty(),
        result = o["result"]?.jsonPrimitive?.contentOrNull.orEmpty(),
    )

    private fun parseJob(o: JsonObject): RemoteJob {
        val steps = (o["steps"] as? JsonArray)?.mapNotNull { (it as? JsonObject)?.let(::parseStep) }.orEmpty()
        return RemoteJob(
            id = o["id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            prompt = o["prompt"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            mode = o["mode"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            status = o["status"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            progress = o["progress"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            result = o["result"]?.jsonPrimitive?.contentOrNull,
            error = o["error"]?.jsonPrimitive?.contentOrNull,
            outputTail = o["output_tail"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            planId = (o["plan_id"] ?: o["planId"])?.jsonPrimitive?.contentOrNull,
            steps = steps,
            created = o["created"]?.jsonPrimitive?.longOrNull ?: 0,
            finished = o["finished"]?.jsonPrimitive?.longOrNull,
        )
    }

    private fun parsePlan(o: JsonObject): RemotePlan {
        val steps = (o["steps"] as? JsonArray)?.mapNotNull { (it as? JsonObject)?.let(::parseStep) }.orEmpty()
        return RemotePlan(
            id = o["id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            goal = o["goal"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            status = o["status"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            createdAt = listOf("created_at", "created", "ts", "createdAt").firstNotNullOfOrNull { k ->
                o[k]?.jsonPrimitive?.contentOrNull?.let(::parseTime)?.takeIf { it > 0 }
            } ?: 0,
            steps = steps,
        )
    }

    /** Desktop PlannerStore rows: `[id, goal, status, created_at]`. */
    private fun parsePlanRow(a: JsonArray): RemotePlan? {
        if (a.size < 3) return null
        fun cell(i: Int) = (a.getOrNull(i) as? JsonPrimitive)?.contentOrNull.orEmpty()
        val id = cell(0)
        return RemotePlan(
            id = id,
            goal = cell(1),
            status = cell(2),
            createdAt = parseTime(cell(3)),
            steps = emptyList(),
        )
    }

    /** Epoch seconds/millis as text, or an ISO-8601 timestamp; 0 when unknown. */
    private fun parseTime(value: String): Long {
        if (value.isBlank()) return 0
        value.toLongOrNull()?.let { return it }
        return runCatching { java.time.Instant.parse(value).toEpochMilli() }.getOrDefault(0)
    }

    companion object {
        val TERMINAL_JOB_STATES = setOf("done", "error", "cancelled", "canceled")
    }
}
