import type { ReactElement } from "react"
import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ReplayEvent, RequestRow, SessionReplay } from "@/api/types"
import { currentEvent, eventPosition, videoTime, wallTime } from "@/features/session/replay/mapping"
import { ReplayView } from "@/features/session/replay/Replay"

const segments = [
    { start: 100, offset: 0, duration: 10 },
    { start: 130, offset: 10, duration: 20 },
]

describe("Replay time mapping", () => {
    it("maps inside segments, gaps and the outer boundaries", () => {
        for (const [wall, elapsed] of [
            [90, 0],
            [100, 0],
            [105, 5],
            [110, 10],
            [125, 10],
            [130, 10],
            [135, 15],
            [150, 30],
            [160, 30],
        ]) {
            expect(videoTime(segments, wall, 0)).toBe(elapsed)
        }
        for (const [elapsed, wall] of [
            [-1, 100],
            [0, 100],
            [5, 105],
            [10, 130],
            [15, 135],
            [30, 150],
            [40, 150],
        ]) {
            expect(wallTime(segments, elapsed, 0)).toBe(wall)
        }
    })
    it("falls back to an elapsed time from the window and clamps row positions", () => {
        expect(videoTime([], 90, 98)).toBe(0)
        expect(videoTime([], 105, 98)).toBe(7)
        expect(wallTime([], 7, 98)).toBe(105)
        expect(eventPosition([], event(200, "late"), 98, 15)).toEqual({ time: 15, outside: true })
    })
    it("finds the most recent event, including ties", () => {
        const events = [event(102, "first"), event(103, "second"), event(103, "third")]
        expect(currentEvent(events, 100)).toBe(-1)
        expect(currentEvent(events, 102)).toBe(0)
        expect(currentEvent(events, 103)).toBe(2)
    })
})

function event(t: number, text: string, fields: Partial<ReplayEvent> = {}): ReplayEvent {
    return {
        t,
        text,
        ms: null,
        task: "t-fixture",
        source: "journal",
        op: "shell",
        agent: "claude",
        error: null,
        ...fields,
    }
}

const replay: SessionReplay = {
    session: "fixture",
    videos: [{ name: "screen-t-fixture.mp4", path: "video/screen-t-fixture.mp4", task: "t-fixture", segments }],
    events: [
        event(95, "before recording"),
        event(102, "$ first command", { d: { cmd: "first command\nsecond line" } }),
        event(105, "client call", { task: null, source: "call", op: "task" }),
        event(106, "program start", { source: "exec", op: "exec", agent: null }),
        event(108, "unrelated task", { task: "t-other" }),
        event(132, "$ failed command", { error: "failed", ms: 2000 }),
        event(180, "after recording"),
    ],
}

function withQueries(view: ReactElement) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(<QueryClientProvider client={client}>{view}</QueryClientProvider>)
}

function player() {
    const view = withQueries(<ReplayView replay={replay} />)
    const video = view.container.querySelector("video")!
    const play = vi.spyOn(video, "play").mockResolvedValue()
    Object.defineProperty(video, "duration", { value: 30, configurable: true })
    fireEvent.loadedMetadata(video)
    return { video, play }
}

describe("Replay player", () => {
    it("highlights the current row on timeupdate and seeks and plays on click", () => {
        const { video, play } = player()
        const first = screen.getByRole("button", { name: /first command/ })
        const failed = screen.getByRole("button", { name: /failed command/ })
        expect(first).toHaveAttribute("title", expect.stringContaining("second line"))
        video.currentTime = 3
        fireEvent.timeUpdate(video)
        expect(first).toHaveAttribute("aria-current", "true")
        video.currentTime = 12
        fireEvent.timeUpdate(video)
        expect(first).not.toHaveAttribute("aria-current")
        expect(failed).toHaveAttribute("aria-current", "true")
        fireEvent.click(failed)
        expect(video.currentTime).toBe(11)
        expect(play).toHaveBeenCalledOnce()
        fireEvent.click(screen.getByRole("button", { name: /after recording/ }))
        expect(video.currentTime).toBe(30)
        fireEvent.click(screen.getByRole("button", { name: /before recording/ }))
        expect(video.currentTime).toBe(0)
        first.focus()
        fireEvent.keyDown(first, { key: "ArrowDown" })
        expect(screen.getByRole("button", { name: /client call/ })).toHaveFocus()
    })
    it("filters event sources, errors and full command text and controls follow", () => {
        player()
        expect(screen.queryByRole("button", { name: /program start/ })).toBeNull()
        expect(screen.queryByRole("button", { name: /unrelated task/ })).toBeNull()
        fireEvent.click(screen.getByRole("button", { name: /Programs 1/ }))
        expect(screen.getByRole("button", { name: /program start/ })).toBeVisible()
        fireEvent.click(screen.getByRole("button", { name: /Calls 1/ }))
        expect(screen.queryByRole("button", { name: /client call/ })).toBeNull()
        fireEvent.click(screen.getByRole("button", { name: /Errors only 1/ }))
        expect(screen.getByRole("button", { name: /failed command/ })).toBeVisible()
        expect(screen.queryByRole("button", { name: /first command/ })).toBeNull()
        fireEvent.click(screen.getByRole("button", { name: /Errors only 1/ }))
        fireEvent.change(screen.getByLabelText("Filter actions"), { target: { value: "second line" } })
        expect(screen.getByRole("button", { name: /first command/ })).toBeVisible()
        expect(screen.queryByRole("button", { name: /failed command/ })).toBeNull()
        const follow = screen.getByRole("button", { name: "Follow" })
        expect(follow).toHaveAttribute("aria-pressed", "true")
        fireEvent.wheel(screen.getByLabelText("Replay actions"))
        expect(follow).toHaveAttribute("aria-pressed", "false")
        fireEvent.click(follow)
        expect(follow).toHaveAttribute("aria-pressed", "true")
    })
})

