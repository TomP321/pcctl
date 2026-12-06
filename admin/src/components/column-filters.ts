import { useState } from "react"
import type { ColumnValue } from "@/components/ColumnFilter"
import { compareValues, type SortValue } from "@/lib/sort"

/** Ranges a column's filter lists in place of its values, in their order, and the range of a row. */
export interface Ranges<T> {
    labels: string[]
    of: (row: T) => string
}

/**
 * What a column filter needs: its name, the sort value of a row, the text(s) of its cell and, for numbers and
 * dates, the ranges its filter lists in place of every value.
 */
export interface FilterColumn<T> {
    label: string
    value: (row: T) => SortValue
    text?: (row: T) => string | string[]
    ranges?: Ranges<T>
}

/** The text of a missing value, in cells and in filters. */
export const NONE = "—"

/**
 * Ranges between bounds, such as "< 30 s", "30 s – 1 min" and "≥ 4 h".
 * @param value the number of a row, null when missing
 * @param bounds the bounds, ascending
 * @param show how a bound reads
 * @param zero the label of exactly zero, when zero has its own range
 */
export function numberRanges<T>(
    value: (row: T) => number | null | undefined,
    bounds: number[],
    show: (bound: number) => string,
    zero?: string,
): Ranges<T> {
    const labels = [
        ...(zero ? [zero] : []),
        `< ${show(bounds[0])}`,
        ...bounds.slice(1).map((bound, i) => `${show(bounds[i])} – ${show(bound)}`),
        `≥ ${show(bounds[bounds.length - 1])}`,
        NONE,
    ]
    return {
        labels,
        of(row) {
            const n = value(row)
            if (n == null || !Number.isFinite(n)) return NONE
            if (zero && n === 0) return zero
            const index = bounds.findIndex((bound) => n < bound)
            return labels[(zero ? 1 : 0) + (index < 0 ? bounds.length : index)]
        },
    }
}

const seconds = (n: number) => (n < 60 ? `${n} s` : n < 3600 ? `${n / 60} min` : `${n / 3600} h`)
const thousands = (n: number) => (n >= 1e6 ? `${n / 1e6}M` : n >= 1e3 ? `${n / 1e3}k` : String(n))
const dollars = (n: number) => `$${n}`

/** Durations in seconds: under 30 s, up to a minute, 5 and 15 minutes, an hour, 4 hours, longer. */
export const durationRanges = <T>(value: (row: T) => number | null | undefined) =>
    numberRanges(value, [30, 60, 300, 900, 3600, 14400], seconds)

/** Counts such as requests or calls: none, under 10, 100, 1000, more. */
export const countRanges = <T>(value: (row: T) => number | null | undefined) =>
    numberRanges(value, [10, 100, 1000], thousands, "0")

/** Tokens: none, under 1k, 10k, 100k, 1M, more. */
export const tokenRanges = <T>(value: (row: T) => number | null | undefined) =>
    numberRanges(value, [1e3, 1e4, 1e5, 1e6], thousands, "0")

/** Costs in dollars: free, under a cent, 10 cents, a dollar, 10 dollars, more. */
export const costRanges = <T>(value: (row: T) => number | null | undefined) =>
    numberRanges(value, [0.01, 0.1, 1, 10], dollars, "$0")

/**
 * How long ago a row happened: last hour, earlier today, yesterday, this week, this month, older.
 * @param value the time of a row: epoch seconds, or a date text; null when missing
 */
export function dateRanges<T>(value: (row: T) => string | number | null | undefined): Ranges<T> {
    const labels = ["Last hour", "Earlier today", "Yesterday", "2–7 days ago", "8–30 days ago", "Older", NONE]
    return {
        labels,
        of(row) {
            const raw = value(row)
            const time = raw == null ? NaN : typeof raw === "number" ? raw * 1000 : Date.parse(raw.replace(" ", "T"))
            if (Number.isNaN(time)) return NONE
            const now = Date.now()
            const midnight = new Date(now).setHours(0, 0, 0, 0)
            const day = 86400_000
            if (now - time < 3600_000) return labels[0]
            if (time >= midnight) return labels[1]
            if (time >= midnight - day) return labels[2]
            if (time >= midnight - 7 * day) return labels[3]
            if (time >= midnight - 30 * day) return labels[4]
            return labels[5]
        },
    }
}

/**
 * The texts a row shows in a column's filter.
 * @param column the column
 * @param row the row
 * @returns several texts when the row holds several values (such as the models of a session)
 */
export function columnTexts<T>(column: FilterColumn<T>, row: T): string[] {
    if (column.text) {
        const text = column.text(row)
        return Array.isArray(text) ? (text.length ? text : [NONE]) : [text]
    }
    const value = column.value(row)
    return [value == null || value === "" ? NONE : String(value)]
}

/** The values a row shows in a column's filter: its range, or its texts. */
function filterTexts<T>(column: FilterColumn<T>, row: T): string[] {
    return column.ranges ? [column.ranges.of(row)] : columnTexts(column, row)
}

/**
 * Filters on the values of every column, as spreadsheets have.
 * @param rows every row
 * @param columns the columns that can be filtered
 * @returns the test of a row, the values of a column, the kept values and their setters
 */
export function useColumnFilters<T>(rows: T[], columns: FilterColumn<T>[]) {
    const [kept, setKept] = useState<Record<string, Set<string> | null>>({})
    const passes = (row: T, skip?: string) =>
        columns.every((column) => {
            const allowed = column.label === skip ? null : kept[column.label]
            return !allowed || filterTexts(column, row).some((text) => allowed.has(text))
        })
    // each column lists every value of every row, so that none disappears while filtering;
    // the counts are of the rows left by the other columns' filters
    function values(column: FilterColumn<T>): ColumnValue[] {
        const counts = new Map<string, { count: number; key: SortValue }>()
        const order = column.ranges?.labels
        for (const row of rows) {
            const left = passes(row, column.label) ? 1 : 0
            // ranges keep their order, a single value sorts by the column's own value (numbers as numbers),
            // several by their text
            const several = Array.isArray(column.text?.(row))
            for (const text of filterTexts(column, row)) {
                const entry = counts.get(text)
                if (entry) entry.count += left
                else
                    counts.set(text, {
                        count: left,
                        key: order ? order.indexOf(text) : several ? text : column.value(row),
                    })
            }
        }
        return [...counts]
            .sort(([, a], [, b]) => compareValues(a.key, b.key, "asc"))
            .map(([value, { count }]) => ({ value, count }))
    }
    return {
        passes: (row: T) => passes(row),
        values,
        selected: (label: string) => kept[label] ?? null,
        select: (label: string, value: Set<string> | null) => setKept({ ...kept, [label]: value }),
        active: Object.values(kept).some(Boolean),
        clear: () => setKept({}),
    }
}
