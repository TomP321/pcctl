import type { LimitWindow, Limits } from "@/api/types"
/** A subscription window as it stands now, from its latest reading. */
export interface WindowNow {
    agent: string
    window: string
    left: number | null
    used: number | null
    resetsAt: number | null
    resetAt: number | null
    readAt: number
    periodUsed: number | null
}
const agents: Record<string, string> = { claude: "Claude Code", codex: "Codex", opencode: "OpenCode" }
const windows: Record<string, string> = { five_hour: "5-hour window", seven_day: "Weekly" }
/** Readings older than this may no longer match the account. */
export const STALE_AFTER = 3600
export function agentLabel(agent: string) {
    return agents[agent] ?? agent
}
export function windowLabel(window: string) {
    return windows[window] ?? window.replaceAll("_", " ")
}
/**
 * The windows of every agent, with what is left now.
 * @param current limits read over a long period, for the latest reading of each window
 * @param period limits of the selected period, for the share used in it
 * @param now the current time in seconds
 */
export function windowsNow(current: Limits, period: Limits | undefined, now: number): WindowNow[] {
    return Object.entries(current.summary).flatMap(([agent, byWindow]) =>
        Object.entries(byWindow).map(([window, w]: [string, LimitWindow]) => {
            // after a reset the account may have been used outside the sandbox, so the share is unknown
            const reset = w.resets_at != null && w.resets_at <= now
            return {
                agent,
                window,
                used: reset ? null : w.used_pct,
                left: reset ? null : Math.max(0, 100 - w.used_pct),
                resetsAt: reset ? null : w.resets_at,
                resetAt: reset ? w.resets_at : null,
                readAt: w.at,
                periodUsed: period?.summary[agent]?.[window]?.period_used ?? null,
            }
        }),
    )
}
