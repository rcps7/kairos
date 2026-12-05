// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — full flavour self-updater. Downloads the signed GitHub release, verifies
// the SHA-256 and the signing certificate, then hands the APK to the system package installer.
package org.kairos.agent.update

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.Signature
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

class FullUpdater(private val context: Context) : AppUpdater {
    private val http = OkHttpClient.Builder()
        .connectTimeout(30, TimeUnit.SECONDS)
        .readTimeout(180, TimeUnit.SECONDS)
        .build()

    override val available: Boolean = true

    override suspend fun check(currentVersionName: String): UpdateInfo? = withContext(Dispatchers.IO) {
        val raw = request(RELEASES_API)
        UpdateReleaseParser.latest(raw, currentVersionName)
    }

    override suspend fun download(info: UpdateInfo, onProgress: (Float) -> Unit): File =
        withContext(Dispatchers.IO) {
            cleanup()
            val dir = File(File(context.cacheDir, "updates"), safeTag(info.tag)).apply { mkdirs() }
            val target = File(dir, APK_NAME)
            val tmp = File(dir, "download.tmp")
            try {
                val sums = request(info.checksumsUrl)
                val expected = UpdateChecksum.expectedFor(sums, APK_NAME)
                    ?: throw IllegalStateException("The release checksum file does not list $APK_NAME.")
                val digest = MessageDigest.getInstance("SHA-256")
                http.newCall(Request.Builder().url(info.apkUrl)
                    .header("User-Agent", USER_AGENT).get().build()).execute().use { response ->
                    if (!response.isSuccessful) throw IllegalStateException("Update download failed: HTTP ${response.code}")
                    val body = response.body ?: throw IllegalStateException("Update download returned an empty body.")
                    if (body.contentLength() > MAX_APK_BYTES) throw IllegalStateException("Update is unexpectedly large.")
                    val total = body.contentLength()
                    var read = 0L
                    FileOutputStream(tmp).use { out ->
                        body.byteStream().use { input ->
                            val buffer = ByteArray(64 * 1024)
                            while (true) {
                                val n = input.read(buffer)
                                if (n < 0) break
                                out.write(buffer, 0, n)
                                digest.update(buffer, 0, n)
                                read += n
                                if (total > 0) onProgress((read.toFloat() / total).coerceIn(0f, 1f))
                            }
                        }
                    }
                    if (read == 0L) throw IllegalStateException("The downloaded update is empty.")
                }
                val actual = digest.digest().joinToString("") { "%02x".format(it) }
                if (!actual.equals(expected, ignoreCase = true)) {
                    throw IllegalStateException("Update checksum mismatch; the download was rejected.")
                }
                verifyPackage(tmp, info)
                if (!tmp.renameTo(target)) {
                    tmp.copyTo(target, overwrite = true)
                    tmp.delete()
                }
                onProgress(1f)
                target
            } catch (e: Exception) {
                tmp.delete()
                target.delete()
                dir.delete()
                throw e
            }
        }

    private fun verifyPackage(apk: File, info: UpdateInfo) {
        val pm = context.packageManager
        val installed = pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
        val archive = pm.getPackageArchiveInfo(
            apk.absolutePath,
            PackageManager.GET_SIGNING_CERTIFICATES,
        ) ?: throw IllegalStateException("The downloaded file is not a valid APK.")
        if (archive.packageName != context.packageName) {
            throw IllegalStateException("The update is for a different app package.")
        }
        if (archive.longVersionCode <= installed.longVersionCode) {
            throw IllegalStateException("The downloaded APK is not newer than the installed app.")
        }
        if (info.versionName.isNotBlank() && archive.versionName != info.versionName) {
            throw IllegalStateException("The APK version does not match the release tag.")
        }
        val installedSigners = signerHashes(installed)
        val candidateSigners = signerHashes(archive)
        if (installedSigners.isEmpty() || candidateSigners.isEmpty() ||
            !installedSigners.containsAll(candidateSigners)
        ) {
            throw IllegalStateException(
                "The update is not signed with the installed app's certificate. " +
                    "Install it manually only if you trust the source; app data cannot be preserved otherwise."
            )
        }
    }

    private fun signerHashes(info: android.content.pm.PackageInfo): Set<String> {
        val signatures: Array<Signature> = info.signingInfo?.apkContentsSigners ?: return emptySet()
        return signatures.mapTo(mutableSetOf()) { signature ->
            MessageDigest.getInstance("SHA-256").digest(signature.toByteArray())
                .joinToString("") { "%02x".format(it) }
        }
    }

    override fun install(apk: File) {
        require(apk.isFile) { "The update file is missing." }
        val uri = FileProvider.getUriForFile(context, context.packageName + ".files", apk)
        val intent = Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(intent)
    }

    /** Remove previously downloaded update packages. App data, media and secrets are untouched. */
    override fun cleanup() {
        val root = File(context.cacheDir, "updates")
        if (root.exists()) root.deleteRecursively()
    }

    private fun request(url: String): String {
        http.newCall(Request.Builder().url(url)
            .header("Accept", "application/vnd.github+json")
            .header("User-Agent", USER_AGENT)
            .get().build()).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw IllegalStateException("GitHub returned HTTP ${response.code}. Try again later.")
            }
            return text
        }
    }

    private fun safeTag(tag: String): String {
        val safe = tag.replace(Regex("[^A-Za-z0-9._-]"), "_").take(80)
        return safe.ifBlank { "latest" }
    }

    private companion object {
        const val RELEASES_API = "https://api.github.com/repos/rcps7/kairos/releases?per_page=100"
        const val APK_NAME = "app-full-release.apk"
        const val USER_AGENT = "KAIROS-Android-Updater"
        const val MAX_APK_BYTES = 512L * 1024 * 1024
    }
}

object UpdateEngines {
    fun create(context: Context): AppUpdater = FullUpdater(context.applicationContext)
}
