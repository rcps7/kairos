// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Shared updater contract and pure release/version parsing.
package org.kairos.agent.update

import android.content.Context
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File

data class UpdateInfo(
    val tag: String,
    val versionName: String,
    val notes: String,
    val apkUrl: String,
    val checksumsUrl: String,
    val size: Long,
    val releaseUrl: String,
)

/** Flavour-specific updater: full can install; fdroid is a no-op and never self-updates. */
interface AppUpdater {
    val available: Boolean
    suspend fun check(currentVersionName: String): UpdateInfo?
    suspend fun download(info: UpdateInfo, onProgress: (Float) -> Unit): File
    fun install(apk: File)
    /** Remove cached update packages; never touches app data, media or secrets. */
    fun cleanup()
}

data class ParsedVersion(val base: List<Int>, val androidBuild: Int) : Comparable<ParsedVersion> {
    override fun compareTo(other: ParsedVersion): Int {
        for (i in 0 until maxOf(base.size, other.base.size)) {
            val a = base.getOrElse(i) { 0 }
            val b = other.base.getOrElse(i) { 0 }
            if (a != b) return a.compareTo(b)
        }
        return androidBuild.compareTo(other.androidBuild)
    }
}

object UpdateVersion {
    private val VERSION = Regex("^v?(\\d+)\\.(\\d+)\\.(\\d+)-android\\.(\\d+)$")

    fun parse(value: String?): ParsedVersion? {
        val m = VERSION.find((value ?: "").trim()) ?: return null
        return ParsedVersion(
            base = listOf(m.groupValues[1].toInt(), m.groupValues[2].toInt(), m.groupValues[3].toInt()),
            androidBuild = m.groupValues[4].toInt(),
        )
    }
}

object UpdateChecksum {
    private val LINE = Regex("^([0-9a-fA-F]{64})\\s+\\*?(.+?)\\s*$")

    /** Parse `sha256sum` output and return the hash for an exact asset file name. */
    fun expectedFor(sums: String, fileName: String): String? = sums.lineSequence()
        .mapNotNull { LINE.find(it.trim()) }
        .firstOrNull { it.groupValues[2] == fileName }
        ?.groupValues?.get(1)?.lowercase()
}

@Serializable
internal data class GhAsset(
    val name: String = "",
    val browser_download_url: String = "",
    val size: Long = 0,
)

@Serializable
internal data class GhRelease(
    val tag_name: String = "",
    val body: String? = null,
    val draft: Boolean = false,
    val prerelease: Boolean = false,
    val html_url: String = "",
    val assets: List<GhAsset> = emptyList(),
)

object UpdateReleaseParser {
    private const val APK_ASSET = "app-full-release.apk"
    private const val SUMS_ASSET = "SHA256SUMS.txt"
    private val json = Json { ignoreUnknownKeys = true }

    /** Choose the highest stable `v*-android.*` release that has both expected assets. */
    fun latest(rawJson: String, currentVersionName: String): UpdateInfo? {
        val current = UpdateVersion.parse(currentVersionName) ?: return null
        val releases = runCatching { json.decodeFromString<List<GhRelease>>(rawJson) }.getOrNull()
            ?: return null
        return releases.asSequence()
            .filter { !it.draft && !it.prerelease }
            .mapNotNull { release ->
                val version = UpdateVersion.parse(release.tag_name) ?: return@mapNotNull null
                if (version <= current) return@mapNotNull null
                val apk = release.assets.firstOrNull { it.name == APK_ASSET } ?: return@mapNotNull null
                val sums = release.assets.firstOrNull { it.name == SUMS_ASSET } ?: return@mapNotNull null
                if (apk.browser_download_url.isBlank() || sums.browser_download_url.isBlank()) return@mapNotNull null
                version to UpdateInfo(
                    tag = release.tag_name,
                    versionName = release.tag_name.removePrefix("v"),
                    notes = release.body.orEmpty().take(6000),
                    apkUrl = apk.browser_download_url,
                    checksumsUrl = sums.browser_download_url,
                    size = apk.size,
                    releaseUrl = release.html_url,
                )
            }
            .maxByOrNull { it.first }
            ?.second
    }
}

/** Helper for the shared UI. */
fun currentVersion(context: Context): String =
    runCatching { context.packageManager.getPackageInfo(context.packageName, 0).versionName }
        .getOrNull().orEmpty().ifBlank { "unknown" }
