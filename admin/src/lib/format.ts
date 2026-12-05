export function duration(value: number | null | undefined) {
    if (value == null || !Number.isFinite(value)) return "—"
    const seconds = Math.max(0, Math.floor(value))
    const parts = [
        [Math.floor(seconds / 3600), "h"],
        [Math.floor(seconds / 60) % 60, "min"],
        [seconds % 60, "s"],
    ] as const
    return (
        parts
            .filter(([n]) => n > 0)
            .map(([n, unit]) => `${n} ${unit}`)
            .join(" ") || "0 s"
    )
}
export function money(value: number | null | undefined) {
    return value == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value)
}
export function count(value: number) {
    return value
        .toLocaleString(undefined, { notation: "compact", maximumFractionDigits: 1 })
        .replace(/([KMBT])$/, " $1")
}
export function bytes(value: number | null | undefined) {
    if (value == null) return "—"
    if (value < 1024) return `${value} B`
    const power = Math.min(Math.floor(Math.log(value) / Math.log(1024)), 4)
    return `${(value / 1024 ** power).toFixed(1)} ${["B", "KB", "MB", "GB", "TB"][power]}`
}
export function date(value: string | number | null | undefined) {
    if (value == null) return "—"
    const parsed = new Date(typeof value === "number" ? value * 1000 : value)
    return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleString()
}
export function tokenSum(tokens: { input: number; cache_read: number; cache_write: number; output: number }) {
    return tokens.input + tokens.cache_read + tokens.cache_write + tokens.output
}
/** A time span in its two largest units, such as "2 d 4 h" or "35 min". */
export function span(value: number) {
    const seconds = Math.max(0, Math.round(value))
    const parts = [
        [Math.floor(seconds / 86400), "d"],
        [Math.floor(seconds / 3600) % 24, "h"],
        [Math.floor(seconds / 60) % 60, "min"],
    ] as const
    const shown = parts.filter(([n]) => n > 0).slice(0, 2)
    return shown.length ? shown.map(([n, unit]) => `${n} ${unit}`).join(" ") : "less than a minute"
}
