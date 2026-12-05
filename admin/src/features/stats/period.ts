export const presets = [
    { id: "today", label: "Today" },
    { id: "7d", label: "7 days" },
    { id: "30d", label: "30 days" },
    { id: "month", label: "This month" },
    { id: "last-month", label: "Last month" },
    { id: "all", label: "All time" },
    { id: "custom", label: "Custom" },
] as const
export type Preset = (typeof presets)[number]["id"]
export interface Period {
    preset: Preset
    from: string
    to: string
}

export function isoDate(day: Date) {
    const month = String(day.getMonth() + 1).padStart(2, "0")
    return `${day.getFullYear()}-${month}-${String(day.getDate()).padStart(2, "0")}`
}
function shifted(day: Date, days: number) {
    return new Date(day.getFullYear(), day.getMonth(), day.getDate() + days)
}
function parsed(value: string) {
    const [year, month, day] = value.split("-").map(Number)
    return new Date(year, month - 1, day)
}

/** The first and last day (inclusive, local time) of a period; empty strings mean unbounded. */
export function bounds(period: Period, now = new Date()): { from: string; to: string } {
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
    switch (period.preset) {
        case "today":
            return { from: isoDate(today), to: isoDate(today) }
        case "7d":
            return { from: isoDate(shifted(today, -6)), to: isoDate(today) }
        case "30d":
            return { from: isoDate(shifted(today, -29)), to: isoDate(today) }
        case "month":
            return { from: isoDate(new Date(today.getFullYear(), today.getMonth(), 1)), to: isoDate(today) }
        case "last-month":
            return {
                from: isoDate(new Date(today.getFullYear(), today.getMonth() - 1, 1)),
                to: isoDate(new Date(today.getFullYear(), today.getMonth(), 0)),
            }
        case "all":
            return { from: "", to: "" }
        case "custom":
            return { from: period.from, to: period.to }
    }
}

/** The monitor query: since the first day, until the day after the last one (exclusive). */
export function statsQuery(period: Period, keys: string[], now = new Date()) {
    const { from, to } = bounds(period, now)
    const query = new URLSearchParams()
    if (from) query.set("since", from)
    if (to) query.set("until", isoDate(shifted(parsed(to), 1)))
    for (const key of keys) query.append("key", key)
    return query
}

export function periodLabel(period: Period, now = new Date()) {
    const { from, to } = bounds(period, now)
    const format = (value: string) =>
        parsed(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })
    if (!from && !to) return "All recorded sessions"
    if (from && to) return from === to ? format(from) : `${format(from)} – ${format(to)}`
    return from ? `From ${format(from)}` : `Until ${format(to)}`
}

export function readPeriod(search: URLSearchParams): Period {
    const from = search.get("from") ?? ""
    const to = search.get("to") ?? ""
    if (from || to) return { preset: "custom", from, to }
    const range = search.get("range")
    const preset = presets.find((item) => item.id === range)?.id ?? "30d"
    return { preset, from: "", to: "" }
}

export function writePeriod(search: URLSearchParams, period: Period) {
    const next = new URLSearchParams(search)
    for (const name of ["range", "from", "to"]) next.delete(name)
    if (period.preset === "custom") {
        if (period.from) next.set("from", period.from)
        if (period.to) next.set("to", period.to)
    } else if (period.preset !== "30d") next.set("range", period.preset)
    return next
}
