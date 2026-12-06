import { useMemo, useState, type ReactNode } from "react"
import { SortHead } from "@/components/SortHead"
import { EmptyState } from "@/components/states"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table"
import { compareValues, nextDirection, type Direction, type SortValue } from "@/lib/sort"

/** A column: its sort value, and how its cell looks when that differs from the value. */
export interface Column<T> {
    label: string
    value: (row: T) => SortValue
    cell?: (row: T) => ReactNode
}

/** A select above the table that keeps the rows with one value (a row may have several). */
export interface Choice<T> {
    label: string
    value: (row: T) => string | string[] | null
}

function values<T>(choice: Choice<T>, row: T) {
    const value = choice.value(row)
    return value == null ? [] : Array.isArray(value) ? value : [value]
}

/**
 * A table whose rows can be filtered by text and by the values of some columns, and sorted by any column.
 * The summary, when given, describes the rows left by the filters.
 */
export function FilterTable<T>({
    name,
    rows,
    columns,
    rowKey,
    choices = [],
    sort: initialSort,
    summary,
    empty,
}: {
    name: string
    rows: T[]
    columns: Column<T>[]
    rowKey: (row: T) => string
    choices?: Choice<T>[]
    sort: { label: string; direction: Direction }
    summary?: (rows: T[]) => ReactNode
    empty: string
}) {
    const [text, setText] = useState("")
    const [picked, setPicked] = useState<Record<string, string>>({})
    const [sort, setSort] = useState(initialSort.label)
    const [direction, setDirection] = useState<Direction>(initialSort.direction)
    const options = useMemo(
        () =>
            choices.map((choice) =>
                [...new Set(rows.flatMap((row) => values(choice, row)))].sort((a, b) => a.localeCompare(b)),
            ),
        [choices, rows],
    )
    const needle = text.trim().toLowerCase()
    const value = (columns.find((column) => column.label === sort) ?? columns[0]).value
    const shown = rows
        .filter((row) =>
            choices.every((choice) => !picked[choice.label] || values(choice, row).includes(picked[choice.label])),
        )
        .filter(
            (row) =>
                !needle ||
                columns.some((column) =>
                    String(column.value(row) ?? "")
                        .toLowerCase()
                        .includes(needle),
                ) ||
                choices.some((choice) => values(choice, row).some((item) => item.toLowerCase().includes(needle))),
        )
        .sort((a, b) => compareValues(value(a), value(b), direction))
    if (!rows.length) return <EmptyState>{empty}</EmptyState>
    return (
        <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
                <Input
                    className="max-w-xs"
                    aria-label={`Filter ${name}`}
                    placeholder={`Filter ${name}…`}
                    value={text}
                    onChange={(event) => setText(event.target.value)}
                />
                {choices.map((choice, index) => (
                    <select
                        key={choice.label}
                        className="h-9 rounded-md border bg-background px-2 text-sm"
                        aria-label={choice.label}
                        value={picked[choice.label] ?? ""}
                        onChange={(event) => setPicked({ ...picked, [choice.label]: event.target.value })}
                    >
                        <option value="">All {choice.label.toLowerCase()}s</option>
                        {options[index].map((option) => (
                            <option key={option} value={option}>
                                {option}
                            </option>
                        ))}
                    </select>
                ))}
                <span className="text-sm text-muted-foreground">
                    {shown.length === rows.length
                        ? `${rows.length} ${name}`
                        : `${shown.length} of ${rows.length} ${name}`}
                </span>
            </div>
            {summary?.(shown)}
            {shown.length ? (
                <div className="max-h-[36rem] overflow-auto rounded-lg border">
                    <Table>
                        <TableHeader className="sticky top-0 z-10 bg-background">
                            <TableRow>
                                {columns.map(({ label }) => (
                                    <SortHead
                                        key={label}
                                        label={label}
                                        active={sort === label}
                                        direction={direction}
                                        onSort={() => {
                                            setDirection(nextDirection(sort === label, direction))
                                            setSort(label)
                                        }}
                                    />
                                ))}
                            </TableRow>
                        </TableHeader>
                        <TableBody>
                            {shown.map((row) => (
                                <TableRow key={rowKey(row)}>
                                    {columns.map((column) => (
                                        <TableCell key={column.label}>
                                            {column.cell ? column.cell(row) : (column.value(row) ?? "—")}
                                        </TableCell>
                                    ))}
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                </div>
            ) : (
                <EmptyState>No {name} match the filters.</EmptyState>
            )}
        </div>
    )
}
