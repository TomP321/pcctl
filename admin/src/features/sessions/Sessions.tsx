import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "react-router"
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
export function SessionsTable({ sessions, canDelete = false }: { sessions: Session[]; canDelete?: boolean }) {
    const [filter, setFilter] = useState("")
    const navigate = useNavigate()
    const [selected, setSelected] = useState<string[]>([])
    const [deleting, setDeleting] = useState<Session[] | null>(null)
    const rows = sessions
        .filter((s) => JSON.stringify(s).toLowerCase().includes(filter.toLowerCase()))
        .sort((a, b) => (b.started ?? "").localeCompare(a.started ?? ""))
    const eligible = rows.filter((row) => row.active === false)
    const selectedRows = sessions.filter((row) => selected.includes(row.id) && row.active === false)
    const allSelected = eligible.length > 0 && eligible.every((row) => selected.includes(row.id))
    return (
        <div className="space-y-4">
            <Input
                className="max-w-sm"
                aria-label="Filter sessions"
                placeholder="Filter sessions…"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
            />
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
            {rows.length ? (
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
                                {[
                                    "Started",
                                    "Duration",
                                    "Client",
                                    "Key",
                                    "Calls",
                                    "Harness / model / effort",
                                    "Cost",
                                ].map((h) => (
                                    <TableHead key={h}>{h}</TableHead>
                                ))}
                            </TableRow>
                        </TableHeader>
                        <TableBody>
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
                                            {date(s.started)}
                                        </Link>
                                        <div className="text-xs text-muted-foreground">{s.id.slice(0, 8)}</div>
                                    </TableCell>
                                    <TableCell>{duration(s.duration_s)}</TableCell>
                                    <TableCell>{s.client ?? "—"}</TableCell>
                                    <TableCell>{s.key ?? "—"}</TableCell>
                                    <TableCell>{s.calls}</TableCell>
                                    <TableCell>
                                        <div className="flex flex-wrap gap-1">
                                            {s.runs?.map((r, i) => (
                                                <Badge key={i} variant="secondary">
                                                    {r.harness} · {r.model ?? "unknown"} · {r.effort ?? "—"}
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
                {(sessions) => <SessionsTable sessions={sessions} canDelete={status.data?.can_delete === true} />}
            </QueryState>
        </>
    )
}
