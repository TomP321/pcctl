import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { Link, useSearchParams } from "react-router"
import { api } from "@/api/client"
import type { DayStats, StatsReport, TopSession } from "@/api/types"
import { Heading } from "@/app/heading"
import { EmptyState, QueryState } from "@/components/states"
import { count, date, duration, money, tokenSum } from "@/lib/format"
import { Filters } from "./Filters"
import { Models } from "./Models"
import { readPeriod, statsQuery, writePeriod } from "./period"

function CostChart({ days }: { days: DayStats[] }) {
    const max = Math.max(0, ...days.map((day) => day.cost_usd))
    return (
        <section className="space-y-3">
            <h2 className="text-lg font-semibold">Cost per day</h2>
            {days.length ? (
                <div className="overflow-x-auto rounded-xl border p-4">
                    <div className="mb-2 text-xs text-muted-foreground">Daily peak {money(max)}</div>
                    <div className="flex items-end gap-1" style={{ minWidth: days.length * 42 }}>
                        {days.map((day) => {
                            const label = `${day.date}: ${money(day.cost_usd)}, ${day.sessions} sessions`
                            return (
                                <div key={day.date} className="min-w-5 flex-1">
                                    <div
                                        className="flex h-36 items-end justify-center rounded-sm bg-muted/40 focus-visible:outline-2"
                                        role="img"
                                        tabIndex={0}
                                        title={label}
                                        aria-label={label}
                                    >
                                        <div
                                            className="w-full max-w-12 rounded-t-sm bg-primary"
                                            style={{ height: max ? `${(day.cost_usd / max) * 100}%` : 0 }}
                                        />
                                    </div>
                                    <div
                                        className="mt-2 truncate text-center text-xs text-muted-foreground"
                                        title={day.date}
                                    >
                                        {day.date.slice(5)}
                                    </div>
                                </div>
                            )
                        })}
                    </div>
                </div>
            ) : (
                <EmptyState>No daily usage in this period.</EmptyState>
            )}
        </section>
    )
}

function SessionRanking({ title, sessions, by }: { title: string; sessions: TopSession[]; by: "cost" | "duration" }) {
    return (
        <section className="min-w-0 space-y-3">
            <h2 className="text-lg font-semibold">{title}</h2>
            {sessions.length ? (
                <ol className="divide-y rounded-xl border">
                    {sessions.map((session, index) => (
                        <li key={session.id} className="flex items-center gap-3 p-3 text-sm">
                            <span className="w-5 shrink-0 text-right text-muted-foreground">{index + 1}</span>
                            <div className="min-w-0 flex-1">
                                <Link
                                    className="font-medium underline-offset-4 hover:underline"
                                    to={"/sessions/" + encodeURIComponent(session.id)}
                                >
                                    {session.id.slice(0, 8)}
                                </Link>
                                <div
                                    className="truncate text-xs text-muted-foreground"
                                    title={session.models.join(", ")}
                                >
                                    {date(session.started)} · {session.models.join(", ") || "No models"}
                                </div>
                            </div>
                            <div className="shrink-0 text-right">
                                <div className="font-medium tabular-nums">
                                    {by === "cost" ? money(session.cost_usd) : duration(session.duration_s)}
                                </div>
                                <div className="text-xs text-muted-foreground">
                                    {by === "cost" ? duration(session.duration_s) : money(session.cost_usd)}
                                </div>
                            </div>
                        </li>
                    ))}
                </ol>
            ) : (
                <EmptyState>No completed sessions in this period.</EmptyState>
            )}
        </section>
    )
}

function StatsContent({ stats }: { stats: StatsReport }) {
    const total = stats.total
    const cards = [
        ["Sessions", count(stats.sessions)],
        ["Total cost", money(total.cost_usd)],
        ["Average cost per session", money(total.avg_cost_per_session)],
        ["Average duration", duration(total.avg_duration_s)],
        ["Total tokens", count(tokenSum(total.tokens))],
    ]
    return (
        <>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
                {cards.map(([label, value]) => (
                    <div key={label} className="space-y-2 rounded-xl border bg-card p-4">
                        <p className="text-sm text-muted-foreground">{label}</p>
                        <p className="text-2xl font-semibold tabular-nums">{value}</p>
                    </div>
                ))}
            </div>
            {stats.prices && (
                <p className="text-sm text-muted-foreground" aria-live="polite">
                    Prices of {stats.prices.updated.slice(0, 10)} (LiteLLM) ·{" "}
                    <Link className="underline underline-offset-4" to="/settings/prices">
                        Update
                    </Link>
                    {stats.prices.pending > 0 && (
                        <> Recomputing {count(stats.prices.pending)} sessions with the new prices…</>
                    )}
                </p>
            )}
            {stats.sessions_without_usage > 0 && (
                <p className="rounded-md border p-3 text-sm text-muted-foreground">
                    {stats.sessions_without_usage}{" "}
                    {stats.sessions_without_usage === 1 ? "session has" : "sessions have"} no cached usage report (older
                    records). Their numbers are not included.
                </p>
            )}
            {stats.models.some((model) => model.cost_unknown_runs > 0) && (
                <p className="text-sm text-muted-foreground">
                    Costs are estimates at API prices. Runs without a known price are excluded from cost sums.
                </p>
            )}
            {stats.sessions === 0 ? (
                <EmptyState>No completed sessions with usage in this period.</EmptyState>
            ) : (
                <>
                    <Models models={stats.models} />
                    <CostChart days={stats.days} />
                    <div className="grid gap-6 lg:grid-cols-2">
                        <SessionRanking title="Most expensive" sessions={stats.top_sessions.by_cost} by="cost" />
                        <SessionRanking title="Longest" sessions={stats.top_sessions.by_duration} by="duration" />
                    </div>
                </>
            )}
        </>
    )
}

export function Stats() {
    const [search, setSearch] = useSearchParams()
    const period = readPeriod(search)
    const keyName = search.get("key") ?? ""
    const query = statsQuery(period, keyName ? [keyName] : [])
    const stats = useQuery({
        queryKey: ["stats", query.toString()],
        queryFn: () => api.stats(query),
        placeholderData: keepPreviousData,
        refetchInterval: 10000,
    })
    function setKey(value: string) {
        const next = new URLSearchParams(search)
        if (value) next.set("key", value)
        else next.delete("key")
        setSearch(next, { replace: true })
    }
    return (
        <>
            <Heading title="Stats" description="Completed sessions, model usage and estimated API costs." />
            <Filters
                period={period}
                onPeriod={(value) => setSearch(writePeriod(search, value), { replace: true })}
                keyName={keyName}
                keys={stats.data?.keys ?? []}
                onKey={setKey}
            />
            <QueryState query={stats}>{(report) => <StatsContent stats={report} />}</QueryState>
        </>
    )
}
