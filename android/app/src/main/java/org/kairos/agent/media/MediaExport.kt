// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Saves downloaded media to a folder the user
// picks with the system folder picker (Storage Access Framework). No broad storage
// permission is needed: the picker grants access to that one folder, and the grant is
// persisted across restarts.
package org.kairos.agent.media

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import java.io.File

/** Pure naming rules for exported downloads (unit-tested on the JVM). */
object MediaExportNaming {
    fun mime(type: String): String = if (type == "audio") "audio/mpeg" else "video/mp4"

    fun extension(type: String): String = if (type == "audio") "mp3" else "mp4"

    /** A safe display name with the right extension. */
    fun fileName(title: String, type: String): String {
        val base = title.trim()
            .ifEmpty { "kairos-download" }
            .replace(Regex("[\\\\/:*?\"<>|\\p{Cntrl}]"), "_")
            .trim('.', ' ')
            .take(120)
            .ifEmpty { "kairos-download" }
        return "$base.${extension(type)}"
    }
}

data class MediaExportResult(val uri: Uri, val name: String, val folder: String)

/** Copies a finished download into a user-selected SAF tree. */
class MediaExporter(private val context: Context) {
    private val resolver get() = context.contentResolver

    /** The folder's display name, for the UI and the library entry. */
    fun folderName(treeUri: Uri): String = runCatching {
        queryName(DocumentsContract.buildDocumentUriUsingTree(
            treeUri, DocumentsContract.getTreeDocumentId(treeUri)))
    }.getOrNull()?.takeIf { it.isNotBlank() }
        ?: treeUri.lastPathSegment?.substringAfterLast(':')?.takeIf { it.isNotBlank() }
        ?: "Selected folder"

    /** Keep read/write access across restarts. Throws if the provider cannot persist it. */
    fun persist(treeUri: Uri) {
        resolver.takePersistableUriPermission(
            treeUri,
            Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
        )
    }

    /** Drop the long-lived SAF grant when the user goes back to app-only storage. */
    fun release(treeUri: Uri) {
        runCatching {
            resolver.releasePersistableUriPermission(
                treeUri,
                Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
            )
        }
    }

    /** True when the picked folder allows creating files (e.g. not a read-only provider). */
    fun canWrite(treeUri: Uri): Boolean = runCatching {
        val doc = DocumentsContract.buildDocumentUriUsingTree(
            treeUri, DocumentsContract.getTreeDocumentId(treeUri))
        val flags = resolver.query(
            doc, arrayOf(DocumentsContract.Document.COLUMN_FLAGS), null, null, null,
        )?.use { cursor ->
            if (cursor.moveToFirst()) cursor.getInt(0) else 0
        } ?: 0
        flags and DocumentsContract.Document.FLAG_DIR_SUPPORTS_CREATE != 0
    }.getOrDefault(false)

    /**
     * Copy [item]'s local file into the chosen folder. The app keeps its local copy for
     * playback; the exported copy is what Files, Gallery and other apps can see.
     */
    fun export(treeUri: Uri, item: MediaItem): MediaExportResult {
        val source = File(item.path)
        require(source.isFile) { "The downloaded file is missing." }
        require(canWrite(treeUri)) { "That folder does not allow new files." }

        val parent = DocumentsContract.buildDocumentUriUsingTree(
            treeUri, DocumentsContract.getTreeDocumentId(treeUri))
        val wanted = MediaExportNaming.fileName(item.title, item.type)
        val mime = MediaExportNaming.mime(item.type)
        val doc = createUnique(parent, mime, wanted)
        try {
            resolver.openOutputStream(doc)?.use { out ->
                source.inputStream().use { it.copyTo(out) }
            } ?: throw IllegalStateException("Could not open the selected folder for writing.")
        } catch (e: Exception) {
            runCatching { DocumentsContract.deleteDocument(resolver, doc) }
            throw e
        }
        return MediaExportResult(
            uri = doc,
            name = queryName(doc) ?: wanted,
            folder = folderName(treeUri),
        )
    }

    fun delete(uri: Uri): Boolean =
        runCatching { DocumentsContract.deleteDocument(resolver, uri) }.getOrDefault(false)

    private fun createUnique(parent: Uri, mime: String, name: String): Uri {
        val base = name.substringBeforeLast('.', name)
        val ext = name.substringAfterLast('.', "")
        for (i in 0 until 50) {
            val candidate = if (i == 0) name else "$base ($i)${if (ext.isEmpty()) "" else ".$ext"}"
            val uri = runCatching {
                DocumentsContract.createDocument(resolver, parent, mime, candidate)
            }.getOrNull()
            if (uri != null) return uri
        }
        throw IllegalStateException("Could not create a file in the selected folder.")
    }

    private fun queryName(uri: Uri): String? = runCatching {
        resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) cursor.getString(0) else null
        }
    }.getOrNull()
}
