import type { Session } from "@/api/types"
/** The time windows offered above the sessions table, counted back from now. */
export const ranges = [
    { id: "all", label: "All", seconds: null },
    { id: "1d", label: "1 day", seconds: 86400 },
    { id: "7d", label: "1 week", seconds: 7 * 86400 },
    { id: "30d", label: "1 month", seconds: 30 * 86400 },
] as const
export type RangeId = (typeof ranges)[number]["id"]
export function rangeId(value: string | null): RangeId {
    return ranges.find((range) => range.id === value)?.id ?? "all"
}
/** A session's start in seconds, or null when it was not recorded. */
export function startedAt(session: Session) {
    const parsed = session.started ? Date.parse(session.started.replace(" ", "T")) : NaN
    return Number.isNaN(parsed) ? null : parsed / 1000
}
/**
 * The sessions started within the range.
 * @param sessions every session
 * @param range the chosen window
 * @param now the current time in seconds
 */
export function inRange(sessions: Session[], range: RangeId, now: number) {
    const seconds = ranges.find((choice) => choice.id === range)?.seconds ?? null
    if (seconds == null) return sessions
    return sessions.filter((session) => {
        const start = startedAt(session)
        return start != null && start >= now - seconds
    })
}
/** The API keys of these sessions with how many each opened, most used first. */
export function keyCounts(sessions: Session[]) {
    const counts = new Map<string, number>()
    for (const session of sessions) if (session.key) counts.set(session.key, (counts.get(session.key) ?? 0) + 1)
    return [...counts]
        .map(([name, count]) => ({ name, count }))
        .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))
}
