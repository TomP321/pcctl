import { memo, useEffect, useRef } from "react"
import type { ReplayEvent, ReplaySegment } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"
import { eventDetail, eventKind } from "./event-kind"
import { elapsedLabel, eventPosition } from "./mapping"

import type { Filters } from "./filters"

export const ActionFilters = memo(function ActionFilters({
    events,
    filters,
    setFilters,
    follow,
    setFollow,
}: {
    events: ReplayEvent[]
    filters: Filters
    setFilters: (filters: Filters) => void
    follow: boolean
    setFollow: (follow: boolean) => void
}) {
    const counts = { journal: 0, call: 0, exec: 0, errors: 0 }
    for (const event of events) {
        counts[event.source]++
        if (event.error) counts.errors++
    }
    return (
        <div className="space-y-2 border-b p-3">
            <div className="flex items-center justify-between gap-2">
                <h3 className="font-medium">Activity</h3>
                <Button
                    size="sm"
                    variant={follow ? "secondary" : "outline"}
                    aria-pressed={follow}
                    onClick={() => setFollow(!follow)}
                >
                    Follow
                </Button>
            </div>
            <div className="flex flex-wrap gap-1">
                {(
                    [
                        ["journal", "Actions"],
                        ["call", "Calls"],
                        ["exec", "Programs"],
                        ["errors", "Errors only"],
                    ] as const
                ).map(([key, label]) => (
                    <Button
                        key={key}
                        size="xs"
                        variant={filters[key] ? "secondary" : "outline"}
                        aria-pressed={filters[key]}
                        onClick={() => setFilters({ ...filters, [key]: !filters[key] })}
                    >
                        {label} <span className="text-muted-foreground tabular-nums">{counts[key]}</span>
                    </Button>
                ))}
            </div>
            <Input
                aria-label="Filter actions"
                placeholder="Filter actions…"
                value={filters.text}
                onChange={(event) => setFilters({ ...filters, text: event.target.value })}
            />
        </div>
    )
})

export const ActionList = memo(function ActionList({
    events,
    current,
    segments,
    fallbackStart,
    duration,
    follow,
    setFollow,
    seek,
}: {
    events: ReplayEvent[]
    current: number
    segments: ReplaySegment[]
    fallbackStart: number
    duration: number
    follow: boolean
    setFollow: (follow: boolean) => void
    seek: (time: number) => void
}) {
    const list = useRef<HTMLDivElement>(null)
    const active = useRef<HTMLButtonElement>(null)
    const automaticScroll = useRef<number | null>(null)
    useEffect(() => {
        const row = active.current
        const container = list.current
        if (!follow || !row || !container) return
        const top = row.getBoundingClientRect().top - container.getBoundingClientRect().top
        if (top < 0 || top + row.offsetHeight > container.clientHeight) {
            container.scrollTop += top - (container.clientHeight - row.offsetHeight) / 2
            automaticScroll.current = container.scrollTop
        }
    }, [current, follow, events])
    return (
        <div
            ref={list}
            aria-label="Replay actions"
            className="min-h-0 flex-1 overflow-auto"
            onWheel={() => setFollow(false)}
            onTouchMove={() => setFollow(false)}
            onScroll={(event) => {
                if (event.currentTarget.scrollTop !== automaticScroll.current) setFollow(false)
                automaticScroll.current = null
            }}
        >
            {events.length === 0 && <p className="p-4 text-sm text-muted-foreground">No matching actions.</p>}
            {events.map((event, index) => {
                const position = eventPosition(segments, event, fallbackStart, duration)
                const { icon: Icon, label } = eventKind(event)
                return (
                    <button
                        key={index}
                        type="button"
                        ref={index === current ? active : undefined}
                        aria-current={index === current ? "true" : undefined}
                        aria-label={
                            elapsedLabel(position.time) +
                            " " +
                            label +
                            ": " +
                            event.text +
                            (event.error ? " (error)" : "")
                        }
                        title={eventDetail(event)}
                        aria-description={eventDetail(event)}
                        onClick={() => seek(position.outside ? position.time : Math.max(0, position.time - 1))}
                        onKeyDown={(e) => {
                            if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return
                            e.preventDefault()
                            setFollow(false)
                            const sibling =
                                e.key === "ArrowUp"
                                    ? e.currentTarget.previousElementSibling
                                    : e.currentTarget.nextElementSibling
                            if (sibling instanceof HTMLButtonElement) sibling.focus()
                        }}
                        className={cn(
                            "flex w-full items-center gap-2 border-b border-l-2 border-l-transparent px-2 py-2 text-left text-xs hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring",
                            index === current && "border-l-primary bg-accent",
                            position.outside && "opacity-50",
                            event.error && "text-destructive",
                        )}
                    >
                        <span className="w-10 shrink-0 font-mono text-muted-foreground tabular-nums">
                            {elapsedLabel(position.time)}
                        </span>
                        <Icon className="size-4 shrink-0" aria-hidden />
                        <span className="min-w-0 flex-1 truncate">{event.text}</span>
                        {event.ms !== null && event.ms >= 1000 && (
                            <span className="shrink-0 text-muted-foreground tabular-nums">
                                {(event.ms / 1000).toFixed(1)}s
                            </span>
                        )}
                        {event.error && <span className="shrink-0 font-medium">Error</span>}
                    </button>
                )
            })}
        </div>
    )
})
