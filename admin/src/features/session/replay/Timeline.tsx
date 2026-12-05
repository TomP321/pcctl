import { memo } from "react"
import type { ReplayEvent, ReplaySegment } from "@/api/types"
import { eventKind } from "./event-kind"
import { videoTime } from "./mapping"

interface TimelineProps {
    events: ReplayEvent[]
    segments: ReplaySegment[]
    fallbackStart: number
    duration: number
    elapsed: number
    seek: (time: number) => void
}

const Ticks = memo(function Ticks({
    events,
    segments,
    fallbackStart,
    duration,
}: Omit<TimelineProps, "elapsed" | "seek">) {
    return events.map((event, index) => (
        <span
            key={index}
            title={event.text}
            className={
                "absolute inset-y-1 w-0.5 -translate-x-1/2 " +
                (event.error ? "z-[1] bg-destructive" : eventKind(event).color)
            }
            style={{ left: Math.min(100, (videoTime(segments, event.t, fallbackStart) / duration) * 100) + "%" }}
        />
    ))
})

export function Timeline({ events, segments, fallbackStart, duration, elapsed, seek }: TimelineProps) {
    return (
        <div className="space-y-1">
            <div
                className="relative h-9 cursor-pointer rounded-md border bg-muted"
                onClick={(event) => {
                    const bounds = event.currentTarget.getBoundingClientRect()
                    if (bounds.width)
                        seek(Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)) * duration)
                }}
            >
                {duration > 0 && <Ticks {...{ events, segments, fallbackStart, duration }} />}
                <span
                    className="pointer-events-none absolute inset-y-0 z-10 w-0.5 bg-foreground"
                    style={{ left: duration ? (elapsed / duration) * 100 + "%" : "0%" }}
                />
                <input
                    type="range"
                    aria-label="Replay timeline"
                    className="pointer-events-none absolute inset-0 z-20 w-full opacity-0 focus-visible:opacity-100"
                    min={0}
                    max={duration}
                    step={0.1}
                    value={Math.min(elapsed, duration)}
                    onChange={(event) => seek(Number(event.target.value))}
                />
            </div>
            <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
                {[
                    ["Command", "bg-chart-4"],
                    ["File", "bg-chart-3"],
                    ["Desktop", "bg-chart-1"],
                    ["Message", "bg-chart-2"],
                    ["Call", "bg-chart-5"],
                    ["Error", "bg-destructive"],
                ].map(([label, color]) => (
                    <span key={label} className="flex items-center gap-1">
                        <span className={"h-3 w-0.5 " + color} />
                        {label}
                    </span>
                ))}
            </div>
        </div>
    )
}
