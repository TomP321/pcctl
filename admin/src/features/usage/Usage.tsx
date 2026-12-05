import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { api } from "@/api/client"
import type { AgentRow } from "@/api/types"
import { Heading } from "@/app/heading"
import { QueryState, EmptyState } from "@/components/states"
import { Table, TableBody, TableCell, TableHeader, TableHead, TableRow } from "@/components/ui/table"
import { count, date, duration, money } from "@/lib/format"
function UsageTable({ rows, by }: { rows: AgentRow[]; by: string }) {
    if (!rows.length) return <EmptyState>No requests in this period.</EmptyState>
    return (
        <div className="space-y-3">
            <div className="flex flex-wrap gap-4 rounded-lg border p-4 text-sm">
                <strong>
                    {duration(Math.max(...rows.map((r) => r.last)) - Math.min(...rows.map((r) => r.first)))} recorded
                    span
                </strong>
                <strong>{rows.reduce((n, r) => n + r.requests, 0)} requests</strong>
                <strong>{count(rows.reduce((n, r) => n + r.tokens, 0))} tokens</strong>
                <strong>
                    {money(rows.reduce((n, r) => n + (r.cost_usd ?? 0), 0))} estimated
                    {rows.some((r) => r.cost_usd === null) ? " (priced models only)" : ""}
                </strong>
            </div>
            <div className="overflow-x-auto rounded-lg border">
                <Table>
                    <TableHeader>
                        <TableRow>
                            {[
                                "Harness",
                                "Model",
                                ...(by === "session" ? ["Session"] : []),
                                "Started",
                                "Duration",
                                "Requests",
                                "Input",
                                "Cache read",
                                "Cache write",
                                "Output",
                                "Cost",
                            ].map((h) => (
                                <TableHead key={h}>{h}</TableHead>
                            ))}
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {rows.map((r, i) => (
                            <TableRow key={i}>
                                <TableCell>{r.agent === "claude" ? "claude-code" : r.agent}</TableCell>
                                <TableCell>{r.model ?? "—"}</TableCell>
                                {by === "session" && <TableCell>{r.session ?? "—"}</TableCell>}
                                <TableCell>{date(r.first)}</TableCell>
                                <TableCell>{duration(r.last - r.first)}</TableCell>
                                <TableCell>{r.requests}</TableCell>
                                <TableCell>{count(r.input)}</TableCell>
                                <TableCell>{count(r.cache_read)}</TableCell>
                                <TableCell>{count(r.cache_write)}</TableCell>
                                <TableCell>{count(r.output)}</TableCell>
                                <TableCell>{money(r.cost_usd)}</TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            </div>
        </div>
    )
}
export function Usage() {
    const [since, setSince] = useState("1d"),
        [by, setBy] = useState("session")
    const agents = useQuery({
        queryKey: ["agents", since, by],
        queryFn: () => api.agents(since, by),
        refetchInterval: 10000,
    })
    const limits = useQuery({ queryKey: ["limits", since], queryFn: () => api.limits(since), refetchInterval: 10000 })
    return (
        <>
            <Heading title="Usage" description="Model requests, token consumption and estimated API cost.">
                <div className="flex gap-2">
                    <select
                        className="rounded-md border bg-background p-2 text-sm"
                        aria-label="Period"
                        value={since}
                        onChange={(e) => setSince(e.target.value)}
                    >
                        {["1h", "1d", "7d", "30d"].map((p) => (
                            <option key={p}>{p}</option>
                        ))}
                    </select>
                    <select
                        className="rounded-md border bg-background p-2 text-sm"
                        aria-label="Group by"
                        value={by}
                        onChange={(e) => setBy(e.target.value)}
                    >
                        <option value="session">By session</option>
                        <option value="model">By model</option>
                    </select>
                </div>
            </Heading>
            <QueryState query={agents}>{(v) => <UsageTable rows={v.rows} by={by} />}</QueryState>
            <h2 className="text-lg font-semibold">Subscription limits</h2>
            <QueryState query={limits}>
                {(v) =>
                    Object.keys(v.summary).length ? (
                        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                            {Object.entries(v.summary).flatMap(([agent, windows]) =>
                                Object.entries(windows).map(([window, w]) => (
                                    <div key={agent + window} className="space-y-2 rounded-lg border p-4">
                                        <p className="text-sm font-medium">
                                            {agent} · {window.replaceAll("_", " ")}
                                        </p>
                                        <div className="text-xl font-semibold">{w.used_pct}% used</div>
                                        <progress
                                            className="w-full accent-primary"
                                            max={100}
                                            value={w.used_pct}
                                            aria-label={agent + " " + window}
                                        />
                                        <p className="text-xs text-muted-foreground">
                                            Resets {date(w.resets_at)} · Period {w.period_used ?? "—"}%
                                        </p>
                                    </div>
                                )),
                            )}
                        </div>
                    ) : (
                        <EmptyState>No subscription readings.</EmptyState>
                    )
                }
            </QueryState>
        </>
    )
}
