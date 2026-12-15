import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate, useSearchParams } from "react-router"
import { api } from "@/api/client"
import type { Session } from "@/api/types"
import { Heading } from "@/app/heading"
import { QueryState, EmptyState } from "@/components/states"
import { Input } from "@/components/ui/input"
import { Badge } from "@/components/ui/badge"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { date, duration, money } from "@/lib/format"
import { Button } from "@/components/ui/button"
import { Trash2 } from "lucide-react"
import { DeleteSessions } from "./DeleteSessions"
import { inRange, keyCounts, rangeId, ranges } from "./filters"
import { SortHead } from "@/components/SortHead"
import { compareValues, nextDirection, type SortValue } from "@/lib/sort"
import { ColumnFilter } from "@/components/ColumnFilter"
import {
    costRanges,
    countRanges,
    dateRanges,
    durationRanges,
    useColumnFilters,
    type FilterColumn,
} from "@/components/column-filters"

const sortValues = {
    started: (session: Session): SortValue => (session.started ? Date.parse(session.started.replace(" ", "T")) : null),
    duration: (session: Session): SortValue => session.duration_s,
    cost: (session: Session): SortValue => session.cost_usd,
    calls: (session: Session): SortValue => session.calls,
}
const runLabel = (run: NonNullable<Session["runs"]>[number]) =>
    `${run.harness} · ${run.model ?? "unknown"} · ${run.effort ?? "—"}`
