// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — daily briefing built from local facts, optionally polished by the model.
package org.kairos.agent.workflows

import org.kairos.agent.KairosApp
import org.kairos.agent.data.Briefing
import org.kairos.agent.data.BriefingComposer
import org.kairos.agent.data.CalendarReader
import org.kairos.agent.data.UsageBucket
import org.kairos.agent.llm.ChatMessage

class BriefingService(private val app: KairosApp) {
    /**
     * Builds today's briefing: calendar events, open plans, pending approvals and token usage.
     * The deterministic text is always produced; the model only rewrites it when available.
     */
    suspend fun generate(deliver: Boolean = false): Briefing {
        val now = System.currentTimeMillis()
        val events = CalendarReader.today(app, now)
        val plans = app.store.list(20)
        val approvals = app.workflows.pendingApprovals()
        val usageTotal = app.usage.totalTokens()
        val buckets = app.usage.buckets()
        val notes = app.usage.budgets().map { rule ->
            val used = if (rule.model == "*") app.usage.usedToday(rule.provider, "")
            else app.usage.usedToday(rule.provider, rule.model)
            val pct = if (rule.dailyTokens <= 0) 0 else (used * 100 / rule.dailyTokens)
            "${rule.provider}/${rule.model}: $used/${rule.dailyTokens} tokens ($pct%)"
        }
        val facts = BriefingComposer.compose(
            nowMs = now, plans = plans, events = events, approvals = approvals,
            usageTotal = usageTotal, budgetNotes = notes,
        )
        val modelText = runCatching {
            val prompt = "Rewrite these local facts as a short daily briefing (max 150 words). " +
                "Keep times, counts and names exact. Do not invent events, tasks or numbers.\n\n$facts"
            app.backend.complete(
                listOf(
                    ChatMessage("system",
                        "You are KAIROS writing the user's private daily briefing. Plain text, no markdown."),
                    ChatMessage("user", prompt),
                ),
                null,
            )
        }.getOrNull()?.trim().orEmpty()
        val briefing = Briefing(
            whenMs = now,
            text = modelText.ifBlank { facts },
            source = if (modelText.isBlank()) "local" else "model",
            events = events,
        )
        app.briefings.save(briefing)
        app.settings.lastBriefing = now
        if (deliver) WorkflowNotifications.briefing(app, briefing.text)
        return briefing
    }

    /** Convenience for the UI: today's buckets, newest first. */
    fun usageBuckets(): List<UsageBucket> = app.usage.buckets()
}
