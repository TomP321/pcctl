import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { Maximize, Minimize, RectangleHorizontal, Square } from "lucide-react"
import { useQuery } from "@tanstack/react-query"
import type { ReplayEvent, ReplayVideo, SessionReplay } from "@/api/types"
import { api, sessionPath } from "@/api/client"
import { EmptyState, QueryState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { ActionFilters, ActionList } from "./Actions"
import { initialFilters, matches } from "./filters"
import { currentEvent, elapsedLabel, wallTime } from "./mapping"
import { Timeline } from "./Timeline"

export function Replay({ id }: { id: string }) {
    const query = useQuery({
        queryKey: ["replay", id],
        queryFn: async () => {
            const [meta, completion] = await Promise.all([api.sessionMetadata(id), api.sessionCompletion(id)])
            const done =
                !!completion &&
                completion.video !== "pending" &&
                (!meta.busy || !!meta.ended) &&
                completion.for_last >= (meta.ended ?? meta.last ?? meta.started)
            return { replay: await api.replay(id), done }
        },
        staleTime: (query) => (query.state.data?.done ? Infinity : 0),
        refetchInterval: (query) => (query.state.data?.done ? false : 10000),
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
    })
    return <QueryState query={query}>{({ replay }) => <ReplayView replay={replay} />}</QueryState>
}

export function ReplayView({ replay }: { replay: SessionReplay }) {
    const [selected, setSelected] = useState("")
    const video = replay.videos.find((item) => item.name === selected) ?? replay.videos[0]
    if (!video) return <EmptyState>No screen recording available.</EmptyState>
    return (
        <ReplayPlayer
            key={video.name}
            id={replay.session}
            video={video}
            videos={replay.videos}
            selectVideo={setSelected}
            events={replay.events}
        />
    )
}

/** Where the cinema choice is kept, as video sites keep it between visits. */
const CINEMA_KEY = "replay-cinema"

function videoLabel(video: ReplayVideo) {
    return video.task ?? (video.name === "screen.mp4" ? "Session desktop" : video.name)
}

function ReplayPlayer({
    id,
    video,
    videos,
    selectVideo,
    events,
}: {
    id: string
    video: ReplayVideo
    videos: ReplayVideo[]
    selectVideo: (name: string) => void
    events: ReplayEvent[]
}) {
    const media = useRef<HTMLVideoElement>(null)
    const panel = useRef<HTMLDivElement>(null)
    useLayoutEffect(() => {
        const element = panel.current
        if (!element) return
        function measure() {
            if (!element) return
            element.style.setProperty("--replay-top", `${element.getBoundingClientRect().top + window.scrollY}px`)
        }
        measure()
        window.addEventListener("resize", measure)
        const main = element.closest("main")
        const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure)
        if (main) observer?.observe(main)
        return () => {
            window.removeEventListener("resize", measure)
            observer?.disconnect()
        }
    }, [])
    const [fullscreen, setFullscreen] = useState(false)
    useEffect(() => {
        const update = () => setFullscreen(!!panel.current && document.fullscreenElement === panel.current)
        document.addEventListener("fullscreenchange", update)
        return () => document.removeEventListener("fullscreenchange", update)
    }, [])
    // the whole panel goes full screen, so the timeline and the event list stay next to the video
    const toggleFullscreen = useCallback(() => {
        if (document.fullscreenElement) void document.exitFullscreen().catch(() => {})
        else void panel.current?.requestFullscreen().catch(() => {})
    }, [])
    const [cinema, setCinema] = useState(() => localStorage.getItem(CINEMA_KEY) === "1")
    const toggleCinema = useCallback(() => {
        setCinema((value) => {
            localStorage.setItem(CINEMA_KEY, value ? "0" : "1")
            return !value
        })
    }, [])
    useEffect(() => {
        function onKey(event: KeyboardEvent) {
            // shortcuts as on video sites, but never while typing in a field
            const target = event.target
            if (
                event.ctrlKey ||
                event.metaKey ||
                event.altKey ||
                (target instanceof Element && target.closest("input, textarea, select, [contenteditable]"))
            )
                return
            if (event.key === "t") toggleCinema()
            else if (event.key === "f") toggleFullscreen()
        }
        window.addEventListener("keydown", onKey)
        return () => window.removeEventListener("keydown", onKey)
    }, [toggleCinema, toggleFullscreen])
    const [elapsed, setElapsed] = useState(0)
    const [length, setLength] = useState(0)
    const [rate, setRate] = useState("1")
    const [follow, setFollow] = useState(true)
    const [filters, setFilters] = useState(initialFilters)
    const relevant = useMemo(
        () => events.filter((event) => event.task === video.task || event.source === "call"),
        [events, video.task],
    )
    const visible = useMemo(() => relevant.filter((event) => matches(event, filters)), [relevant, filters])
    const fallbackStart =
        ((video.task ? relevant.find((event) => event.source !== "call")?.t : relevant[0]?.t) ?? relevant[0]?.t ?? 0) -
        2
    const last = video.segments.at(-1)
    const duration = length || (last ? last.offset + last.duration : 0)
    const clock = wallTime(video.segments, elapsed, fallbackStart)
    const current = currentEvent(visible, clock)
    const seek = useCallback(
        (time: number, play = false) => {
            if (!media.current) return
            media.current.currentTime = Math.max(0, Math.min(duration, time))
            setElapsed(media.current.currentTime)
            if (play) void media.current.play().catch(() => {})
        },
        [duration],
    )
    const seekAndPlay = useCallback((time: number) => seek(time, true), [seek])
    return (
        <div
            ref={panel}
            data-cinema={cinema && !fullscreen ? "" : undefined}
            className={cn(
                "grid min-w-0 gap-4 [&:fullscreen]:h-dvh [&:fullscreen]:grid-cols-[minmax(0,3fr)_minmax(19rem,1fr)] [&:fullscreen]:bg-background [&:fullscreen]:p-4",
                !cinema &&
                    "lg:h-[max(24rem,calc(100dvh-var(--replay-top,20rem)-2rem))] lg:grid-cols-[minmax(0,2fr)_minmax(19rem,1fr)]",
            )}
        >
            <section className="flex min-h-0 min-w-0 flex-col gap-3 rounded-lg border p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                    {videos.length > 1 ? (
                        <Select value={video.name} onValueChange={selectVideo}>
                            <SelectTrigger aria-label="Screen recording">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                {videos.map((item) => (
                                    <SelectItem key={item.name} value={item.name}>
                                        {videoLabel(item)}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    ) : (
                        <h3 className="font-medium">{videoLabel(video)}</h3>
                    )}
                    <div className="flex items-center gap-2 text-xs tabular-nums">
                        <span>
                            {elapsedLabel(elapsed)} / {elapsedLabel(duration)}
                        </span>
                        <span className="text-muted-foreground" title="Wall-clock time">
                            {video.segments.length || relevant.length
                                ? new Date(clock * 1000).toLocaleTimeString("en-GB", { hour12: false })
                                : "—"}
                        </span>
                        <Select
                            value={rate}
                            onValueChange={(value) => {
                                setRate(value)
                                if (media.current) media.current.playbackRate = Number(value)
                            }}
                        >
                            <SelectTrigger size="sm" aria-label="Playback rate">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                {["1", "2", "4", "8"].map((value) => (
                                    <SelectItem key={value} value={value}>
                                        {value}x
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                        {!fullscreen && (
                            <Button
                                variant="outline"
                                size="icon-sm"
                                onClick={toggleCinema}
                                aria-label={cinema ? "Default view" : "Cinema mode"}
                                aria-pressed={cinema}
                                title={cinema ? "Default view (t)" : "Cinema mode: a larger video, events below (t)"}
                            >
                                {cinema ? <Square /> : <RectangleHorizontal />}
                            </Button>
                        )}
                        <Button
                            variant="outline"
                            size="icon-sm"
                            onClick={toggleFullscreen}
                            aria-label={fullscreen ? "Exit full screen" : "Full screen"}
                            title={fullscreen ? "Exit full screen (Esc or f)" : "Full screen, with the events (f)"}
                        >
                            {fullscreen ? <Minimize /> : <Maximize />}
                        </Button>
                    </div>
                </div>
                <div
                    className={cn(
                        "flex min-h-0 flex-1 items-center justify-center overflow-hidden rounded-md bg-black",
                        cinema && !fullscreen && "h-[max(20rem,calc(100dvh-var(--replay-top,20rem)-10rem))] flex-none",
                    )}
                >
                    <video
                        aria-label="Session screen video"
                        ref={media}
                        src={sessionPath(id, video.path)}
                        controls
                        controlsList="nofullscreen"
                        onDoubleClick={toggleFullscreen}
                        preload="metadata"
                        className="max-h-full w-full object-contain"
                        onTimeUpdate={(event) => setElapsed(event.currentTarget.currentTime)}
                        onDurationChange={(event) => {
                            const value = event.currentTarget.duration
                            if (Number.isFinite(value)) setLength(value)
                        }}
                        onLoadedMetadata={(event) => {
                            const value = event.currentTarget.duration
                            if (Number.isFinite(value)) setLength(value)
                            event.currentTarget.playbackRate = Number(rate)
                        }}
                    />
                </div>
                <Timeline
                    events={visible}
                    segments={video.segments}
                    fallbackStart={fallbackStart}
                    duration={duration}
                    elapsed={elapsed}
                    seek={seek}
                />
                {!video.segments.length && (
                    <p className="text-xs text-muted-foreground">
                        Original segments unavailable. Event times are approximate.
                    </p>
                )}
            </section>
            <section
                className={cn(
                    "flex h-[28rem] min-h-0 min-w-0 flex-col overflow-hidden rounded-lg border",
                    (!cinema || fullscreen) && "lg:h-full",
                )}
            >
                <ActionFilters
                    events={relevant}
                    filters={filters}
                    setFilters={setFilters}
                    follow={follow}
                    setFollow={setFollow}
                />
                <ActionList
                    events={visible}
                    current={current}
                    segments={video.segments}
                    fallbackStart={fallbackStart}
                    duration={duration}
                    follow={follow}
                    setFollow={setFollow}
                    seek={seekAndPlay}
                />
            </section>
        </div>
    )
}
