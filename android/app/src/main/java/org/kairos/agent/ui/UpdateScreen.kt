// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Full-flavour signed GitHub update flow; fdroid never self-updates.
package org.kairos.agent.ui

import android.content.pm.ApplicationInfo
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.kairos.agent.update.UpdateEngines
import org.kairos.agent.update.UpdateInfo
import org.kairos.agent.update.currentVersion
import java.io.File
import java.util.Locale

@Composable
fun UpdateScreen() {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val updater = remember { UpdateEngines.create(ctx.applicationContext) }
    val installedVersion = remember { currentVersion(ctx) }
    val debugBuild = (ctx.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0
    var checking by remember { mutableStateOf(false) }
    var downloading by remember { mutableStateOf(false) }
    var progress by remember { mutableFloatStateOf(0f) }
    var info by remember { mutableStateOf<UpdateInfo?>(null) }
    var apk by remember { mutableStateOf<File?>(null) }
    var status by remember { mutableStateOf("") }

    fun check() {
        if (checking || downloading) return
        checking = true
        status = "Checking GitHub releases…"
        scope.launch {
            try {
                val found = updater.check(installedVersion)
                info = found
                apk = null
                status = if (found == null) "You are up to date." else "Update available: ${found.versionName}"
            } catch (e: Exception) {
                status = "Update check failed: ${e.message}"
            } finally {
                checking = false
            }
        }
    }

    fun download() {
        val update = info ?: return
        if (downloading) return
        downloading = true
        progress = 0f
        status = "Downloading ${update.versionName}…"
        scope.launch {
            try {
                apk = updater.download(update) { p ->
                    scope.launch { progress = p }
                }
                status = "Download verified. Ready to install."
            } catch (e: Exception) {
                status = "Update download failed: ${e.message}"
            } finally {
                downloading = false
            }
        }
    }

    fun install() {
        val file = apk ?: return
        val result = runCatching { updater.install(file) }
        status = result.fold(
            { "Opening the Android installer…" },
            { "Install failed: ${it.message}" },
        )
    }

    LazyColumn(
        Modifier.fillMaxSize().testTag("update"),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Text("App update", style = MaterialTheme.typography.titleMedium)
            Text("Current version: $installedVersion",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            SectionCard(title = "Install in place") {
                Text(
                    "Updating replaces only the installed APK. Android keeps the app's data directory, " +
                        "so your chats, memories, library documents, plans, settings and Keystore-backed " +
                        "secrets remain in place.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    "Downloaded update packages are removed automatically. The previous APK is replaced " +
                        "by Android, so you do not need to uninstall KAIROS first.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                if (debugBuild) {
                    Spacer(Modifier.height(6.dp))
                    Text(
                        "This is a debug build. A GitHub release is signed with the release key, so the " +
                            "installer will reject it unless you install a release build first.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error,
                    )
                }
            }
        }
        item {
            if (!updater.available) {
                SectionCard(title = "F-Droid build") {
                    Text(
                        "This build does not self-update. F-Droid delivers updates for the fdroid flavour; " +
                            "install them from F-Droid to keep all app data and secrets.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            } else {
                SectionCard(title = "GitHub Releases") {
                    Button(
                        enabled = !checking && !downloading,
                        onClick = { check() },
                        modifier = Modifier.testTag("update_check"),
                    ) {
                        if (checking) {
                            CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                            Spacer(Modifier.width(8.dp))
                        }
                        Text("Check for updates")
                    }
                    if (status.isNotEmpty()) StatusLine(status, Modifier.testTag("update_status"),
                        isError = status.contains("failed", true))
                    if (downloading) {
                        Spacer(Modifier.height(6.dp))
                        LinearProgressIndicator(
                            progress = { progress.coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth().testTag("update_progress"),
                        )
                    }
                    info?.let { update ->
                        Spacer(Modifier.height(10.dp))
                        Text("Available: ${update.versionName}",
                            style = MaterialTheme.typography.titleSmall,
                            modifier = Modifier.testTag("update_available"))
                        Text("Download size: ${formatBytes(update.size)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        if (update.notes.isNotBlank()) {
                            Spacer(Modifier.height(6.dp))
                            SelectionContainer {
                                Text(update.notes, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        Spacer(Modifier.height(8.dp))
                        if (apk == null) {
                            Button(
                                enabled = !downloading,
                                onClick = { download() },
                                modifier = Modifier.testTag("update_download"),
                            ) {
                                if (downloading) {
                                    CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                                    Spacer(Modifier.width(8.dp))
                                }
                                Text(if (downloading) "Downloading…" else "Download update")
                            }
                        } else {
                            Button(
                                enabled = !downloading,
                                onClick = { install() },
                                modifier = Modifier.testTag("update_install"),
                            ) { Text("Install ${update.versionName}") }
                            Spacer(Modifier.height(4.dp))
                            Text(
                                "Android may ask you to allow installs from KAIROS. The system installer " +
                                    "shows the final confirmation.",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        if (update.releaseUrl.isNotBlank()) {
                            Spacer(Modifier.height(4.dp))
                            Text(update.releaseUrl, style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary)
                        }
                    }
                }
            }
        }
        if (updater.available) {
            item {
                OutlinedButton(
                    enabled = !checking && !downloading,
                    onClick = { updater.cleanup(); status = "Downloaded update files removed." },
                    modifier = Modifier.testTag("update_cleanup"),
                ) { Text("Clear downloaded update files") }
            }
        }
    }
}

private fun formatBytes(bytes: Long): String =
    if (bytes <= 0) "unknown"
    else String.format(Locale.US, "%.1f MB", bytes / 1024.0 / 1024.0)
