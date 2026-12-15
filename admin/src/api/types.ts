export interface RunIdentity {
    harness: "claude-code" | "codex" | "opencode"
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
    /** The name given in the admin, absent when the session has none. */
    name?: string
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
    agent: "claude" | "codex" | "opencode"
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
/** What each agent answered when asked for its limits now: the error says why it gave no window. */
export interface LimitsRefresh {
    agents: Record<string, { windows: Record<string, unknown>; error: string | null }>
}
/** One HTTP request a program made from a sandbox container, or a tunnel that was not read. */
export interface RequestRow {
    id: string
    machine: string
    t: number
    ms: number
    kind: "http" | "tunnel"
    method: string | null
    scheme: string | null
    host: string
    port: number
    path: string | null
    status: number | null
    program: string | null
    pid: number | null
    request_size: number | null
    response_size: number | null
    upgraded?: string
    sent?: number
    received?: number
    reason?: string
    error?: string
}
/** A message of a request: its headers, and the first bytes of its body as text or base64. */
export interface RequestMessage {
    headers: [string, string][]
    size: number
    text?: string
    base64?: string
    clipped?: boolean
    coding?: string
}
export interface RequestDetail extends RequestRow {
    command?: string
    request?: RequestMessage
    response?: RequestMessage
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
export interface StatsSession {
    id: string
    started: string
    key: string
    cost_usd: number
    cost_unknown_runs: number
    duration_s: number
    requests: number
    tokens: Tokens
    models: string[]
    harnesses: string[]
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
    session_list: StatsSession[]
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

export type AgentName = "claude" | "codex" | "opencode"
export type LoginMethod = "subscription" | "api-key" | "endpoint" | "none"
export type StoredSecret = { set: boolean; hint: string | null }
/** A model the admin can choose: offered by the agent's account, or known to this release. */
export type ModelChoice = { model: string; label: string | null; description: string | null; offered: boolean }
/** One agent's stored account; only an agent with an endpoint (OpenCode) has base_url and context. */
export type AgentAccount = {
    login: LoginMethod
    model: string
    effort: string
    base_url?: string
    context?: number
    secrets: Record<string, StoredSecret>
    choices?: ModelChoice[]
}
/** How an agent logs in: a browser login stored in the home, or what the admin set. */
export type ReportedMethod = "browser" | "token" | "api-key" | "auth-json" | "endpoint" | "none"
export type OfferedModel = { model: string; label: string | null; description: string | null; priority?: number | null }
/** What the sandbox says about an agent's login, version and models. */
export type AgentReport = {
    version: string | null
    method: ReportedMethod
    source: "admin" | "home" | null
    logged_in: boolean
    auth: string | null
    email: string | null
    organization: string | null
    plan: string | null
    expires: string | null
    plan_until: string | null
    logged_in_at: string | null
    stored: string | null
    model: string | null
    effort: string | null
    models: OfferedModel[]
    base_url?: string | null
}
/** The report of an image older than an agent has no entry for it. */
export type AccountReport = {
    agents: Partial<Record<AgentName, AgentReport>>
    autonomous: boolean
    lines: string[]
    checked: string
}
export type Accounts = {
    autonomous: boolean
    agents: Record<AgentName, AgentAccount>
    status: string[] | null
    report?: AccountReport | null
    status_error: string | null
}
export type SoftwareVersion = { name: string; installed: string | null; available: string | null; update: boolean }
export type UpdateSuggestion = {
    kind: "image" | "agent" | "model"
    title: string
    detail: string
    agent: AgentName | null
    model: string | null
    command: string | null
}
export type Updates = {
    checked: string
    software: SoftwareVersion[]
    suggestions: UpdateSuggestion[]
    errors: string[]
}
/** A secret left out is kept; "" clears it. */
export type AgentAccountChange = {
    login?: LoginMethod
    model?: string
    effort?: string
    base_url?: string
    context?: number
    secrets?: Record<string, string>
}
export type AccountsChange = { autonomous?: boolean } & Partial<Record<AgentName, AgentAccountChange>>
export type LoginState = "running" | "succeeded" | "failed" | "cancelled"
export type AccountLogin = {
    agent: AgentName
    state: LoginState
    output: string
    url: string | null
    code: string | null
    exit: number | null
}
