// SPDX-License-Identifier: GPL-3.0-or-later
// Pure release/version/checksum parsing for the full-flavour updater.
package org.kairos.agent

import org.junit.Assert.*
import org.junit.Test
import org.kairos.agent.update.UpdateChecksum
import org.kairos.agent.update.UpdateReleaseParser
import org.kairos.agent.update.UpdateVersion

class UpdateTest {
    @Test fun parseAndCompareAndroidVersions() {
        val a = UpdateVersion.parse("0.16.7-android.2")!!
        val b = UpdateVersion.parse("v0.16.7-android.10")!!
        val c = UpdateVersion.parse("0.17.0-android.1")!!
        assertTrue(b > a)
        assertTrue(c > b)
        assertNull(UpdateVersion.parse("v0.17.0"))
    }

    @Test fun checksumParsing() {
        val sums = """
            f810efccb2926b152f31c2f3f470fcc32ea460a7b483b944ddf1f249f9706563  app-fdroid-release.apk
            abcdefabcdefabcdefabcdefabcdefabcdefabcdefabcdefabcdefabcdefabcd  app-full-release.apk
        """.trimIndent()
        assertEquals(
            "abcdefabcdefabcdefabcdefabcdefabcdefabcdefabcdefabcdefabcdefabcd",
            UpdateChecksum.expectedFor(sums, "app-full-release.apk"),
        )
        assertNull(UpdateChecksum.expectedFor(sums, "missing.apk"))
    }

    @Test fun picksHighestStableAndroidReleaseWithAssets() {
        val json = """
            [
              {"tag_name":"v0.16.7-android.2","draft":false,"prerelease":false,
               "assets":[]},
              {"tag_name":"v0.16.7-android.10","draft":false,"prerelease":false,
               "body":"Fixes and updates",
               "assets":[
                 {"name":"app-full-release.apk","browser_download_url":"https://example/apk","size":123},
                 {"name":"SHA256SUMS.txt","browser_download_url":"https://example/sums","size":10}
               ]},
              {"tag_name":"v0.17.0-android.1","draft":false,"prerelease":true,
               "assets":[
                 {"name":"app-full-release.apk","browser_download_url":"https://example/pre","size":1},
                 {"name":"SHA256SUMS.txt","browser_download_url":"https://example/pre-sums","size":1}
               ]},
              {"tag_name":"v0.18.0-android.1","draft":false,"prerelease":false,
               "assets":[
                 {"name":"app-full-release.apk","browser_download_url":"https://example/no-sums","size":1}
               ]},
              {"tag_name":"v0.19.0","draft":false,"prerelease":false,
               "assets":[
                 {"name":"app-full-release.apk","browser_download_url":"https://example/desktop","size":1},
                 {"name":"SHA256SUMS.txt","browser_download_url":"https://example/desktop-sums","size":1}
               ]}
            ]
        """.trimIndent()
        val found = UpdateReleaseParser.latest(json, "0.16.7-android.2")!!
        assertEquals("v0.16.7-android.10", found.tag)
        assertEquals("0.16.7-android.10", found.versionName)
        assertEquals("https://example/apk", found.apkUrl)
        assertEquals(123L, found.size)
        assertEquals("Fixes and updates", found.notes)
        assertNull(UpdateReleaseParser.latest(json, "0.16.7-android.10"))
    }
}
