// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — read today's device calendar events for the daily briefing.
// Uses the platform Calendar Provider (READ_CALENDAR); nothing leaves the device.
package org.kairos.agent.data

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.provider.CalendarContract
import androidx.core.content.ContextCompat
import kotlinx.serialization.Serializable
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

@Serializable
data class CalendarEvent(
    val title: String,
    val start: Long,
    val end: Long,
    val allDay: Boolean = false,
    val location: String = "",
)

object CalendarReader {
    fun hasPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CALENDAR) ==
            PackageManager.PERMISSION_GRANTED

    /**
     * Events overlapping today in the local timezone, earliest first. Returns an empty list when
     * permission is missing or the provider is unavailable; never throws.
     */
    fun today(
        context: Context,
        nowMs: Long = System.currentTimeMillis(),
        zone: ZoneId = ZoneId.systemDefault(),
        limit: Int = 30,
    ): List<CalendarEvent> {
        if (!hasPermission(context)) return emptyList()
        val date = LocalDate.ofInstant(Instant.ofEpochMilli(nowMs), zone)
        val start = date.atStartOfDay(zone).toInstant().toEpochMilli()
        val end = date.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()
        val projection = arrayOf(
            CalendarContract.Instances.TITLE,
            CalendarContract.Instances.BEGIN,
            CalendarContract.Instances.END,
            CalendarContract.Instances.ALL_DAY,
            CalendarContract.Instances.EVENT_LOCATION,
        )
        return runCatching {
            context.contentResolver.query(
                CalendarContract.Instances.CONTENT_URI.buildUpon()
                    .appendPath(start.toString())
                    .appendPath(end.toString())
                    .build(),
                projection,
                null,
                null,
                "${CalendarContract.Instances.BEGIN} ASC",
            )?.use { c ->
                buildList {
                    while (c.moveToNext() && size < limit) {
                        add(
                            CalendarEvent(
                                title = c.getString(0)?.trim().orEmpty().ifEmpty { "(untitled)" },
                                start = c.getLong(1),
                                end = c.getLong(2),
                                allDay = c.getInt(3) != 0,
                                location = c.getString(4)?.trim().orEmpty(),
                            ),
                        )
                    }
                }
            }.orEmpty()
        }.getOrDefault(emptyList())
    }
}
