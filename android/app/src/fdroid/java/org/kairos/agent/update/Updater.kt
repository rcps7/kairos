// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — fdroid flavour: updates are delivered by F-Droid. This build must not
// self-update, so there is no downloader, installer or REQUEST_INSTALL_PACKAGES permission here.
package org.kairos.agent.update

import android.content.Context
import java.io.File

private class FdroidUpdater : AppUpdater {
    override val available: Boolean = false
    override suspend fun check(currentVersionName: String): UpdateInfo? = null
    override suspend fun download(info: UpdateInfo, onProgress: (Float) -> Unit): File =
        throw IllegalStateException("F-Droid builds are updated by F-Droid.")
    override fun install(apk: File) = throw IllegalStateException("F-Droid builds are updated by F-Droid.")
    override fun cleanup() = Unit
}

object UpdateEngines {
    fun create(context: Context): AppUpdater = FdroidUpdater()
}
