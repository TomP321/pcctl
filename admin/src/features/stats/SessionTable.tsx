import { Link } from "react-router"
import type { StatsSession } from "@/api/types"
import { FilterTable, type Choice, type Column } from "@/components/FilterTable"
import { count, date, duration, money } from "@/lib/format"

const columns: Column<StatsSession>[] = [
    { label: "Started", value: (s) => s.started, cell: (s) => date(s.started) },
    {
        label: "Session",
        value: (s) => s.id,
        cell: (s) => (
            <Link
                className="font-medium underline-offset-4 hover:underline"
                to={"/sessions/" + encodeURIComponent(s.id)}
            >
                {s.id.slice(0, 8)}
            </Link>
        ),
    },
    { label: "Key", value: (s) => s.key },
    { label: "Models", value: (s) => s.models.join(", ") || null },
    { label: "Duration", value: (s) => s.duration_s, cell: (s) => duration(s.duration_s) },
    { label: "Requests", value: (s) => s.requests, cell: (s) => count(s.requests) },
    { label: "Input", value: (s) => s.tokens.input, cell: (s) => count(s.tokens.input) },
    { label: "Output", value: (s) => s.tokens.output, cell: (s) => count(s.tokens.output) },
    { label: "Cache read", value: (s) => s.tokens.cache_read, cell: (s) => count(s.tokens.cache_read) },
    { label: "Cache write", value: (s) => s.tokens.cache_write, cell: (s) => count(s.tokens.cache_write) },
    {
        label: "Cost",
        value: (s) => s.cost_usd,
        cell: (s) => (
            <>
                {money(s.cost_usd)}
                {s.cost_unknown_runs > 0 && (
                    <div className="text-xs text-muted-foreground">{s.cost_unknown_runs} unpriced</div>
                )}
            </>
        ),
    },
]

const choices: Choice<StatsSession>[] = [
    { label: "Model", value: (s) => s.models },
    { label: "Harness", value: (s) => s.harnesses },
]

/** Every completed session of the period, filterable and sortable, with its tokens and cost. */
export function SessionTable({ sessions }: { sessions: StatsSession[] }) {
    return (
        <section className="space-y-3">
            <h2 className="text-lg font-semibold">Sessions</h2>
            <FilterTable
                name="sessions"
                rows={sessions}
                columns={columns}
                rowKey={(s) => s.id}
                choices={choices}
                sort={{ label: "Cost", direction: "desc" }}
                empty="No completed sessions in this period."
            />
        </section>
    )
}