const filterColumns: FilterColumn<Session>[] = [
    { label: "Name", value: (s) => s.name ?? null },
    { label: "Started", value: sortValues.started, text: (s) => date(s.started), ranges: dateRanges((s) => s.started) },
    {
        label: "Duration",
        value: sortValues.duration,
        text: (s) => duration(s.duration_s),
        ranges: durationRanges((s) => s.duration_s),
    },
    { label: "Client", value: (s) => s.client ?? null },
    { label: "Key", value: (s) => s.key ?? null },
    { label: "Calls", value: sortValues.calls, ranges: countRanges((s) => s.calls) },
    { label: "Harness / model / effort", value: () => null, text: (s) => (s.runs ?? []).map(runLabel) },
    { label: "Cost", value: sortValues.cost, text: (s) => money(s.cost_usd), ranges: costRanges((s) => s.cost_usd) },
]
type SortKey = keyof typeof sortValues
function sortKey(value: string | null): SortKey {
    return value === "duration" || value === "cost" || value === "calls" ? value : "started"
}
export function SessionsTable({
    sessions,
    now,
    canDelete = false,
}: {
    sessions: Session[]
    now: number
    canDelete?: boolean
}) {
    const [filter, setFilter] = useState("")
    const navigate = useNavigate()
    const [params, setParams] = useSearchParams()
    const range = rangeId(params.get("range")),
        keyName = params.get("key") ?? ""
    function setParam(name: string, value: string) {
        const next = new URLSearchParams(params)
        if (value) next.set(name, value)
        else next.delete(name)
        setParams(next)
    }
    const recent = inRange(sessions, range, now),
        keys = keyCounts(recent)
    const sort = sortKey(params.get("sort"))
    const direction = params.get("dir") === "asc" ? "asc" : "desc"
    function changeSort(key: SortKey) {
        const next = new URLSearchParams(params)
        next.set("sort", key)
        next.set("dir", nextDirection(key === sort, direction))
        setParams(next)
    }
    const filters = useColumnFilters(recent, filterColumns)
    function filterOf(label: string) {
        const column = filterColumns.find((item) => item.label === label)!
        return (
            <ColumnFilter
                label={label}
                values={filters.values(column)}
                ranges={!!column.ranges}
                selected={filters.selected(label)}
                onChange={(value) => filters.select(label, value)}
            />
        )
    }
    function sortable(key: SortKey, label: string) {
        return (
            <SortHead
                label={label}
                active={sort === key}
                direction={direction}
                onSort={() => changeSort(key)}
                filter={filterOf(label)}
            />
        )
    }
    function plain(label: string) {
        return (
            <TableHead>
                <span className="inline-flex items-center gap-1">
                    {label}
                    {filterOf(label)}
                </span>
            </TableHead>
        )
    }
    const [selected, setSelected] = useState<string[]>([])
    const [deleting, setDeleting] = useState<Session[] | null>(null)
    const rows = recent
        .filter((s) => !keyName || s.key === keyName)
        .filter(filters.passes)
        .filter((s) => JSON.stringify(s).toLowerCase().includes(filter.toLowerCase()))
        .sort((a, b) => compareValues(sortValues[sort](a), sortValues[sort](b), direction))
    const eligible = rows.filter((row) => row.active === false)
    const selectedRows = sessions.filter((row) => selected.includes(row.id) && row.active === false)
    const allSelected = eligible.length > 0 && eligible.every((row) => selected.includes(row.id))
    return (
        <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-3">
                <div role="group" aria-label="Started" className="inline-flex flex-wrap rounded-lg border p-0.5">
                    {ranges.map((choice) => (
                        <Button
                            key={choice.id}
                            size="sm"
                            variant={range === choice.id ? "secondary" : "ghost"}
                            aria-pressed={range === choice.id}
                            onClick={() => setParam("range", choice.id === "all" ? "" : choice.id)}
                        >
                            {choice.label}
                        </Button>
                    ))}
                </div>
                <select
                    className="h-8 rounded-lg border border-input bg-background px-2 text-sm"
                    aria-label="API key"
                    value={keyName}
                    onChange={(event) => setParam("key", event.target.value)}
                >
                    <option value="">All keys</option>
                    {keyName && !keys.some((key) => key.name === keyName) && (
                        <option value={keyName}>{keyName} (0)</option>
                    )}
                    {keys.map((key) => (
                        <option key={key.name} value={key.name}>
                            {key.name} ({key.count})
                        </option>
                    ))}
                </select>
                <Input
                    className="max-w-sm"
                    aria-label="Filter sessions"
                    placeholder="Filter sessions…"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                />
                {filters.active && (
                    <Button size="sm" variant="ghost" onClick={filters.clear}>
                        Clear column filters
                    </Button>
                )}
            </div>
            {canDelete && selectedRows.length > 0 && (
                <div className="flex items-center gap-3 rounded-lg border p-3">
                    <span>{selectedRows.length} selected</span>
                    <Button variant="destructive" onClick={() => setDeleting(selectedRows)}>
                        <Trash2 /> Delete {selectedRows.length} {selectedRows.length === 1 ? "session" : "sessions"}
                    </Button>
                </div>
            )}
            {deleting && (
                <DeleteSessions
                    sessions={deleting}
                    onClose={() => setDeleting(null)}
                    onDeleted={(ids) => setSelected((old) => old.filter((id) => !ids.includes(id)))}
                />
            )}
            {recent.length ? (
                <div className="overflow-x-auto rounded-xl border">
                    <Table>
                        <TableHeader>
                            <TableRow>
                                {canDelete && (
                                    <TableHead>
                                        <input
                                            type="checkbox"
                                            aria-label="Select visible sessions"
                                            checked={allSelected}
                                            disabled={!eligible.length}
                                            ref={(element) => {
                                                if (element)
                                                    element.indeterminate =
                                                        !allSelected &&
                                                        eligible.some((row) => selected.includes(row.id))
                                            }}
                                            onChange={(event) =>
                                                setSelected((old) =>
                                                    event.target.checked
                                                        ? [...new Set([...old, ...eligible.map((row) => row.id)])]
                                                        : old.filter((id) => !eligible.some((row) => row.id === id)),
                                                )
                                            }
                                        />
                                    </TableHead>
                                )}
                                {plain("Name")}
                                {sortable("started", "Started")}
                                {sortable("duration", "Duration")}
                                {plain("Client")}
                                {plain("Key")}
                                {sortable("calls", "Calls")}
                                {plain("Harness / model / effort")}
                                {sortable("cost", "Cost")}
                            </TableRow>
                        </TableHeader>
                        <TableBody>
                            {!rows.length && (
                                <TableRow>
                                    <TableCell
                                        colSpan={canDelete ? 9 : 8}
                                        className="text-center text-muted-foreground"
                                    >
                                        No matching sessions.
                                    </TableCell>
                                </TableRow>
                            )}
                            {rows.map((s) => (
                                <TableRow
                                    key={s.id}
                                    className="cursor-pointer"
                                    onClick={() => navigate("/sessions/" + encodeURIComponent(s.id))}
                                >
                                    {canDelete && (
                                        <TableCell onClick={(event) => event.stopPropagation()}>
                                            <input
                                                type="checkbox"
                                                aria-label={`Select session ${s.id}`}
                                                checked={s.active === false && selected.includes(s.id)}
                                                disabled={s.active !== false}
                                                title={
                                                    s.active !== false
                                                        ? "Active sessions cannot be deleted."
                                                        : undefined
                                                }
                                                onChange={(event) =>
                                                    setSelected((old) =>
                                                        event.target.checked
                                                            ? [...old, s.id]
                                                            : old.filter((id) => id !== s.id),
                                                    )
                                                }
                                            />
                                        </TableCell>
                                    )}
                                    <TableCell>
                                        <Link
                                            className="font-medium underline-offset-4 hover:underline"
                                            to={"/sessions/" + encodeURIComponent(s.id)}
                                        >
                                            {s.name ?? s.id.slice(0, 8)}
                                        </Link>
                                        {s.active && (
                                            <Badge variant="outline" className="ml-2">
                                                Active
                                            </Badge>
                                        )}
                                        {s.name && (
                                            <div className="text-xs text-muted-foreground">{s.id.slice(0, 8)}</div>
                                        )}
                                    </TableCell>
                                    <TableCell>{date(s.started)}</TableCell>
                                    <TableCell>{duration(s.duration_s)}</TableCell>
                                    <TableCell>{s.client ?? "—"}</TableCell>
                                    <TableCell>{s.key ?? "—"}</TableCell>
                                    <TableCell>{s.calls ?? "—"}</TableCell>
                                    <TableCell>
                                        <div className="flex flex-wrap gap-1">
                                            {s.runs?.map((r, i) => (
                                                <Badge key={i} variant="secondary">
                                                    {runLabel(r)}
                                                </Badge>
                                            ))}
                                        </div>
                                    </TableCell>
                                    <TableCell>{money(s.cost_usd)}</TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                </div>
            ) : (
                <EmptyState>No matching sessions.</EmptyState>
            )}
        </div>
    )
}
export function Sessions() {
    const status = useQuery({ queryKey: ["status"], queryFn: () => api.status(), refetchInterval: 10000 })
    const query = useQuery({ queryKey: ["sessions"], queryFn: api.sessions, refetchInterval: 10000 })
    return (
        <>
            <Heading title="Sessions" description="Review each MCP client session and its recorded work." />
            <QueryState query={query}>
                {(sessions) => (
                    <SessionsTable
                        sessions={sessions}
                        now={query.dataUpdatedAt / 1000}
                        canDelete={status.data?.can_delete === true}
                    />
                )}
            </QueryState>
        </>
    )
}
