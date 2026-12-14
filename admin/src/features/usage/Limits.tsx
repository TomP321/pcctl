import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { RefreshCw } from "lucide-react"
import { toast } from "sonner"
import { admin, api } from "@/api/client"
import { QueryState, EmptyState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { date, span } from "@/lib/format"
import { agentLabel, STALE_AFTER, windowLabel, windowsNow, type WindowNow } from "./limits"
function LimitCard({ w, now, since }: { w: WindowNow; now: number; since: string }) {
    const age = now - w.readAt
    return (
        <div className="space-y-2 rounded-lg border p-4">
            <p className="text-sm font-medium">
                {agentLabel(w.agent)} · {windowLabel(w.window)}
            </p>
            <div className="text-2xl font-semibold">{w.left == null ? "Unknown" : `${Math.round(w.left)}% left`}</div>
            <progress
                className="w-full accent-primary"
                max={100}
                value={w.used ?? 0}
                aria-label={`${agentLabel(w.agent)} ${windowLabel(w.window)} used`}
            />
            <p className="text-xs text-muted-foreground">
                {w.used == null
                    ? `The window reset on ${date(w.resetAt)}, after the last reading: what was used since is not known (the account may also work outside the sandbox).`
                    : w.resetsAt != null
                      ? `${Math.round(w.used ?? 0)}% used · resets in ${span(w.resetsAt - now)} (${date(w.resetsAt)})`
                      : `${Math.round(w.used ?? 0)}% used`}
            </p>
            <p className={"text-xs " + (age > STALE_AFTER ? "text-amber-600" : "text-muted-foreground")}>
                Read {span(age)} ago
                {age > STALE_AFTER ? ": agents report their limits only while they work; Refresh asks them now." : "."}
                {w.periodUsed != null && ` Used in the last ${since}: ${w.periodUsed}%.`}
            </p>
        </div>
    )
}
/** Asks Claude Code and Codex for their limits now: otherwise they are read only while an agent works. */
export function RefreshLimits() {
    const client = useQueryClient()
    const refresh = useMutation({
        mutationFn: admin.refreshLimits,
        onSuccess: ({ agents }) => {
            const reload = () => void client.invalidateQueries({ queryKey: ["limits"] })
            reload()
            // the monitor copies a new reading within a second or two
            setTimeout(reload, 2000)
            const read = Object.keys(agents).filter((agent) => !agents[agent].error)
            if (read.length) toast.success(`Limits read: ${read.map(agentLabel).join(", ")}`)
            for (const { error } of Object.values(agents)) if (error) toast.warning(error)
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
    })
    return (
        <Button size="sm" variant="outline" disabled={refresh.isPending} onClick={() => refresh.mutate()}>
            <RefreshCw /> {refresh.isPending ? "Reading…" : "Refresh"}
        </Button>
    )
}
/** What is left of each subscription window of the agents' accounts. */
export function CurrentLimits({ since }: { since: string }) {
    const current = useQuery({ queryKey: ["limits", "30d"], queryFn: () => api.limits("30d"), refetchInterval: 10000 })
    const period = useQuery({ queryKey: ["limits", since], queryFn: () => api.limits(since), refetchInterval: 10000 })
    return (
        <QueryState query={current}>
            {(v) => {
                // the query refetches every 10 s, so its fetch time stands for now
                const now = current.dataUpdatedAt / 1000,
                    rows = windowsNow(v, period.data, now)
                return rows.length ? (
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                        {rows.map((w) => (
                            <LimitCard key={w.agent + w.window} w={w} now={now} since={since} />
                        ))}
                    </div>
                ) : (
                    <EmptyState>No subscription readings in the last 30 days.</EmptyState>
                )
            }}
        </QueryState>
    )
}
