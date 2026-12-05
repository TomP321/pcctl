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
export function SessionsTable({ sessions }: { sessions: Session[] }) {
    const [filter, setFilter] = useState("")
    const navigate = useNavigate()
    const rows = sessions
        .filter((s) => JSON.stringify(s).toLowerCase().includes(filter.toLowerCase()))
        .sort((a, b) => (b.started ?? "").localeCompare(a.started ?? ""))
    return (
        <div className="space-y-4">
            <Input
                className="max-w-sm"
                aria-label="Filter sessions"
                placeholder="Filter sessions…"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
            />
            {rows.length ? (
                <div className="overflow-x-auto rounded-xl border">
                    <Table>
                        <TableHeader>
                            <TableRow>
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
    const query = useQuery({ queryKey: ["sessions"], queryFn: api.sessions, refetchInterval: 10000 })
    return (
        <>
            <Heading title="Sessions" description="Review each MCP client session and its recorded work." />
            <QueryState query={query}>{(sessions) => <SessionsTable sessions={sessions} />}</QueryState>
        </>
    )
}
