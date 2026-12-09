// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — publisher trust for signed skills: a local key store with revocation.
//
// Trust is explicit: a publisher key is trusted only after the user confirms its fingerprint, or
// automatically for the key this device uses to sign locally edited/generated skills. Revoking a
// key blocks every skill signed by it, even if the signature itself is valid.
package org.kairos.agent.skills

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.security.KeyPair

private const val MAX_BYTES = 4L * 1024 * 1024

@Serializable
data class TrustedKey(
    val keyId: String,
    val label: String,
    val publicKey: String,
    val trustedAt: Long,
    val revokedAt: Long? = null,
) {
    val revoked: Boolean get() = revokedAt != null
}

class SkillTrustStore(
    private val file: File,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val json = Json { ignoreUnknownKeys = true; prettyPrint = true }

    @Synchronized
    fun keys(): List<TrustedKey> = load().sortedBy { it.trustedAt }

    @Synchronized
    fun keyFor(keyId: String): TrustedKey? = load().firstOrNull { it.keyId == keyId }

    @Synchronized
    fun trust(keyId: String, label: String, publicKey: String): TrustedKey {
        val existing = load().filterNot { it.keyId == keyId }
        val item = TrustedKey(keyId, label.trim().ifEmpty { "Publisher" }, publicKey, clock())
        write(existing + item)
        return item
    }

    @Synchronized
    fun revoke(keyId: String): Boolean {
        val all = load()
        if (all.none { it.keyId == keyId }) return false
        write(all.map { if (it.keyId == keyId) it.copy(revokedAt = clock()) else it })
        return true
    }

    /** Re-trusts a revoked key (explicit user action); keeps its label. */
    @Synchronized
    fun restore(keyId: String): Boolean {
        val all = load()
        val hit = all.firstOrNull { it.keyId == keyId } ?: return false
        write(all.map { if (it.keyId == keyId) hit.copy(trustedAt = clock(), revokedAt = null) else it })
        return true
    }

    private fun load(): List<TrustedKey> = runCatching {
        if (file.exists() && file.length() <= MAX_BYTES) {
            json.decodeFromString<List<TrustedKey>>(file.readText())
        } else emptyList()
    }.getOrDefault(emptyList())

    private fun write(keys: List<TrustedKey>) {
        runCatching {
            file.parentFile?.mkdirs()
            val temp = File(file.parentFile, "${file.name}.tmp")
            temp.writeText(json.encodeToString(kotlinx.serialization.builtins.ListSerializer(TrustedKey.serializer()), keys))
            if (!temp.renameTo(file)) {
                temp.copyTo(file, overwrite = true)
                temp.delete()
            }
        }
    }
}

/**
 * Signs locally saved skills with the device key and verifies every skill before it runs.
 * A skill whose source no longer matches its manifest is refused even if the signature is valid.
 */
class SkillTrustService(
    private val store: SkillTrustStore,
    private val signingKey: SigningKeyProvider,
    private val deviceLabel: String = "This device",
) {
    private val device: KeyPair by lazy { signingKey.keyPair() }

    fun deviceKeyId(): String = SkillCrypto.keyId(device.public)

    /** Creates a manifest signed by this device; the device key is trusted on first use. */
    fun signLocal(name: String, description: String, source: String): SkillManifest {
        val publicKey = device.public
        val keyId = SkillCrypto.keyId(publicKey)
        val publicB64 = SkillCrypto.publicKeyBase64(publicKey)
        if (store.keyFor(keyId) == null) store.trust(keyId, deviceLabel, publicB64)
        val manifest = SkillManifest(
            schema = 1,
            name = name,
            description = description.take(300),
            version = "1.0.0",
            author = deviceLabel,
            api = ALLOWED_METHODS.sorted(),
            sha256 = SkillCrypto.sha256Hex(source),
            keyId = keyId,
            publicKey = publicB64,
        )
        return manifest.copy(
            signature = SkillCrypto.sign(device.private,
                SkillCrypto.canonical(manifest.name, manifest.description, manifest.version,
                    manifest.author, manifest.api, manifest.sha256, manifest.keyId,
                    manifest.publicKey)),
        )
    }

    fun verify(name: String, source: String, manifest: SkillManifest?): SkillTrust {
        if (manifest == null) return SkillTrust(
            SkillTrustState.UNSIGNED, detail = "No manifest; this skill is not signed.")
        if (manifest.schema != 1) return SkillTrust(
            SkillTrustState.INVALID, keyId = manifest.keyId, detail = "Unsupported manifest schema.")
        if (manifest.name != name) return SkillTrust(
            SkillTrustState.TAMPERED, keyId = manifest.keyId, detail = "Manifest name does not match.")
        if (SkillCrypto.sha256Hex(source) != manifest.sha256) return SkillTrust(
            SkillTrustState.TAMPERED, keyId = manifest.keyId,
            detail = "Source changed after signing (hash mismatch).")
        val publicKey = runCatching { SkillCrypto.decodePublicKey(manifest.publicKey) }.getOrNull()
            ?: return SkillTrust(
                SkillTrustState.INVALID, keyId = manifest.keyId, detail = "Unreadable publisher key.")
        if (SkillCrypto.keyId(publicKey) != manifest.keyId) return SkillTrust(
            SkillTrustState.INVALID, keyId = manifest.keyId,
            detail = "Publisher key does not match the manifest key id.")
        val trusted = store.keyFor(manifest.keyId) ?: return SkillTrust(
            SkillTrustState.UNTRUSTED, keyId = manifest.keyId,
            detail = "Publisher key ${fingerprint(manifest.keyId)} is not trusted.")
        if (trusted.revoked) return SkillTrust(
            SkillTrustState.REVOKED, keyId = manifest.keyId, label = trusted.label,
            detail = "Publisher key ${fingerprint(manifest.keyId)} was revoked.")
        if (!SkillCrypto.verify(manifest, publicKey)) return SkillTrust(
            SkillTrustState.INVALID, keyId = manifest.keyId, label = trusted.label,
            detail = "Manifest signature is invalid.")
        return SkillTrust(SkillTrustState.VERIFIED, manifest.keyId, trusted.label,
            "Signed by ${trusted.label}.")
    }

    fun keys(): List<TrustedKey> = store.keys()

    fun keyFor(keyId: String): TrustedKey? = store.keyFor(keyId)

    fun trust(manifest: SkillManifest, label: String = ""): TrustedKey? {
        if (manifest.keyId.isBlank() || manifest.publicKey.isBlank()) return null
        return store.trust(manifest.keyId, label.ifBlank { "Publisher ${fingerprint(manifest.keyId)}" },
            manifest.publicKey)
    }

    fun revoke(keyId: String): Boolean = store.revoke(keyId)

    fun restore(keyId: String): Boolean = store.restore(keyId)

    fun fingerprint(keyId: String): String =
        if (keyId.length <= 16) keyId else keyId.chunked(4).take(4).joinToString(":")
}
