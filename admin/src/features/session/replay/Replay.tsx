import { useCallback, useMemo, useRef, useState } from "react"
import { Maximize, Minimize } from "lucide-react"
import { useQuery } from "@tanstack/react-query"
import type { ReplayEvent, ReplayVideo, RequestRow, SessionReplay } from "@/api/types"
import { api, REQUEST_ROWS, sessionPath } from "@/api/client"
import { EmptyState, QueryState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { RequestPanel } from "@/features/requests/RequestPanel"
import { ActionFilters, ActionList } from "./Actions"
import { EVENT_LEGEND, eventMark } from "./event-kind"
import { initialFilters, matches } from "./filters"
import { currentEvent, elapsedLabel, wallTime } from "./mapping"
import {
    initialRequestFilters,
    REQUEST_LEGEND,
    requestMark,
    requestMatches,
    requestsOf,
    waitingAt,
} from "./request-filters"
import { RequestFilterBar, RequestList } from "./Requests"
import { Timeline } from "./Timeline"
import { useFullscreen } from "./use-fullscreen"
import { usePanelTop } from "./use-panel-top"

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
    return <QueryState query={query}>{({ replay, done }) => <ReplayView replay={replay} live={!done} />}</QueryState>
}

export function ReplayView({ replay, live = false }: { replay: SessionReplay; live?: boolean }) {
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
            live={live}
        />
    )
}

function videoLabel(video: ReplayVideo) {
    return video.task ?? (video.name === "screen.mp4" ? "Session desktop" : video.name)
}

function ReplayPlayer({
    id,
    video,
    videos,
    selectVideo,
    events,
    live,
}: {
    id: string
    video: ReplayVideo
    videos: ReplayVideo[]
    selectVideo: (name: string) => void
    events: ReplayEvent[]
    live: boolean
}) {
    const media = useRef<HTMLVideoElement>(null)
    const panel = useRef<HTMLDivElement>(null)
    usePanelTop(panel)
    const { element: fullscreen, toggle: toggleFullscreen } = useFullscreen(panel)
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
    const [tab, setTab] = useState("activity")
    const requests = useQuery({
        queryKey: ["session-requests", id],
        queryFn: () => api.sessionRequests(id),
        enabled: tab === "network",
        refetchInterval: live ? 10000 : false,
    })
    const [requestFilters, setRequestFilters] = useState(initialRequestFilters)
    const [opened, setOpened] = useState<RequestRow | null>(null)
    const made = useMemo(() => requestsOf(requests.data ?? [], video.task), [requests.data, video.task])
    const shown = useMemo(() => made.filter((row) => requestMatches(row, requestFilters)), [made, requestFilters])
    // a set that changes only when its members do keeps the memoised list from rendering at every frame
    const waitingKey = waitingAt(shown, clock).join(",")
    const waiting = useMemo(() => new Set(waitingKey ? waitingKey.split(",").map(Number) : []), [waitingKey])
    const marks = useMemo(
        () => (tab === "network" ? shown.map(requestMark) : visible.map(eventMark)),
        [tab, shown, visible],
    )
    return (
        <div
            ref={panel}
            className="grid min-w-0 gap-4 lg:h-[max(24rem,calc(100dvh-var(--replay-top,20rem)-2rem))] lg:grid-cols-[minmax(0,2fr)_minmax(19rem,1fr)] [&:fullscreen]:h-dvh [&:fullscreen]:grid-cols-[minmax(0,3fr)_minmax(19rem,1fr)] [&:fullscreen]:bg-background [&:fullscreen]:p-4"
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
                <div className="flex min-h-0 flex-1 items-center justify-center overflow-hidden rounded-md bg-black">
                    <video
                        aria-label="Session screen video"
                        ref={media}
                        src={sessionPath(id, video.path)}
                        controls
                        controlsList="nofullscreen"
                        onDoubleClick={toggleFullscreen}
                        preload="metadata"
                        className="max-h-full w-full object-contain [&::-webkit-media-controls-fullscreen-button]:hidden"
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
                    marks={marks}
                    legend={tab === "network" ? REQUEST_LEGEND : EVENT_LEGEND}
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
            <section className="flex h-[28rem] min-h-0 min-w-0 flex-col overflow-hidden rounded-lg border lg:h-full">
                <Tabs value={tab} onValueChange={setTab} className="min-h-0 flex-1 gap-0">
                    <div className="flex items-center justify-between gap-2 px-3 pt-3">
                        <TabsList aria-label="What the list shows">
                            <TabsTrigger value="activity">Activity</TabsTrigger>
                            <TabsTrigger value="network">Network</TabsTrigger>
                        </TabsList>
                        <Button
                            size="sm"
                            variant={follow ? "secondary" : "outline"}
                            aria-pressed={follow}
                            onClick={() => setFollow(!follow)}
                        >
                            Follow
                        </Button>
                    </div>
                    <TabsContent value="activity" className="flex min-h-0 flex-col">
                        <ActionFilters events={relevant} filters={filters} setFilters={setFilters} />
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
                    </TabsContent>
                    <TabsContent value="network" className="flex min-h-0 flex-col">
                        <RequestFilterBar
                            rows={made}
                            clipped={(requests.data?.length ?? 0) >= REQUEST_ROWS}
                            filters={requestFilters}
                            setFilters={setRequestFilters}
                        />
                        <QueryState query={requests}>
                            {() =>
                                made.length ? (
                                    <RequestList
                                        rows={shown}
                                        current={currentEvent(shown, clock)}
                                        waiting={waiting}
                                        segments={video.segments}
                                        fallbackStart={fallbackStart}
                                        duration={duration}
                                        follow={follow}
                                        setFollow={setFollow}
                                        seek={seekAndPlay}
                                        open={setOpened}
                                    />
                                ) : (
                                    <p className="p-4 text-sm text-muted-foreground">
                                        No HTTP requests were recorded in this container.
                                    </p>
                                )
                            }
                        </QueryState>
                    </TabsContent>
                </Tabs>
            </section>
            <RequestPanel row={opened} onClose={() => setOpened(null)} container={fullscreen} />
        </div>
    )
}
