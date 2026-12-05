export type Direction = "asc" | "desc"
export type SortValue = string | number | null | undefined

export function compareValues(a: SortValue, b: SortValue, direction: Direction) {
    const missing = (value: SortValue) => value == null || (typeof value === "number" && !Number.isFinite(value))
    if (missing(a)) return missing(b) ? 0 : 1
    if (missing(b)) return -1
    const order = typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b))
    return direction === "asc" ? order : -order
}

export function nextDirection(active: boolean, direction: Direction) {
    return active && direction === "desc" ? "asc" : "desc"
}
