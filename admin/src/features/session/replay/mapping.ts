import type { ReplaySegment } from "@/api/types"

/** A moment marked on the timeline. */
export interface Mark {
    t: number
    title: string
    color: string
}

export function videoTime(segments: ReplaySegment[], wallTime: number, fallbackStart: number): number {
    if (!segments.length) return Math.max(0, wallTime - fallbackStart)
    for (const segment of segments) {
        if (wallTime < segment.start) return segment.offset
        if (wallTime < segment.start + segment.duration) return segment.offset + (wallTime - segment.start)
    }
    const last = segments[segments.length - 1]
    return last.offset + last.duration
}

export function wallTime(segments: ReplaySegment[], elapsed: number, fallbackStart: number): number {
    if (!segments.length) return fallbackStart + Math.max(0, elapsed)
    for (const segment of segments) {
        if (elapsed < segment.offset + segment.duration) return segment.start + Math.max(0, elapsed - segment.offset)
    }
    const last = segments[segments.length - 1]
    return last.start + last.duration
}

export function eventPosition(
    segments: ReplaySegment[],
    event: { t: number },
    fallbackStart: number,
    duration: number,
) {
    const start = wallTime(segments, 0, fallbackStart)
    const end = wallTime(segments, duration, fallbackStart)
    return {
        time: Math.min(duration, videoTime(segments, event.t, fallbackStart)),
        outside: event.t < start || event.t > end,
    }
}

export function currentEvent(events: { t: number }[], clock: number): number {
    let low = 0
    let high = events.length
    while (low < high) {
        const middle = Math.floor((low + high) / 2)
        if (events[middle].t <= clock) low = middle + 1
        else high = middle
    }
    return low - 1
}

export function elapsedLabel(seconds: number) {
    const whole = Math.floor(Math.max(0, seconds))
    return Math.floor(whole / 60) + ":" + String(whole % 60).padStart(2, "0")
}
