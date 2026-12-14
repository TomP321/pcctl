import { memo } from "react"
import { EyeOff, Globe, PanelRight } from "lucide-react"
import { REQUEST_ROWS } from "@/api/client"
import type { ReplaySegment, RequestRow } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { address, failed, outcome } from "@/features/requests/request-rows"
import { cn } from "@/lib/utils"
import { elapsedLabel, eventPosition } from "./mapping"
import { requestText, type RequestFilters } from "./request-filters"
import { useFollow } from "./use-follow"

export const RequestFilterBar = memo(function RequestFilterBar({
    rows,
    clipped,
    filters,
    setFilters,
}: {
    rows: RequestRow[]
    clipped: boolean
    filters: RequestFilters
    setFilters: (filters: RequestFilters) => void
}) {
    return (
        <div className="space-y-2 border-b p-3">
            <div className="flex flex-wrap items-center gap-2">
                <Button
                    size="xs"
                    variant={filters.failed ? "secondary" : "outline"}
                    aria-pressed={filters.failed}
                    onClick={() => setFilters({ ...filters, failed: !filters.failed })}
                >
                    Failed only <span className="text-muted-foreground tabular-nums">{rows.filter(failed).length}</span>
                </Button>
                <span className="text-xs text-muted-foreground tabular-nums">
                    {rows.length} requests{clipped && `, the newest ${REQUEST_ROWS} of the session`}
                </span>
            </div>
            <Input
                aria-label="Filter requests"
                placeholder="Filter requests…"
                value={filters.text}
                onChange={(event) => setFilters({ ...filters, text: event.target.value })}
            />
        </div>
    )
})

export const RequestList = memo(function RequestList({
    rows,
    current,
    waiting,
    segments,
    fallbackStart,
    duration,
    follow,
    setFollow,
    seek,
    open,
}: {
    rows: RequestRow[]
    current: number
    waiting: Set<number>
    segments: ReplaySegment[]
    fallbackStart: number
    duration: number
    follow: boolean
    setFollow: (follow: boolean) => void
    seek: (time: number) => void
    open: (row: RequestRow) => void
}) {
    const { list, active, scrolling } = useFollow<HTMLDivElement>(follow, setFollow, current, rows)
    return (
        <div ref={list} aria-label="Replay requests" className="min-h-0 flex-1 overflow-auto" {...scrolling}>
            {rows.length === 0 && <p className="p-4 text-sm text-muted-foreground">No matching requests.</p>}
            {rows.map((row, index) => {
                const position = eventPosition(segments, row, fallbackStart, duration)
                const Icon = row.kind === "tunnel" ? EyeOff : Globe
                const pending = waiting.has(index)
                return (
                    <div
                        key={row.id}
                        ref={index === current ? active : undefined}
                        className={cn(
                            "flex items-stretch border-b border-l-2 border-l-transparent text-xs",
                            pending && "border-l-primary/40 bg-accent/50",
                            index === current && "border-l-primary bg-accent",
                            position.outside && "opacity-50",
                            failed(row) && "text-destructive",
                        )}
                    >
                        <button
                            type="button"
                            aria-current={index === current ? "true" : undefined}
                            aria-label={
                                elapsedLabel(position.time) +
                                " " +
                                requestText(row) +
                                (pending ? " (waiting for its answer)" : "")
                            }
                            title={requestText(row)}
                            onClick={() => seek(position.outside ? position.time : Math.max(0, position.time - 1))}
                            onKeyDown={(e) => {
                                if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return
                                e.preventDefault()
                                setFollow(false)
                                const parent = e.currentTarget.parentElement
                                const sibling =
                                    e.key === "ArrowUp" ? parent?.previousElementSibling : parent?.nextElementSibling
                                sibling?.querySelector("button")?.focus()
                            }}
                            className="flex min-w-0 flex-1 items-center gap-2 px-2 py-2 text-left hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                        >
                            <span className="w-10 shrink-0 font-mono text-muted-foreground tabular-nums">
                                {elapsedLabel(position.time)}
                            </span>
                            <Icon className="size-4 shrink-0" aria-hidden />
                            <span className="min-w-0 flex-1">
                                <span className="block truncate">
                                    <span className="font-medium">{row.kind === "tunnel" ? "TUNNEL" : row.method}</span>{" "}
                                    {row.kind === "tunnel" ? address(row) : row.host}
                                </span>
                                {row.kind === "http" && (
                                    <span className="block truncate font-mono text-muted-foreground">
                                        {row.path ?? "/"}
                                    </span>
                                )}
                            </span>
                            {row.ms >= 1000 && (
                                <span className="shrink-0 text-muted-foreground tabular-nums">
                                    {(row.ms / 1000).toFixed(1)}s
                                </span>
                            )}
                            <span className="shrink-0 font-medium tabular-nums">{outcome(row)}</span>
                        </button>
                        <button
                            type="button"
                            aria-label={"Headers and bodies of " + requestText(row)}
                            title="Headers and bodies"
                            onClick={() => open(row)}
                            className="shrink-0 px-2 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
                        >
                            <PanelRight className="size-4" aria-hidden />
                        </button>
                    </div>
                )
            })}
        </div>
    )
})
