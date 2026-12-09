// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — signed skill manifests: canonical payloads, ECDSA P-256 signatures and
// publisher fingerprints. Pure JVM, so the whole trust chain is unit-testable.
package org.kairos.agent.skills

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.security.KeyFactory
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.PublicKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

@Serializable
data class SkillManifest(
    val schema: Int = 1,
    val name: String,
    val description: String = "",
    val version: String = "1.0.0",
    val author: String = "",
    /** Host methods the skill is declared to use; informational, the host still enforces caps. */
    val api: List<String> = emptyList(),
    val sha256: String,
    val keyId: String,
    /** Base64 X.509 public key of the publisher; [keyId] must be its SHA-256. */
    val publicKey: String,
    val signature: String = "",
)

enum class SkillTrustState { VERIFIED, UNSIGNED, UNTRUSTED, REVOKED, TAMPERED, INVALID }

data class SkillTrust(
    val state: SkillTrustState = SkillTrustState.UNSIGNED,
    val keyId: String = "",
    val label: String = "",
    val detail: String = "",
) {
    val runnable: Boolean get() = state == SkillTrustState.VERIFIED || state == SkillTrustState.UNSIGNED
    val shortFingerprint: String
        get() = if (keyId.length <= 16) keyId else keyId.chunked(4).take(4).joinToString(":")
}

/** A source of the device signing key (Android Keystore-backed store in the app, static in tests). */
interface SigningKeyProvider {
    fun keyPair(): KeyPair
}

class StaticSigningKey(private val pair: KeyPair) : SigningKeyProvider {
    override fun keyPair(): KeyPair = pair
}

object SkillCrypto {
    private const val ALGORITHM = "SHA256withECDSA"
    val json = Json { ignoreUnknownKeys = true; prettyPrint = true }

    fun generateKeyPair(): KeyPair {
        val g = KeyPairGenerator.getInstance("EC")
        g.initialize(ECGenParameterSpec("secp256r1"))
        return g.generateKeyPair()
    }

    fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    fun sha256Hex(text: String): String = sha256Hex(text.toByteArray(Charsets.UTF_8))

    fun publicKeyBase64(key: PublicKey): String =
        Base64.getEncoder().encodeToString(key.encoded)

    fun decodePublicKey(base64: String): PublicKey =
        KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(Base64.getDecoder().decode(base64)))

    /** Fingerprint of the publisher key: SHA-256 of the X.509 encoding, hex. */
    fun keyId(publicKey: PublicKey): String = sha256Hex(publicKey.encoded)

    /**
     * Stable bytes that the signature covers. Deliberately a line-oriented string rather than
     * JSON so field order can never drift between implementations.
     */
    fun canonical(
        name: String, description: String, version: String, author: String,
        api: List<String>, sha256: String, keyId: String, publicKey: String,
    ): ByteArray = buildString {
        append("kairos-skill-v1\n")
        append(name).append('\n')
        append(description).append('\n')
        append(version).append('\n')
        append(author).append('\n')
        append(api.joinToString(",")).append('\n')
        append(sha256).append('\n')
        append(keyId).append('\n')
        append(publicKey).append('\n')
    }.toByteArray(Charsets.UTF_8)

    fun sign(privateKey: PrivateKey, payload: ByteArray): String {
        val s = Signature.getInstance(ALGORITHM)
        s.initSign(privateKey)
        s.update(payload)
        return Base64.getEncoder().encodeToString(s.sign())
    }

    fun verify(publicKey: PublicKey, payload: ByteArray, signatureBase64: String): Boolean =
        runCatching {
            val s = Signature.getInstance(ALGORITHM)
            s.initVerify(publicKey)
            s.update(payload)
            s.verify(Base64.getDecoder().decode(signatureBase64))
        }.getOrDefault(false)

    fun verify(manifest: SkillManifest, publicKey: PublicKey): Boolean = verify(
        publicKey,
        canonical(manifest.name, manifest.description, manifest.version, manifest.author,
            manifest.api, manifest.sha256, manifest.keyId, manifest.publicKey),
        manifest.signature,
    )
}

/** `files/skills/<name>.manifest.json`; kept next to the source and removed with it. */
class SkillManifestStore(private val dir: File) {
    fun file(name: String): File = File(dir, "$name.manifest.json")

    fun read(name: String): SkillManifest? = runCatching {
        val f = file(name)
        if (f.isFile && f.length() <= MAX_MANIFEST_BYTES) {
            SkillCrypto.json.decodeFromString<SkillManifest>(f.readText())
        } else null
    }.getOrNull()

    fun write(manifest: SkillManifest) {
        val f = file(manifest.name)
        f.parentFile?.mkdirs()
        f.writeText(SkillCrypto.json.encodeToString(SkillManifest.serializer(), manifest))
    }

    fun delete(name: String) { file(name).delete() }

    private companion object { const val MAX_MANIFEST_BYTES = 64L * 1024 }
}
