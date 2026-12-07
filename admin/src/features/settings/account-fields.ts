import type { AgentAccount, AgentAccountChange, AgentName, LoginMethod } from "@/api/types"

export const agentTitles: Record<AgentName, string> = { claude: "Claude Code", codex: "Codex", opencode: "OpenCode" }
export const loginTitles: Record<LoginMethod, string> = {
    subscription: "Subscription",
    "api-key": "API key",
    endpoint: "OpenAI-compatible endpoint",
    none: "None",
}
export const efforts = ["", "low", "medium", "high", "xhigh", "max"]
export type SecretField = { name: string; label: string; optional: boolean }

/** The login methods an agent can take: OpenCode talks to an endpoint, the others to their own service. */
export function loginMethods(agent: AgentName): LoginMethod[] {
    return agent === "opencode" ? ["endpoint", "none"] : ["subscription", "api-key", "none"]
}

/** The secrets a login method of an agent takes; the others are cleared by the backend when it is saved. */
export function secretFields(agent: AgentName, login: LoginMethod): SecretField[] {
    if (login === "endpoint") return [{ name: "opencode_endpoint_key", label: "API key", optional: true }]
    if (login === "api-key")
        return [
            agent === "claude"
                ? { name: "anthropic_api_key", label: "Anthropic API key", optional: false }
                : { name: "openai_api_key", label: "OpenAI API key", optional: false },
        ]
    if (login === "subscription" && agent === "claude")
        return [{ name: "claude_code_oauth_token", label: "Long-lived token (claude setup-token)", optional: true }]
    return []
}

/** A secret in the card: kept as stored, replaced by a typed value, or cleared. */
export type SecretEdit = { mode: "keep" | "replace" | "clear"; text: string }
export type AccountDraft = {
    login: LoginMethod
    model: string
    effort: string
    baseUrl: string
    context: string
    secrets: Record<string, SecretEdit>
}

export function draftOf(account: AgentAccount): AccountDraft {
    return {
        login: account.login,
        model: account.model,
        effort: account.effort,
        baseUrl: account.base_url ?? "",
        context: account.context === undefined ? "" : String(account.context),
        secrets: {},
    }
}

/** The fields of a draft that differ from what is stored: the only ones Save sends. */
export function changeOf(agent: AgentName, account: AgentAccount, draft: AccountDraft): AgentAccountChange {
    const change: AgentAccountChange = {}
    if (draft.login !== account.login) change.login = draft.login
    if (draft.model.trim() !== account.model) change.model = draft.model.trim()
    if (draft.effort !== account.effort) change.effort = draft.effort
    if (account.base_url !== undefined && draft.baseUrl.trim() !== account.base_url)
        change.base_url = draft.baseUrl.trim()
    // an emptied context field keeps the stored window: the backend has no value that removes it
    if (account.context !== undefined && draft.context.trim() && Number(draft.context) !== account.context)
        change.context = Number(draft.context)
    const shown = new Set(secretFields(agent, draft.login).map(({ name }) => name))
    const secrets: Record<string, string> = {}
    for (const [name, edit] of Object.entries(draft.secrets)) {
        // a value typed for a method no longer selected would be refused by the backend
        if (edit.mode === "replace" && edit.text.trim() && shown.has(name)) secrets[name] = edit.text.trim()
        if (edit.mode === "clear" && account.secrets[name]?.set) secrets[name] = ""
    }
    if (Object.keys(secrets).length > 0) change.secrets = secrets
    return change
}
