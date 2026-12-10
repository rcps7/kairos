// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Port of kairos/main.py LLM_PRESETS.
package org.kairos.agent.llm

import java.net.URI

data class ProviderPreset(
    val id: String,
    val name: String,
    val apiUrl: String,
    val model: String,
    /** Local/LAN servers accept requests without an API key. */
    val local: Boolean = false,
)

object Providers {
    val PRESETS = listOf(
        ProviderPreset("moonshot", "Moonshot AI (Kimi)", "https://api.moonshot.ai/v1/chat/completions", "kimi-k3"),
        ProviderPreset("deepseek", "DeepSeek", "https://api.deepseek.com/chat/completions", "deepseek-chat"),
        ProviderPreset("openai", "OpenAI", "https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
        ProviderPreset("openrouter", "OpenRouter", "https://openrouter.ai/api/v1/chat/completions", "openrouter/auto"),
        ProviderPreset("groq", "Groq", "https://api.groq.com/openai/v1/chat/completions", "llama-3.3-70b-versatile"),
        ProviderPreset("ollama", "Ollama (local)", "http://127.0.0.1:11434/v1/chat/completions", "llama3.2", local = true),
        ProviderPreset("lmstudio", "LM Studio (local)", "http://127.0.0.1:1234/v1/chat/completions", "local-model", local = true),
        ProviderPreset("llamacpp", "llama.cpp (local)", "http://127.0.0.1:8080/v1/chat/completions", "local-model", local = true),
        ProviderPreset("custom", "Custom (OpenAI-compatible)", "", ""),
    )

    /** Curated fallback models used when /models is unreachable (same as desktop). */
    val FALLBACK_MODELS = mapOf(
        "moonshot" to listOf("kimi-k3", "kimi-k2-0905-preview", "kimi-k2-turbo-preview",
            "moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"),
        "deepseek" to listOf("deepseek-chat", "deepseek-reasoner"),
        "openai" to listOf("gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "o3-mini", "o1-mini"),
        "openrouter" to listOf("openrouter/auto"),
        "groq" to listOf("llama-3.3-70b-versatile", "llama-3.1-8b-instant", "mixtral-8x7b-32768", "gemma2-9b-it"),
        "ollama" to listOf("llama3.2", "llama3.1", "qwen2.5", "mistral", "gemma3", "llava"),
        "lmstudio" to listOf("local-model"),
        "llamacpp" to listOf("local-model"),
    )

    /**
     * Port of main.fallback_models. Desktop matches presets with `url in preset_url`, which is true for an
     * empty URL and pulls in every preset's models; here an empty URL matches nothing (see AUDIT A8).
     */
    fun fallbackModels(providerId: String, apiUrl: String = "", current: String? = null): List<String> {
        val models = FALLBACK_MODELS[providerId].orEmpty().toMutableList()
        val url = apiUrl.lowercase()
        if (url.isNotBlank()) for (preset in PRESETS) {
            val pu = preset.apiUrl.lowercase()
            if (pu.isNotBlank() && (url.contains(pu) || pu.contains(url)))
                FALLBACK_MODELS[preset.id].orEmpty().forEach { if (it !in models) models.add(it) }
        }
        if (!current.isNullOrBlank() && current !in models) models.add(0, current)
        return models
    }

    fun byId(id: String): ProviderPreset? = PRESETS.firstOrNull { it.id == id }

    /**
     * Sampling temperature for a provider/model. Moonshot/Kimi and reasoning models reject
     * anything but 1.0 (Kimi K2/K3 thinking modes), so they always get 1.0.
     */
    fun temperature(providerId: String, model: String): Double {
        val m = model.lowercase()
        return when {
            providerId == "moonshot" -> 1.0
            listOf("reasoner", "thinking", "deepseek-r1", "kimi", "o1", "o3")
                .any { m.contains(it) } -> 1.0
            else -> 0.7
        }
    }

    /** Derive the OpenAI-style /models endpoint from the chat URL (port of LLMClient.models_url). */
    fun modelsUrl(apiUrl: String): String {
        var url = apiUrl.trim()
        for (suffix in listOf("/chat/completions", "/completions", "/responses")) {
            if (url.endsWith(suffix)) { url = url.dropLast(suffix.length); break }
        }
        url = url.trimEnd('/')
        return if (url.endsWith("/models")) url else "$url/models"
    }

    /**
     * A local/LAN endpoint: loopback, private IPv4 (RFC 1918 / link-local), `.local` mDNS, or the
     * desktop-preset local ports. Privacy/offline mode only allows these.
     */
    fun isLocalUrl(apiUrl: String): Boolean {
        val host = hostOf(apiUrl) ?: return false
        if (host == "localhost" || host == "127.0.0.1" || host == "::1" || host == "0.0.0.0") return true
        if (host.endsWith(".local")) return true
        if (privateIpv4(host)) return true
        // IPv6 link-local (fe80::/10) and unique-local (fc00::/7).
        if (host.contains(":") &&
            (host.startsWith("fe80:") || host.startsWith("fc") || host.startsWith("fd"))) return true
        return false
    }

    fun isLocal(providerId: String, apiUrl: String): Boolean =
        byId(providerId)?.local == true || isLocalUrl(apiUrl)

    private fun hostOf(url: String): String? = runCatching {
        URI(url.trim()).host?.lowercase()?.trim('[', ']')
    }.getOrNull()?.takeIf { it.isNotBlank() }

    private fun privateIpv4(host: String): Boolean {
        val parts = host.split(".")
        if (parts.size != 4) return false
        val octets = parts.map { it.toIntOrNull() ?: return false }
        if (octets.any { it !in 0..255 }) return false
        val (a, b) = octets
        return a == 10 || (a == 172 && b in 16..31) || (a == 192 && b == 168) ||
            (a == 169 && b == 254) || (a == 127)
    }
}
