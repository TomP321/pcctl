import type {
    AgentsUsage,
    Entry,
    Limits,
    Listing,
    Recording,
    Session,
    SessionUsage,
    Status,
    StatsReport,
    JournalEntry,
    ExecEntry,
    SessionReplay,
    SessionMetadata,
    SessionCompletion,
    WorkspaceRoot,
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
export function recordingPath(path: string) {
    return "/api/monitor/recordings/" + encodedPath(path)
}
export function childPath(parent: string, entry: Entry) {
    return parent.replace(/\/$/, "") + "/" + encodeURIComponent(entry.name)
}
export const api = {
    status: () => json<Status>("/api/monitor/status"),
    stats: (since: string) =>
        json<StatsReport>(since ? "/api/monitor/stats?" + new URLSearchParams({ since }) : "/api/monitor/stats"),
    sessions: () => json<Session[]>("/api/monitor/sessions"),
    deleteSession: async (id: string) =>
        (await request("/api/monitor/sessions/" + encodeURIComponent(id), "DELETE")).json() as Promise<{
            deleted: string
            tasks: string[]
            bytes: number
        }>,
    usage: (id: string) => json<SessionUsage>("/api/monitor/usage/session/" + encodeURIComponent(id)),
    replay: (id: string) => json<SessionReplay>("/api/monitor/replay/" + encodeURIComponent(id)),
    sessionMetadata: (id: string) => json<SessionMetadata>(sessionPath(id, "session.json")),
    sessionCompletion: (id: string) => optional(json<SessionCompletion>(sessionPath(id, "monitor.json"))),
    workspace: (id: string) => json<WorkspaceRoot[]>(sessionPath(id, "workspace")),
    listing: (path: string) => json<Listing>(path),
    recordings: () => json<Recording[]>("/api/monitor/recordings"),
    agents: (since: string, by: string) =>
        json<AgentsUsage>(`/api/monitor/usage/agents?since=${since}&by=${by}&format=json`),
    limits: (since: string) => json<Limits>(`/api/monitor/limits?since=${since}&format=json`),
    trace: async (kind: "log" | "exec", params: URLSearchParams) => {
        const query = new URLSearchParams(params)
        query.set("format", "json")
        const response = await request(`/api/monitor/${kind}?${query}`)
        return response.headers.get("content-type")?.includes("json")
            ? ((await response.json()) as (JournalEntry | ExecEntry)[])
            : response.text()
    },
}
export async function optional<T>(work: Promise<T>): Promise<T | null> {
    try {
        return await work
    } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null
        throw error
    }
}
