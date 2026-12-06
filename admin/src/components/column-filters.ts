import { useState } from "react"
import type { ColumnValue } from "@/components/ColumnFilter"
import { compareValues, type SortValue } from "@/lib/sort"

/** What a column filter needs: its name, the sort value of a row and the text(s) its filter lists. */
export interface FilterColumn<T> {
    label: string
    value: (row: T) => SortValue
    text?: (row: T) => string | string[]
}

/** The text of a missing value, in cells and in filters. */
export const NONE = "—"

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
            return !allowed || columnTexts(column, row).some((text) => allowed.has(text))
        })
    // each column lists the values left by the other columns' filters
    function values(column: FilterColumn<T>): ColumnValue[] {
        const counts = new Map<string, { count: number; key: SortValue }>()
        for (const row of rows) {
            if (!passes(row, column.label)) continue
            // a single value sorts by the column's own value (numbers as numbers), several by their text
            const several = Array.isArray(column.text?.(row))
            for (const text of columnTexts(column, row)) {
                const entry = counts.get(text)
                if (entry) entry.count += 1
                else counts.set(text, { count: 1, key: several ? text : column.value(row) })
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
