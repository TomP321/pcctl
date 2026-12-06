import { useState } from "react"
import type { ModelStats } from "@/api/types"
import { SortHead } from "@/components/SortHead"
import { Badge } from "@/components/ui/badge"
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table"
import { EmptyState } from "@/components/states"
import { count, duration, money } from "@/lib/format"
import { compareValues, nextDirection, type Direction, type SortValue } from "@/lib/sort"

function efforts(model: ModelStats) {
    return Object.entries(model.efforts)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([effort, runs]) => `${effort} (${runs})`)
        .join(", ")
}

const columns: { label: string; value: (model: ModelStats) => SortValue }[] = [
    { label: "Harness", value: (m) => m.harness },
    { label: "Model", value: (m) => m.model },
    { label: "Sessions", value: (m) => m.sessions },
    { label: "Runs", value: (m) => m.runs },
    { label: "Requests", value: (m) => m.requests },
    { label: "Input", value: (m) => m.tokens.input },
    { label: "Output", value: (m) => m.tokens.output },
    { label: "Cache read", value: (m) => m.tokens.cache_read },
    { label: "Cache write", value: (m) => m.tokens.cache_write },
    { label: "Cost", value: (m) => m.cost_usd },
    { label: "Share of cost", value: (m) => m.share_of_cost },
    { label: "Avg. cost / session", value: (m) => m.avg_cost_per_session },
    { label: "Avg. duration / run", value: (m) => m.avg_duration_s },
    { label: "Efforts", value: efforts },
]

export function Models({ models }: { models: ModelStats[] }) {
    const [sort, setSort] = useState("Cost")
    const [direction, setDirection] = useState<Direction>("desc")
    const value = (columns.find((column) => column.label === sort) ?? columns[0]).value
    const rows = [...models].sort((a, b) => compareValues(value(a), value(b), direction) || b.runs - a.runs)
    return (
        <section className="space-y-3">
            <h2 className="text-lg font-semibold">Models</h2>
            {rows.length === 0 ? (
                <EmptyState>No model runs in this period.</EmptyState>
            ) : (
                <div className="overflow-hidden rounded-xl border">
                    <Table>
                        <TableHeader>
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
                            {rows.map((model) => (
                                <TableRow key={JSON.stringify([model.harness, model.model])}>
                                    <TableCell>
                                        <Badge variant="secondary">{model.harness}</Badge>
                                    </TableCell>
                                    <TableCell className="font-medium">{model.model ?? "unknown"}</TableCell>
                                    <TableCell>{count(model.sessions)}</TableCell>
                                    <TableCell>{count(model.runs)}</TableCell>
                                    <TableCell>{count(model.requests)}</TableCell>
                                    <TableCell>{count(model.tokens.input)}</TableCell>
                                    <TableCell>{count(model.tokens.output)}</TableCell>
                                    <TableCell>{count(model.tokens.cache_read)}</TableCell>
                                    <TableCell>{count(model.tokens.cache_write)}</TableCell>
                                    <TableCell>
                                        {money(model.cost_usd)}
                                        {model.cost_unknown_runs > 0 && (
                                            <div className="text-xs text-muted-foreground">
                                                {model.cost_unknown_runs} unpriced
                                            </div>
                                        )}
                                    </TableCell>
                                    <TableCell>
                                        <div className="flex items-center gap-2">
                                            <div className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
                                                <div
                                                    className="h-full bg-primary"
                                                    style={{ width: `${model.share_of_cost * 100}%` }}
                                                />
                                            </div>
                                            <span>{(model.share_of_cost * 100).toFixed(1)}%</span>
                                        </div>
                                    </TableCell>
                                    <TableCell>{money(model.avg_cost_per_session)}</TableCell>
                                    <TableCell>{duration(model.avg_duration_s)}</TableCell>
                                    <TableCell>{efforts(model) || "—"}</TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                </div>
            )}
        </section>
    )
}
