// SPDX-License-Identifier: GPL-3.0-or-later
// Signed skill manifests: signature round-trip, tamper detection, publisher trust and revocation.
package org.kairos.agent

import kotlinx.coroutines.test.runTest
import org.junit.Assert.*
import org.junit.Test
import org.kairos.agent.skills.*
import java.io.File
import java.nio.file.Files

class SkillSigningTest {
    private val source = """
        // name: hello
        // description: test skill
        function run(kairos, args) { return "echo:" + (args.who || "nobody"); }
    """.trimIndent()

    private fun host() = FakeSkillHost()

    private class Env(val dir: File, val manager: SkillManager,
                      val trust: SkillTrustService, val store: SkillTrustStore)

    private fun env(pair: java.security.KeyPair = SkillCrypto.generateKeyPair()): Env {
        val dir = Files.createTempDirectory("signed-skills").toFile()
        val store = SkillTrustStore(File(dir, "trust.json"), clock = { 1_000L })
        val trust = SkillTrustService(store, StaticSigningKey(pair), deviceLabel = "Test device")
        val manager = SkillManager(dir, SkillSandbox(host()), trust)
        return Env(dir, manager, trust, store)
    }

    @Test fun localSaveSignsAndVerifies() {
        val e = env()
        e.manager.saveSource("hello", source)
        assertTrue(File(e.dir, "hello.manifest.json").isFile)
        val info = e.manager.listSkills().single()
        assertEquals(SkillTrustState.VERIFIED, info.trust.state)
        assertEquals("Test device", info.trust.label)
        assertTrue(info.trust.runnable)
        assertEquals(1, e.trust.keys().size)
        assertEquals(e.trust.deviceKeyId(), e.trust.keys().single().keyId)
    }

    @Test fun signedSkillRuns() = runTest {
        val e = env()
        e.manager.saveSource("hello", source)
        assertEquals("echo:ada", e.manager.runSkill("hello", mapOf("who" to "ada")))
    }

    @Test fun editingOutsideTheAppIsTampering() = runTest {
        val e = env()
        e.manager.saveSource("hello", source)
        File(e.dir, "hello.js").writeText(source.replace("echo:", "HACKED:"))
        assertEquals(SkillTrustState.TAMPERED, e.manager.listSkills().single().trust.state)
        val err = runCatching { e.manager.runSkill("hello") }.exceptionOrNull()
        assertTrue("hash mismatch expected: ${err?.message}", err is SkillError)
        assertTrue(err!!.message!!.contains("hash mismatch"))
    }

    @Test fun reSigningAcceptsTheCurrentSource() = runTest {
        val e = env()
        e.manager.saveSource("hello", source)
        val edited = source.replace("echo:", "new:")
        File(e.dir, "hello.js").writeText(edited)
        e.manager.saveSource("hello", edited)
        assertEquals(SkillTrustState.VERIFIED, e.manager.listSkills().single().trust.state)
        assertEquals("new:bob", e.manager.runSkill("hello", mapOf("who" to "bob")))
    }

    @Test fun revokedPublisherIsBlocked() = runTest {
        val e = env()
        e.manager.saveSource("hello", source)
        val keyId = e.trust.deviceKeyId()
        assertTrue(e.trust.revoke(keyId))
        assertEquals(SkillTrustState.REVOKED, e.manager.listSkills().single().trust.state)
        val err = runCatching { e.manager.runSkill("hello") }.exceptionOrNull()
        assertTrue(err is SkillError && err.message!!.contains("revoked"))
        assertTrue(e.trust.restore(keyId))
        assertEquals(SkillTrustState.VERIFIED, e.manager.listSkills().single().trust.state)
    }

    @Test fun foreignPublisherStartsUntrustedUntilTrusted() = runTest {
        val e = env()
        // A different publisher signs the skill and writes both files.
        val other = SkillCrypto.generateKeyPair()
        val src = source
        val publicB64 = SkillCrypto.publicKeyBase64(other.public)
        val keyId = SkillCrypto.keyId(other.public)
        val manifest = SkillManifest(
            name = "hello", description = "from elsewhere", author = "Other",
            sha256 = SkillCrypto.sha256Hex(src), keyId = keyId, publicKey = publicB64,
        ).let {
            it.copy(signature = SkillCrypto.sign(other.private,
                SkillCrypto.canonical(it.name, it.description, it.version, it.author, it.api,
                    it.sha256, it.keyId, it.publicKey)))
        }
        File(e.dir, "hello.js").writeText(src)
        SkillManifestStore(e.dir).write(manifest)

        val before = e.manager.listSkills().single().trust
        assertEquals(SkillTrustState.UNTRUSTED, before.state)
        assertTrue(before.detail.contains("not trusted"))
        assertTrue(runCatching { e.manager.runSkill("hello") }.exceptionOrNull() is SkillError)

        assertNotNull(e.trust.trust(manifest, "Team"))
        assertEquals(SkillTrustState.VERIFIED, e.manager.listSkills().single().trust.state)
        assertEquals("echo:sam", e.manager.runSkill("hello", mapOf("who" to "sam")))
    }

    @Test fun wrongSignatureIsInvalid() = runTest {
        val e = env()
        e.manager.saveSource("hello", source)
        val mf = e.manager.readManifest("hello")!!
        SkillManifestStore(e.dir).write(mf.copy(signature = mf.signature.dropLast(8) + "AAAAAAA="))
        assertEquals(SkillTrustState.INVALID, e.manager.listSkills().single().trust.state)
    }

    @Test fun unsignedLegacySkillStillRuns() = runTest {
        val e = env()
        File(e.dir, "hello.js").writeText(source)
        val info = e.manager.listSkills().single()
        assertEquals(SkillTrustState.UNSIGNED, info.trust.state)
        assertEquals("echo:legacy", e.manager.runSkill("hello", mapOf("who" to "legacy")))
    }

    @Test fun deleteRemovesSourceAndManifest() {
        val e = env()
        e.manager.saveSource("hello", source)
        assertTrue(File(e.dir, "hello.manifest.json").isFile)
        assertTrue(e.manager.deleteSkill("hello"))
        assertFalse(File(e.dir, "hello.js").exists())
        assertFalse(File(e.dir, "hello.manifest.json").exists())
    }

    @Test fun trustStorePersistsAndFingerprints() {
        val dir = Files.createTempDirectory("trust").toFile()
        val file = File(dir, "keys.json")
        val pair = SkillCrypto.generateKeyPair()
        val keyId = SkillCrypto.keyId(pair.public)
        SkillTrustStore(file, clock = { 5L }).trust(keyId, "Team", SkillCrypto.publicKeyBase64(pair.public))
        val reopened = SkillTrustStore(file)
        assertEquals("Team", reopened.keyFor(keyId)?.label)
        assertFalse(reopened.keyFor(keyId)!!.revoked)
        assertTrue(SkillTrustService(reopened, StaticSigningKey(pair)).fingerprint(keyId).contains(":"))
    }
}
