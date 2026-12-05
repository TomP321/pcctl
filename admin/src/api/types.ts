export interface RunIdentity {
    harness: "claude-code" | "codex"
    model: string | null
    effort: string | null
}
export interface Session {
    id: string
    client: string | null
    key: string | null
    started: string | null
    last: string | null
    calls: number | null
    video: boolean
    active?: boolean
    duration_s?: number | null
    cost_usd?: number | null
    runs?: RunIdentity[]
}
export interface Tokens {
    input: number
    cache_read: number
    cache_write: number
    output: number
}
export interface Total {
    duration_s: number
    requests: number
    tokens: Tokens
    cost_usd: number | null
}
export interface Run extends RunIdentity, Total {
    task: string | null
    started: string
    ended: string
}
export interface SessionUsage {
    session: string
    client: string | null
    key: string | null
    started: string
    last: string
    duration_s: number
    calls: Record<string, number>
    runs: Run[]
    total: Total
}
export interface Entry {
    name: string
    dir: boolean
    size: number | null
}
export interface Listing {
    path: string
    entries: Entry[]
}
export interface Recording {
    path: string
    bytes: number
    modified: string
}
export interface Status {
    can_delete?: boolean
    started: number
    now: number
    videos: number
    sources: Record<string, { lines_copied: number; last_line: number | null }>
    recording: { alive: boolean | null; last_frame: number | null; headless?: boolean; note?: string }
    store: { path: string; free_gb: number }
    agents?: { records: number; files: number }
    task_containers?: { known: number; followed: string[] }
}
export interface AgentRow extends Tokens {
    agent: "claude" | "codex"
    session: string | null
    model: string | null
    requests: number
    cost_usd: number | null
    priced: boolean
    first: number
    last: number
    tokens: number
}
export interface AgentsUsage {
    rows: AgentRow[]
    limits: Record<string, { at: number } & Record<string, unknown>>
}
export interface LimitWindow {
    start: number | null
    start_resets: number | null
    first_in_period?: number
    used_pct: number
    resets_at: number | null
    at: number
    period_used: number | null
}
export interface Limits {
    summary: Record<string, Record<string, LimitWindow>>
    readings: ({ t: number; agent: string } & Record<string, unknown>)[]
}
export interface JournalEntry {
    t: number
    op: string
    agent?: string
    key?: string
    d?: unknown
    [field: string]: unknown
}
export interface ExecEntry {
    t: number
    pid: number
    ppid: number
    uid: number
    cwd: string
    cmd: string
}
export interface ReplaySegment {
    start: number
    offset: number
    duration: number
}
export interface ReplayVideo {
    name: string
    path: string
    task: string | null
    segments: ReplaySegment[]
}
export interface ReplayEvent {
    t: number
    ms: number | null
    task: string | null
    source: "journal" | "exec" | "call"
    op: string
    agent: string | null
    text: string
    error: string | null
    d?: Record<string, unknown>
}
export interface SessionReplay {
    session: string
    videos: ReplayVideo[]
    events: ReplayEvent[]
}
export interface SessionMetadata {
    started: number
    last: number
    ended?: number
    busy?: number
}
export interface SessionCompletion {
    for_last: number
    video: "done" | "none" | "pending"
}

export type WorkspaceRoot = {
    name: string
    kind: "task" | "session"
    path: string
    size: number
    files: number
}

export interface StatsGroup {
    sessions: number
    runs: number
    cost_usd: number
    avg_cost_per_session: number
}
export interface ModelStats extends StatsGroup {
    harness: string
    model: string | null
    requests: number
    tokens: Tokens
    avg_duration_s: number
    efforts: Record<string, number>
    share_of_cost: number
    cost_unknown_runs: number
}
export interface DayStats {
    date: string
    sessions: number
    cost_usd: number
    duration_s: number
}
export interface TopSession {
    id: string
    started: string
    cost_usd: number
    duration_s: number
    models: string[]
}
export interface StatsReport {
    since: string | null
    until: string | null
    key: string[] | null
    keys: { name: string; sessions: number }[]
    sessions: number
    prices: { updated: string; pending: number }
    sessions_without_usage: number
    total: Omit<Total, "cost_usd"> & {
        cost_usd: number
        avg_cost_per_session: number
        avg_duration_s: number
    }
    models: ModelStats[]
    harnesses: (StatsGroup & { harness: string })[]
    days: DayStats[]
    top_sessions: { by_cost: TopSession[]; by_duration: TopSession[] }
}

export const keyTypes = {
    mcp: { label: "Sandbox (MCP)", description: "Opens the sandbox to an MCP client: tools, files, monitor." },
    api: { label: "API", description: "Calls the backend's /api/v1 endpoints only; no access to the sandbox." },
} as const
export type KeyType = keyof typeof keyTypes
export interface ApiKey {
    id: number
    name: string
    type: KeyType
    enabled: boolean
    allowed_ips: string[]
    created: number
    last_used: number | null
    preview: string
}
export interface CreatedKey {
    key: ApiKey
    value: string
}
export interface AdminUser {
    id: number
    username: string
    enabled: boolean
    created: number
    last_login: number | null
}

export type PriceField = "input" | "output" | "cache_read" | "cache_write_5m" | "cache_write_1h"
export type ModelPrice = { model: string } & Record<PriceField, number | null>
export type PriceTable = { updated: string | null; source: string; models: ModelPrice[] }
export type PriceReport = {
    changed: boolean
    updated: string | null
    added: string[]
    changed_models: { model: string; fields: Record<string, [number | null, number | null]> }[]
    kept: string[]
}
