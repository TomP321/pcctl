import { memo } from "react"
import type { ReplaySegment } from "@/api/types"
import { videoTime, type Mark } from "./mapping"

interface TimelineProps {
    marks: Mark[]
    legend: readonly (readonly [string, string])[]
    segments: ReplaySegment[]
    fallbackStart: number
    duration: number
    elapsed: number
    seek: (time: number) => void
}

const Ticks = memo(function Ticks({
    marks,
    segments,
    fallbackStart,
    duration,
}: Pick<TimelineProps, "marks" | "segments" | "fallbackStart" | "duration">) {
    return marks.map((mark, index) => (
        <span
            key={index}
            title={mark.title}
            className={"absolute inset-y-1 w-0.5 -translate-x-1/2 " + mark.color}
            style={{ left: Math.min(100, (videoTime(segments, mark.t, fallbackStart) / duration) * 100) + "%" }}
        />
    ))
})

export function Timeline({ marks, legend, segments, fallbackStart, duration, elapsed, seek }: TimelineProps) {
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
                {duration > 0 && <Ticks {...{ marks, segments, fallbackStart, duration }} />}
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
                {legend.map(([label, color]) => (
                    <span key={label} className="flex items-center gap-1">
                        <span className={"h-3 w-0.5 " + color} />
                        {label}
                    </span>
                ))}
            </div>
        </div>
    )
}
