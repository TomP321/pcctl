import type {
    AgentsUsage,
    Entry,
    Limits,
    LimitsRefresh,
    RequestDetail,
    RequestRow,
    Listing,
    Session,
    SessionUsage,
    Status,
    StatsReport,
    SessionReplay,
    SessionMetadata,
    SessionCompletion,
    WorkspaceRoot,
    ApiKey,
    CreatedKey,
    AdminUser,
    KeyType,
    PriceTable,
    PriceReport,
    Accounts,
    Updates,
    AccountsChange,
    AccountLogin,
    AgentName,
} from "./types"

export const authEvent = "sandbox-auth"
export type Identity = { username: string }

export async function login(username: string, password: string) {
    return (await request("/api/auth/login", "POST", { username, password }, false)).json() as Promise<Identity>
}
export async function me() {
    return (await request("/api/auth/me", "GET", undefined, false)).json() as Promise<Identity>
}
export async function signOut() {
    await request("/api/auth/logout", "POST")
    window.dispatchEvent(new CustomEvent(authEvent, { detail: false }))
}
export class ApiError extends Error {
    readonly status: number
    constructor(status: number, message: string) {
        super(message)
        this.status = status
    }
}
async function request(path: string, method = "GET", payload?: object, notify = true) {
    const response = await fetch(path, {
        headers: {
            ...(method !== "GET" ? { "X-Requested-With": "sandbox-admin" } : {}),
            ...(payload ? { "Content-Type": "application/json" } : {}),
        },
        credentials: "same-origin",
        cache: "no-store",
        method,
        ...(payload ? { body: JSON.stringify(payload) } : {}),
    })
    if (!response.ok) {
        if (response.status === 401 && notify) window.dispatchEvent(new CustomEvent(authEvent, { detail: true }))
        const body = await response.text()
        let message = body || response.statusText
        try {
            const parsed: unknown = JSON.parse(body)
            if (parsed && typeof parsed === "object") {
                if ("error" in parsed && typeof parsed.error === "string") message = parsed.error
                else if ("detail" in parsed && typeof parsed.detail === "string") message = parsed.detail
            }
        } catch {
            /* Plain text errors are valid. */
        }
        throw new ApiError(response.status, message)
    }
    return response
}
export async function json<T>(path: string): Promise<T> {
    return (await request(path)).json() as Promise<T>
}
async function send<T>(path: string, method: string, payload?: object): Promise<T> {
    const response = await request(path, method, payload)
    return (response.status === 204 ? undefined : await response.json()) as T
}
export async function plain(path: string) {
    return (await request(path)).text()
}
export function encodedPath(path: string) {
    return path.split("/").map(encodeURIComponent).join("/")
}
export function sessionPath(id: string, path = "") {
    return `/api/monitor/sessions/${encodeURIComponent(id)}/${encodedPath(path)}`
}
export function workspacePath(id: string, root: string) {
    return `/api/monitor/workspace/${encodeURIComponent(id)}/${encodeURIComponent(root)}`
}
export function zipPath(id: string, root?: string, path = "") {
    const base = `/api/monitor/zip/${encodeURIComponent(id)}`
    return root ? base + "/" + encodeURIComponent(root) + (path ? "/" + encodedPath(path) : "") : base
}
export function childPath(parent: string, entry: Entry) {
    return parent.replace(/\/$/, "") + "/" + encodeURIComponent(entry.name)
}
/** The most requests a session's Network tab loads: the newest ones. */
export const REQUEST_ROWS = 2000
export const api = {
    status: () => json<Status>("/api/monitor/status"),
    stats: (query?: URLSearchParams) => json<StatsReport>("/api/monitor/stats" + (query ? "?" + query.toString() : "")),
    sessions: () => json<Session[]>("/api/monitor/sessions"),
    deleteSession: async (id: string) =>
        (await request("/api/monitor/sessions/" + encodeURIComponent(id), "DELETE")).json() as Promise<{
            deleted: string
            tasks: string[]
            bytes: number
        }>,
    renameSession: (id: string, name: string) =>
        send<{ session: string; name: string | null }>(`/api/monitor/sessions/${encodeURIComponent(id)}/name`, "PUT", {
            name,
        }),
    usage: (id: string) => json<SessionUsage>("/api/monitor/usage/session/" + encodeURIComponent(id)),
    replay: (id: string) => json<SessionReplay>("/api/monitor/replay/" + encodeURIComponent(id)),
    sessionMetadata: (id: string) => json<SessionMetadata>(sessionPath(id, "session.json")),
    sessionCompletion: (id: string) => optional(json<SessionCompletion>(sessionPath(id, "monitor.json"))),
    workspace: (id: string) => json<WorkspaceRoot[]>(sessionPath(id, "workspace")),
    listing: (path: string) => json<Listing>(path),
    agents: (since: string, by: string) =>
        json<AgentsUsage>(`/api/monitor/usage/agents?since=${since}&by=${by}&format=json`),
    limits: (since: string) => json<Limits>(`/api/monitor/limits?since=${since}&format=json`),
    sessionRequests: (id: string) =>
        json<RequestRow[]>(`/api/monitor/requests?session=${encodeURIComponent(id)}&limit=${REQUEST_ROWS}&format=json`),
    request: (id: string) => json<RequestDetail>(`/api/monitor/requests/${encodeURIComponent(id)}`),
}
export const admin = {
    prices: () => json<PriceTable>("/api/admin/prices"),
    updatePrices: () => send<PriceReport>("/api/admin/prices", "POST"),
    keys: () => json<ApiKey[]>("/api/admin/keys"),
    createKey: (body: { name: string; type: KeyType; allowed_ips: string[] }) =>
        send<CreatedKey>("/api/admin/keys", "POST", body),
    changeKey: (id: number, body: Partial<Pick<ApiKey, "name" | "type" | "enabled" | "allowed_ips">>) =>
        send<ApiKey>(`/api/admin/keys/${id}`, "PATCH", body),
    revokeKey: (id: number) => send<void>(`/api/admin/keys/${id}`, "DELETE"),
    users: () => json<AdminUser[]>("/api/admin/users"),
    createUser: (body: { username: string; password: string }) => send<AdminUser>("/api/admin/users", "POST", body),
    changeUser: (id: number, body: { enabled?: boolean; password?: string }) =>
        send<AdminUser>(`/api/admin/users/${id}`, "PATCH", body),
    deleteUser: (id: number) => send<void>(`/api/admin/users/${id}`, "DELETE"),
    accounts: () => json<Accounts>("/api/admin/accounts"),
    changeAccounts: (body: AccountsChange) => send<Accounts>("/api/admin/accounts", "PUT", body),
    startLogin: (agent: AgentName) => send<{ id: string }>(`/api/admin/accounts/${agent}/login`, "POST"),
    logOutAccount: (agent: AgentName) => send<Accounts>(`/api/admin/accounts/${agent}/logout`, "POST"),
    refreshLimits: () => send<LimitsRefresh>("/api/admin/accounts/limits/refresh", "POST"),
    login: (id: string) => json<AccountLogin>(`/api/admin/accounts/logins/${encodeURIComponent(id)}`),
    typeLogin: (id: string, text: string) =>
        send<{ ok: boolean }>(`/api/admin/accounts/logins/${encodeURIComponent(id)}/input`, "POST", { text }),
    stopSession: (id: string) =>
        send<{ session: string; stopping: string[] }>(`/api/admin/sessions/${encodeURIComponent(id)}/stop`, "POST"),
    updates: (refresh = false) => json<Updates>(`/api/admin/updates${refresh ? "?refresh=true" : ""}`),
    dismissModel: (agent: AgentName, model: string) =>
        send<Updates>("/api/admin/updates/dismiss", "POST", { agent, model }),
    cancelLogin: (id: string) => send<void>(`/api/admin/accounts/logins/${encodeURIComponent(id)}`, "DELETE"),
}
export async function optional<T>(work: Promise<T>): Promise<T | null> {
    try {
        return await work
    } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null
        throw error
    }
}
