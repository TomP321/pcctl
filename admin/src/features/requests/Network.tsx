import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { api, REQUEST_ROWS } from "@/api/client"
import type { RequestRow } from "@/api/types"
import { FilterTable, type Column } from "@/components/FilterTable"
import { dateRanges, durationRanges } from "@/components/column-filters"
import { QueryState } from "@/components/states"
import { bytes, date } from "@/lib/format"
import { RequestPanel } from "./RequestPanel"
import { address, elapsed, failed, machineLabel, outcome } from "./request-rows"
function columns(open: (row: RequestRow) => void, several: boolean): Column<RequestRow>[] {
    const container: Column<RequestRow> = { label: "Container", value: (r) => machineLabel(r.machine) }
    return [
        {
            label: "Time",
            value: (r) => r.t,
            cell: (r) => date(r.t),
            text: (r) => date(r.t),
            ranges: dateRanges((r) => r.t),
        },
        ...(several ? [container] : []),
        { label: "Program", value: (r) => r.program ?? "—" },
        { label: "Method", value: (r) => (r.kind === "tunnel" ? "TUNNEL" : (r.method ?? "—")) },
        { label: "Host", value: (r) => r.host },
        {
            label: "Request",
            value: (r) => address(r),
            cell: (r) => (
                <button
                    type="button"
                    className="block max-w-[22rem] truncate text-left font-mono text-xs underline-offset-4 hover:underline"
                    title={address(r)}
                    onClick={() => open(r)}
                >
                    {r.kind === "tunnel" ? address(r) : (r.path ?? "/")}
                </button>
            ),
        },
        {
            label: "Status",
            value: (r) => outcome(r),
            cell: (r) => <span className={failed(r) ? "font-medium text-destructive" : ""}>{outcome(r)}</span>,
        },
        {
            label: "Took",
            value: (r) => r.ms,
            cell: (r) => elapsed(r.ms),
            text: (r) => elapsed(r.ms),
            ranges: durationRanges((r) => r.ms / 1000),
        },
        {
            label: "Size",
            value: (r) => r.response_size ?? r.received ?? 0,
            cell: (r) => bytes(r.response_size ?? r.received ?? 0),
            text: (r) => bytes(r.response_size ?? r.received ?? 0),
        },
    ]
}
function Summary({ rows, clipped }: { rows: RequestRow[]; clipped: boolean }) {
    if (!rows.length) return null
    return (
        <div className="flex flex-wrap gap-4 rounded-lg border p-4 text-sm">
            {clipped && (
                <span className="text-muted-foreground">
                    Only the newest {REQUEST_ROWS} requests of this session are loaded.
                </span>
            )}
            <strong>{rows.length} requests</strong>
            <strong>{new Set(rows.map((r) => r.host)).size} hosts</strong>
            <strong>{rows.filter(failed).length} failed</strong>
            <strong>{rows.filter((r) => r.kind === "tunnel").length} not read</strong>
            <strong>{bytes(rows.reduce((n, r) => n + (r.response_size ?? r.received ?? 0), 0))} received</strong>
        </div>
    )
}
/** A session's Network tab: every HTTP request made from its container and from those of its tasks. */
export function Network({ id }: { id: string }) {
    const [opened, setOpened] = useState<RequestRow | null>(null)
    const requests = useQuery({
        queryKey: ["session-requests", id],
        queryFn: () => api.sessionRequests(id),
        refetchInterval: 10000,
    })
    return (
        <>
            <QueryState query={requests}>
                {(rows) => (
                    <FilterTable
                        name="requests"
                        rows={rows}
                        columns={columns(setOpened, new Set(rows.map((r) => r.machine)).size > 1)}
                        rowKey={(r) => r.id}
                        sort={{ label: "Time", direction: "desc" }}
                        summary={(shown) => <Summary rows={shown} clipped={rows.length >= REQUEST_ROWS} />}
                        empty="No HTTP requests were recorded in this session."
                    />
                )}
            </QueryState>
            <RequestPanel row={opened} onClose={() => setOpened(null)} />
        </>
    )
}
