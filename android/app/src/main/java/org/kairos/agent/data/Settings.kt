// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Non-secret settings (desktop: ~/.kairos/config.json).
package org.kairos.agent.data

import android.content.Context
import org.kairos.agent.llm.Providers

class Settings(context: Context) {
    private val p = context.getSharedPreferences("kairos_settings", Context.MODE_PRIVATE)

    var activeProvider: String
        get() = p.getString("active_llm", "moonshot")!!
        set(v) = p.edit().putString("active_llm", v).apply()

    fun apiUrl(pid: String): String =
        p.getString("api_url_$pid", null) ?: Providers.byId(pid)?.apiUrl.orEmpty()
    fun setApiUrl(pid: String, url: String) = p.edit().putString("api_url_$pid", url.trim()).apply()

    fun model(pid: String): String =
        p.getString("model_$pid", null) ?: Providers.byId(pid)?.model.orEmpty()
    fun setModel(pid: String, model: String) = p.edit().putString("model_$pid", model.trim()).apply()

    fun cachedModels(pid: String): List<String> =
        p.getString("models_$pid", null)?.split('\n')?.filter { it.isNotBlank() }
            ?: Providers.fallbackModels(pid, apiUrl(pid), model(pid))
    fun setCachedModels(pid: String, models: List<String>) =
        p.edit().putString("models_$pid", models.joinToString("\n")).apply()

    var activeCharacter: String
        get() = p.getString("active_character", "general")!!
        set(v) = p.edit().putString("active_character", v).apply()

    /** Last conversation session shown by the Chat screen. */
    var activeSessionId: String
        get() = p.getString("active_session_id", "")!!
        set(v) = p.edit().putString("active_session_id", v.trim()).apply()

    /** Appearance: "system" follows the OS, "dark" matches the desktop, "light" is daytime. */
    var themeMode: String
        get() = p.getString("theme_mode", "system")!!
        set(v) = p.edit().putString("theme_mode",
            v.lowercase().takeIf { it in setOf("system", "dark", "light") } ?: "system").apply()

    /** Local health check bookkeeping (no network). */
    var lastHealthCheck: Long
        get() = p.getLong("last_health_check", 0L)
        set(v) = p.edit().putLong("last_health_check", v).apply()
    var lastHealthNotified: Long
        get() = p.getLong("last_health_notified", 0L)
        set(v) = p.edit().putLong("last_health_notified", v).apply()

    /** Context compaction thresholds. Recent turns stay verbatim; older turns are summarized. */
    var contextMaxMessages: Int
        get() = p.getInt("context_max_messages", 80)
        set(v) = p.edit().putInt("context_max_messages", v.coerceIn(20, 500)).apply()
    var contextMaxChars: Int
        get() = p.getInt("context_max_chars", 24_000)
        set(v) = p.edit().putInt("context_max_chars", v.coerceIn(2000, 200_000)).apply()
    var contextKeepRecent: Int
        get() = p.getInt("context_keep_recent", 20)
        set(v) = p.edit().putInt("context_keep_recent", v.coerceIn(4, 80)).apply()

    /** Warning threshold for a daily token budget; the hard stop is 100%. */
    var usageWarnPercent: Int
        get() = p.getInt("usage_warn_percent", 80)
        set(v) = p.edit().putInt("usage_warn_percent", v.coerceIn(10, 99)).apply()

    /** Verify each executed plan step with the model and replan on failure. */
    var verifyPlanSteps: Boolean
        get() = p.getBoolean("verify_plan_steps", true)
        set(v) = p.edit().putBoolean("verify_plan_steps", v).apply()
    var maxReplans: Int
        get() = p.getInt("max_replans", 1)
        set(v) = p.edit().putInt("max_replans", v.coerceIn(0, 5)).apply()

    /** Daily briefing and workflow notifications (local only, never a cloud relay). */
    var briefingEnabled: Boolean
        get() = p.getBoolean("briefing_enabled", false)
        set(v) = p.edit().putBoolean("briefing_enabled", v).apply()
    var briefingTime: String
        get() = p.getString("briefing_time", "08:00") ?: "08:00"
        set(v) = p.edit().putString("briefing_time",
            org.kairos.agent.data.WorkflowStore.normalizeTime(v) ?: "08:00").apply()
    var lastBriefing: Long
        get() = p.getLong("last_briefing", 0L)
        set(v) = p.edit().putLong("last_briefing", v).apply()
    var workflowNotifications: Boolean
        get() = p.getBoolean("workflow_notifications", true)
        set(v) = p.edit().putBoolean("workflow_notifications", v).apply()

    // ---- Provider routing (desktop llm.routing / llm.offline_mode) ----
    /** No web tools, no cloud providers: only local/LAN LLM endpoints are eligible. */
    var offlineMode: Boolean
        get() = p.getBoolean("offline_mode", false)
        set(v) = p.edit().putBoolean("offline_mode", v).apply()
    /** Keep prompts on local/LAN providers even when the network is available. */
    var privacyMode: Boolean
        get() = p.getBoolean("privacy_mode", false)
        set(v) = p.edit().putBoolean("privacy_mode", v).apply()
    /** manual | local_first | latency */
    var routingMode: String
        get() = p.getString("routing_mode", "manual")!!
        set(v) = p.edit().putString("routing_mode",
            v.takeIf { it in setOf("manual", "local_first", "latency") } ?: "manual").apply()
    /** Provider ids tried after the active one, in order. */
    var fallbackChain: List<String>
        get() = parseList(p.getString("fallback_chain", ""))
        set(v) = p.edit().putString("fallback_chain", v.distinct().joinToString(",")).apply()
    /** Providers explicitly marked local in addition to URL detection. */
    var localProviders: List<String>
        get() = parseList(p.getString("local_providers", ""))
        set(v) = p.edit().putString("local_providers", v.distinct().joinToString(",")).apply()

