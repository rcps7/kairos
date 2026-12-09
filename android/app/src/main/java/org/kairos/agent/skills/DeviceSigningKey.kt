// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — the device's skill-signing key, kept encrypted in the Android Keystore
// (via SecureStore) so locally authored skills keep a stable, verifiable publisher identity.
package org.kairos.agent.skills

import org.kairos.agent.data.SecureStore
import java.security.KeyFactory
import java.security.KeyPair
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

class DeviceSigningKey(private val secrets: SecureStore) : SigningKeyProvider {
    @Synchronized
    override fun keyPair(): KeyPair {
        val stored = secrets.get(KEY)
        if (!stored.isNullOrBlank()) {
            runCatching {
                val (priv, pub) = stored.split('\n', limit = 2)
                val decoder = Base64.getDecoder()
                KeyPair(
                    KeyFactory.getInstance("EC")
                        .generatePublic(X509EncodedKeySpec(decoder.decode(pub))),
                    KeyFactory.getInstance("EC")
                        .generatePrivate(PKCS8EncodedKeySpec(decoder.decode(priv))),
                )
            }.getOrNull()?.let { return it }
        }
        val pair = SkillCrypto.generateKeyPair()
        val encoder = Base64.getEncoder()
        secrets.put(KEY, encoder.encodeToString(pair.private.encoded) + "\n" +
            encoder.encodeToString(pair.public.encoded))
        return pair
    }

    private companion object { const val KEY = "skill_signing_key_v1" }
}
