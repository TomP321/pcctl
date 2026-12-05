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

const storageKey = "sandbox_key"
export const authEvent = "sandbox-auth"
export function getKey() {
    return sessionStorage.getItem(storageKey)
}
export function saveKey(key: string) {
    sessionStorage.setItem(storageKey, key)
    document.cookie = `sandbox_key=${encodeURIComponent(key)}; Path=/monitor/; Secure; SameSite=Strict`
}
export function clearKey(expired = false) {
    sessionStorage.removeItem(storageKey)
    document.cookie = "sandbox_key=; Path=/monitor/; Secure; SameSite=Strict; Max-Age=0"
    window.dispatchEvent(new CustomEvent(authEvent, { detail: expired }))
}
export class ApiError extends Error {
    readonly status: number
    constructor(status: number, message: string) {
        super(message)
        this.status = status
    }
}
async function request(path: string, key?: string, method = "GET") {
    const activeKey = key ?? getKey()
    const response = await fetch(path, {
        headers: { Authorization: `Bearer ${activeKey ?? ""}` },
        cache: "no-store",
        method,
    })
    if (!response.ok) {
        if (response.status === 401 && key === undefined && activeKey === getKey()) clearKey(true)
        const body = await response.text()
        let message = body || response.statusText
        try {
            const parsed: unknown = JSON.parse(body)
            if (parsed && typeof parsed === "object" && "error" in parsed && typeof parsed.error === "string")
                message = parsed.error
        } catch {
            /* Plain text errors are valid. */
        }
        throw new ApiError(response.status, message)
    }
    return response
}
export async function json<T>(path: string, key?: string): Promise<T> {
    return (await request(path, key)).json() as Promise<T>
}
export async function plain(path: string) {
    return (await request(path)).text()
}
export function encodedPath(path: string) {
    return path.split("/").map(encodeURIComponent).join("/")
}
export function sessionPath(id: string, path = "") {
    return `/monitor/sessions/${encodeURIComponent(id)}/${encodedPath(path)}`
}
export function workspacePath(id: string, root: string) {
    return `/monitor/workspace/${encodeURIComponent(id)}/${encodeURIComponent(root)}`
}
export function zipPath(id: string, root?: string, path = "") {
    const base = `/monitor/zip/${encodeURIComponent(id)}`
    return root ? base + "/" + encodeURIComponent(root) + (path ? "/" + encodedPath(path) : "") : base
}
export function recordingPath(path: string) {
    return "/monitor/recordings/" + encodedPath(path)
}
export function childPath(parent: string, entry: Entry) {
    return parent.replace(/\/$/, "") + "/" + encodeURIComponent(entry.name)
}
export const api = {
    status: (key?: string) => json<Status>("/monitor/status", key),
    stats: (since: string) =>
        json<StatsReport>(since ? "/monitor/stats?" + new URLSearchParams({ since }) : "/monitor/stats"),
    sessions: () => json<Session[]>("/monitor/sessions"),
    deleteSession: async (id: string) =>
        (await request("/monitor/sessions/" + encodeURIComponent(id), undefined, "DELETE")).json() as Promise<{
            deleted: string
            tasks: string[]
            bytes: number
        }>,
    usage: (id: string) => json<SessionUsage>("/monitor/usage/session/" + encodeURIComponent(id)),
    replay: (id: string) => json<SessionReplay>("/monitor/replay/" + encodeURIComponent(id)),
    sessionMetadata: (id: string) => json<SessionMetadata>(sessionPath(id, "session.json")),
    sessionCompletion: (id: string) => optional(json<SessionCompletion>(sessionPath(id, "monitor.json"))),
    workspace: (id: string) => json<WorkspaceRoot[]>(sessionPath(id, "workspace")),
    listing: (path: string) => json<Listing>(path),
    recordings: () => json<Recording[]>("/monitor/recordings"),
    agents: (since: string, by: string) =>
        json<AgentsUsage>(`/monitor/usage/agents?since=${since}&by=${by}&format=json`),
    limits: (since: string) => json<Limits>(`/monitor/limits?since=${since}&format=json`),
    trace: async (kind: "log" | "exec", params: URLSearchParams) => {
        const query = new URLSearchParams(params)
        query.set("format", "json")
        const response = await request(`/monitor/${kind}?${query}`)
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