describe("Replay full screen", () => {
    it("puts the video, the timeline and the events in full screen together", async () => {
        const request = vi.fn<() => Promise<void>>().mockResolvedValue()
        HTMLElement.prototype.requestFullscreen = request
        const { video } = player()
        expect(video).toHaveAttribute("controlslist", "nofullscreen")
        fireEvent.click(screen.getByRole("button", { name: "Full screen" }))
        expect(request).toHaveBeenCalledOnce()
        const panel = request.mock.contexts[0] as HTMLElement
        expect(panel).toContainElement(video)
        expect(panel).toContainElement(screen.getByLabelText("Replay actions"))
        Object.defineProperty(document, "fullscreenElement", { value: panel, configurable: true })
        fireEvent(document, new Event("fullscreenchange"))
        expect(await screen.findByRole("button", { name: "Exit full screen" })).toBeVisible()
        Object.defineProperty(document, "fullscreenElement", { value: null, configurable: true })
    })
})

describe("Replay fallback", () => {
    it("uses the first task event when original recording segments are absent", () => {
        const view = withQueries(<ReplayView replay={{ ...replay, videos: [{ ...replay.videos[0], segments: [] }] }} />)
        const video = view.container.querySelector("video")!
        vi.spyOn(video, "play").mockResolvedValue()
        Object.defineProperty(video, "duration", { value: 90, configurable: true })
        fireEvent.loadedMetadata(video)
        expect(screen.getByRole("button", { name: /0:02 Command: before recording/ })).toBeVisible()
        fireEvent.click(screen.getByRole("button", { name: /first command/ }))
        expect(video.currentTime).toBe(8)
        expect(screen.getByText(/Original segments unavailable/)).toBeVisible()
    })
})

function request(t: number, path: string, fields: Partial<RequestRow> = {}): RequestRow {
    return {
        id: `t-fixture~${t}~${path}`,
        machine: "t-fixture",
        t,
        ms: 300,
        kind: "http",
        method: "GET",
        scheme: "https",
        host: "api.example.com",
        port: 443,
        path,
        status: 200,
        program: "opencode",
        pid: 7,
        request_size: 0,
        response_size: 10,
        ...fields,
    }
}

describe("Replay network tab", () => {
    it("lists the recording's requests in step with the video and opens one", async () => {
        const rows = [
            request(133, "/v1/late", { status: 500 }),
            request(102, "/v1/models"),
            request(104, "/v1/chat", { method: "POST", ms: 5000 }),
            request(103, "/elsewhere", { machine: "t-other" }),
            request(106, null as never, {
                kind: "tunnel",
                method: null,
                path: null,
                status: null,
                sent: 1,
                received: 2,
            }),
        ]
        const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (input) => {
            const one = String(input).includes("/api/monitor/requests/")
            return new Response(JSON.stringify(one ? { ...rows[2], request: { headers: [], size: 0 } } : rows))
        })
        vi.stubGlobal("fetch", fetch)
        const { video, play } = player()
        expect(fetch).not.toHaveBeenCalled()
        fireEvent.mouseDown(screen.getByRole("tab", { name: "Network" }), { button: 0 })
        const list = await screen.findByLabelText("Replay requests")
        expect(String(fetch.mock.calls[0][0])).toBe("/api/monitor/requests?session=fixture&limit=2000&format=json")
        const names = within(list)
            .getAllByRole("button", { name: /^\d+:\d\d / })
            .map((row) => row.getAttribute("aria-label"))
        expect(names).toEqual([
            "0:02 GET https://api.example.com/v1/models 200 opencode",
            "0:04 POST https://api.example.com/v1/chat 200 opencode",
            "0:06 TUNNEL api.example.com:443 not read opencode",
            "0:13 GET https://api.example.com/v1/late 500 opencode",
        ])
        expect(screen.getByText("4 requests")).toBeVisible()
        video.currentTime = 7
        fireEvent.timeUpdate(video)
        expect(within(list).getByRole("button", { name: /^0:06 TUNNEL/ })).toHaveAttribute("aria-current", "true")
        const chat = within(list).getByRole("button", { name: /^0:04 POST .* \(waiting for its answer\)$/ })
        expect(chat).not.toHaveAttribute("aria-current")
        video.currentTime = 9.5
        fireEvent.timeUpdate(video)
        expect(within(list).queryByRole("button", { name: /waiting for its answer/ })).toBeNull()
        fireEvent.click(within(list).getByRole("button", { name: /^0:13 GET/ }))
        expect(video.currentTime).toBe(12)
        expect(play).toHaveBeenCalledOnce()
        const follow = screen.getByRole("button", { name: "Follow" })
        fireEvent.wheel(list)
        expect(follow).toHaveAttribute("aria-pressed", "false")
        fireEvent.click(screen.getByRole("button", { name: /Failed only 1/ }))
        expect(within(list).getAllByRole("button", { name: /^\d+:\d\d / })).toHaveLength(1)
        fireEvent.click(screen.getByRole("button", { name: /Failed only 1/ }))
        fireEvent.change(screen.getByLabelText("Filter requests"), { target: { value: "chat" } })
        fireEvent.click(screen.getByRole("button", { name: /^Headers and bodies of POST/ }))
        expect(await screen.findByRole("heading", { name: "POST https://api.example.com/v1/chat" })).toBeVisible()
        expect(String(fetch.mock.calls.at(-1)![0])).toBe("/api/monitor/requests/t-fixture~104~%2Fv1%2Fchat")
        vi.unstubAllGlobals()
    })
})
