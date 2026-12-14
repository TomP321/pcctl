import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { api } from "@/api/client"
import type { AgentRow } from "@/api/types"
import { Heading } from "@/app/heading"
import { Link } from "react-router"
import { QueryState } from "@/components/states"
import { FilterTable, type Column } from "@/components/FilterTable"
import { costRanges, countRanges, dateRanges, durationRanges, tokenRanges } from "@/components/column-filters"
import { count, date, duration, money } from "@/lib/format"
import { CurrentLimits, RefreshLimits } from "./Limits"
const harness = (r: AgentRow) => (r.agent === "claude" ? "claude-code" : r.agent)

function columns(by: string): Column<AgentRow>[] {
    return [
        { label: "Harness", value: harness },
        { label: "Model", value: (r) => r.model },
        ...(by === "session"
            ? [
                  {
                      label: "Session",
                      value: (r: AgentRow) => r.session,
                      cell: (r: AgentRow) =>
                          r.session ? (
                              <Link
                                  className="underline-offset-4 hover:underline"
                                  to={"/sessions/" + encodeURIComponent(r.session)}
                              >
                                  {r.session}
                              </Link>
                          ) : (
                              "—"
                          ),
                  },
              ]
            : []),
        {
            label: "Started",
            value: (r) => r.first,
            cell: (r) => date(r.first),
            text: (r) => date(r.first),
            ranges: dateRanges((r) => r.first),
        },
        {
            label: "Duration",
            value: (r) => r.last - r.first,
            cell: (r) => duration(r.last - r.first),
            text: (r) => duration(r.last - r.first),
            ranges: durationRanges((r) => r.last - r.first),
        },
        { label: "Requests", value: (r) => r.requests, ranges: countRanges((r) => r.requests) },
        {
            label: "Input",
            value: (r) => r.input,
            cell: (r) => count(r.input),
            text: (r) => String(count(r.input)),
            ranges: tokenRanges((r) => r.input),
        },
        {
            label: "Output",
            value: (r) => r.output,
            cell: (r) => count(r.output),
            text: (r) => String(count(r.output)),
            ranges: tokenRanges((r) => r.output),
        },
        {
            label: "Cache read",
            value: (r) => r.cache_read,
            cell: (r) => count(r.cache_read),
            text: (r) => String(count(r.cache_read)),
            ranges: tokenRanges((r) => r.cache_read),
        },
        {
            label: "Cache write",
            value: (r) => r.cache_write,
            cell: (r) => count(r.cache_write),
            text: (r) => String(count(r.cache_write)),
            ranges: tokenRanges((r) => r.cache_write),
        },
        {
            label: "Cost",
            value: (r) => r.cost_usd,
            cell: (r) => money(r.cost_usd),
            text: (r) => money(r.cost_usd),
            ranges: costRanges((r) => r.cost_usd),
        },
    ]
}

function Summary({ rows }: { rows: AgentRow[] }) {
    if (!rows.length) return null
    return (
        <div className="flex flex-wrap gap-4 rounded-lg border p-4 text-sm">
            <strong>
                {duration(Math.max(...rows.map((r) => r.last)) - Math.min(...rows.map((r) => r.first)))} recorded span
            </strong>
            <strong>{rows.reduce((n, r) => n + r.requests, 0)} requests</strong>
            <strong>{count(rows.reduce((n, r) => n + r.input, 0))} input</strong>
            <strong>{count(rows.reduce((n, r) => n + r.output, 0))} output</strong>
            <strong>{count(rows.reduce((n, r) => n + r.cache_read + r.cache_write, 0))} cache</strong>
            <strong>
                {money(rows.reduce((n, r) => n + (r.cost_usd ?? 0), 0))} estimated
                {rows.some((r) => r.cost_usd === null) ? " (priced models only)" : ""}
            </strong>
        </div>
    )
}

function UsageTable({ rows, by }: { rows: AgentRow[]; by: string }) {
    return (
        <FilterTable
            key={by}
            name="rows"
            rows={rows}
            columns={columns(by)}
            rowKey={(r) => [r.agent, r.model, r.session, r.first].join("|")}
            sort={{ label: "Started", direction: "desc" }}
            summary={(shown) => <Summary rows={shown} />}
            empty="No requests in this period."
        />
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
            <section className="space-y-3" aria-label="Account limits now">
                <div className="flex items-center justify-between gap-3">
                    <h2 className="text-lg font-semibold">Account limits now</h2>
                    <RefreshLimits />
                </div>
                <CurrentLimits since={since} />
            </section>
            <QueryState query={agents}>{(v) => <UsageTable rows={v.rows} by={by} />}</QueryState>
        </>
    )
}
