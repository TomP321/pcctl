import { useState, type ReactNode } from "react"
import { ColumnFilter } from "@/components/ColumnFilter"
import { columnTexts, NONE, useColumnFilters, type FilterColumn } from "@/components/column-filters"
import { SortHead } from "@/components/SortHead"
import { EmptyState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table"
import { compareValues, nextDirection, type Direction } from "@/lib/sort"

/**
 * A column: its sort value, how its cell looks when that differs from the value, and the text its filter lists
 * (several texts when a row holds several values, such as the models of a session).
 */
export interface Column<T> extends FilterColumn<T> {
    cell?: (row: T) => ReactNode
}

/**
 * A table whose rows can be filtered by text and by the values of every column, and sorted by any column.
 * The summary, when given, describes the rows left by the filters.
 */
export function FilterTable<T>({
    name,
    rows,
    columns,
    rowKey,
    sort: initialSort,
    summary,
    empty,
}: {
    name: string
    rows: T[]
    columns: Column<T>[]
    rowKey: (row: T) => string
    sort: { label: string; direction: Direction }
    summary?: (rows: T[]) => ReactNode
    empty: string
}) {
    const [search, setSearch] = useState("")
    const needle = search.trim().toLowerCase()
    const filters = useColumnFilters(rows, columns)
    const [sort, setSort] = useState(initialSort.label)
    const [direction, setDirection] = useState<Direction>(initialSort.direction)
    const matchesSearch = (row: T) =>
        !needle ||
        columns.some((column) => columnTexts(column, row).some((text) => text.toLowerCase().includes(needle)))
    const value = (columns.find((column) => column.label === sort) ?? columns[0]).value
    const shown = rows
        .filter((row) => filters.passes(row) && matchesSearch(row))
        .sort((a, b) => compareValues(value(a), value(b), direction))
    const filtering = !!needle || filters.active
    if (!rows.length) return <EmptyState>{empty}</EmptyState>
    return (
        <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
                <Input
                    className="max-w-xs"
                    aria-label={`Filter ${name}`}
                    placeholder={`Filter ${name}…`}
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                />
                <span className="text-sm text-muted-foreground">
                    {shown.length === rows.length
                        ? `${rows.length} ${name}`
                        : `${shown.length} of ${rows.length} ${name}`}
                </span>
                {filtering && (
                    <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                            setSearch("")
                            filters.clear()
                        }}
                    >
                        Clear filters
                    </Button>
                )}
            </div>
            {summary?.(shown)}
            <div className="max-h-[36rem] overflow-auto rounded-lg border">
                <Table>
                    <TableHeader className="sticky top-0 z-10 bg-background">
                        <TableRow>
                            {columns.map((column) => (
                                <SortHead
                                    key={column.label}
                                    label={column.label}
                                    active={sort === column.label}
                                    direction={direction}
                                    onSort={() => {
                                        setDirection(nextDirection(sort === column.label, direction))
                                        setSort(column.label)
                                    }}
                                    filter={
                                        <ColumnFilter
                                            label={column.label}
                                            values={filters.values(column)}
                                            ranges={!!column.ranges}
                                            selected={filters.selected(column.label)}
                                            onChange={(selected) => filters.select(column.label, selected)}
                                        />
                                    }
                                />
                            ))}
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {shown.length ? (
                            shown.map((row) => (
                                <TableRow key={rowKey(row)}>
                                    {columns.map((column) => (
                                        <TableCell key={column.label}>
                                            {column.cell ? column.cell(row) : (column.value(row) ?? NONE)}
                                        </TableCell>
                                    ))}
                                </TableRow>
                            ))
                        ) : (
                            <TableRow>
                                <TableCell colSpan={columns.length} className="text-center text-muted-foreground">
                                    No {name} match the filters.
                                </TableCell>
                            </TableRow>
                        )}
                    </TableBody>
                </Table>
            </div>
        </div>
    )
}