    fun latency(pid: String): Long = p.getLong("latency_$pid", 0L)
    fun setLatency(pid: String, ms: Long) =
        p.edit().putLong("latency_$pid", ms.coerceAtLeast(0)).apply()


    /** "local" runs the on-device engine; "pc" delegates the turn to the paired desktop. */
    var chatTarget: String
        get() = p.getString("chat_target", "local")!!
        set(v) = p.edit().putString("chat_target", if (v == "pc") "pc" else "local").apply()

    // ---- Agent mode (desktop config agent.mode) ----
    var agentMode: String
        get() = p.getString("agent_mode", "chat")!!
        set(v) = p.edit().putString("agent_mode", v).apply()

    // ---- Email (desktop config "email"; the password lives in SecureStore) ----
    var emailAddress: String
        get() = p.getString("email_address", "")!!
        set(v) = p.edit().putString("email_address", v.trim()).apply()
    var imapHost: String
        get() = p.getString("imap_host", "")!!
        set(v) = p.edit().putString("imap_host", v.trim()).apply()
    var imapPort: Int
        get() = p.getInt("imap_port", 993)
        set(v) = p.edit().putInt("imap_port", v).apply()
    var smtpHost: String
        get() = p.getString("smtp_host", "")!!
        set(v) = p.edit().putString("smtp_host", v.trim()).apply()
    var smtpPort: Int
        get() = p.getInt("smtp_port", 465)
        set(v) = p.edit().putInt("smtp_port", v).apply()

    // ---- Telegram (desktop config "telegram"; the token lives in SecureStore) ----
    var telegramEnabled: Boolean
        get() = p.getBoolean("telegram_enabled", false)
        set(v) = p.edit().putBoolean("telegram_enabled", v).apply()
    var telegramAllowed: String
        get() = p.getString("telegram_allowed", "")!!
        set(v) = p.edit().putString("telegram_allowed", v).apply()

    // ---- Git (desktop config "git"; the token lives in SecureStore) ----
    var gitEnabled: Boolean
        get() = p.getBoolean("git_enabled", false)
        set(v) = p.edit().putBoolean("git_enabled", v).apply()
    var gitAllowPush: Boolean
        get() = p.getBoolean("git_allow_push", false)
        set(v) = p.edit().putBoolean("git_allow_push", v).apply()
    var gitAllowPull: Boolean
        get() = p.getBoolean("git_allow_pull", false)
        set(v) = p.edit().putBoolean("git_allow_pull", v).apply()
    var gitAuthorName: String
        get() = p.getString("git_author_name", "")!!
        set(v) = p.edit().putString("git_author_name", v.trim()).apply()
    var gitAuthorEmail: String
        get() = p.getString("git_author_email", "")!!
        set(v) = p.edit().putString("git_author_email", v.trim()).apply()
    var gitActiveRepo: String
        get() = p.getString("git_active_repo", "")!!
        set(v) = p.edit().putString("git_active_repo", v.trim()).apply()

    // ---- Serial (USB OTG): the agent may only transmit when explicitly allowed ----
    /** Off by default: page/agent content must not silently drive a connected board. */
    var serialWriteAllowed: Boolean
        get() = p.getBoolean("serial_write_allowed", false)
        set(v) = p.edit().putBoolean("serial_write_allowed", v).apply()

    // ---- Media download location (SAF tree URI; empty = app storage only) ----
    /** Persisted folder picked with ACTION_OPEN_DOCUMENT_TREE. */
    var mediaTreeUri: String
        get() = p.getString("media_tree_uri", "")!!
        set(v) = p.edit().putString("media_tree_uri", v.trim()).apply()

    /** Display name of the chosen folder, for the UI. */
    var mediaTreeName: String
        get() = p.getString("media_tree_name", "")!!
        set(v) = p.edit().putString("media_tree_name", v.trim()).apply()

    // ---- Voice ----
    /** "auto" (system recognizer, Vosk if none), "system" or "vosk". */
    var voiceEngine: String
        get() = p.getString("voice_engine", "auto")!!
        set(v) = p.edit().putString("voice_engine", v).apply()
    var voskModelUrl: String
        get() = p.getString("vosk_model_url", org.kairos.agent.voice.VoskModels.DEFAULT_URL)!!
        set(v) = p.edit().putString("vosk_model_url", v.trim()).apply()
    var speakReplies: Boolean
        get() = p.getBoolean("speak_replies", false)
        set(v) = p.edit().putBoolean("speak_replies", v).apply()

    companion object {
        /** Desktop _allowed_ids: ints from a list; invalid entries are skipped; empty denies everyone. */
        fun parseAllowedIds(raw: String): Set<Long> =
            raw.split(',', ' ', '\n', ';').mapNotNull { it.trim().toLongOrNull() }.toSet()

        /** Comma-separated provider ids used by the routing settings. */
        fun parseList(value: String?): List<String> =
            value.orEmpty().split(',').map { it.trim() }.filter { it.isNotEmpty() }
    }
}
