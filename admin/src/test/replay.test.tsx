import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import type { ReplayEvent, SessionReplay } from "@/api/types"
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

function player() {
    const view = render(<ReplayView replay={replay} />)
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

describe("Replay cinema mode", () => {
    it("stacks the events under a larger video, remembers it and follows the t key", () => {
        localStorage.removeItem("replay-cinema")
        const view = player()
        const panel = view.video.closest("[data-cinema], .grid")!
        fireEvent.click(screen.getByRole("button", { name: "Cinema mode" }))
        expect(panel).toHaveAttribute("data-cinema")
        expect(panel.className).not.toContain("lg:grid-cols")
        expect(localStorage.getItem("replay-cinema")).toBe("1")
        fireEvent.keyDown(window, { key: "t" })
        expect(panel).not.toHaveAttribute("data-cinema")
        fireEvent.keyDown(screen.getByLabelText("Filter actions"), { key: "t" })
        expect(panel).not.toHaveAttribute("data-cinema")
        expect(localStorage.getItem("replay-cinema")).toBe("0")
    })
})

describe("Replay fallback", () => {
    it("uses the first task event when original recording segments are absent", () => {
        const view = render(<ReplayView replay={{ ...replay, videos: [{ ...replay.videos[0], segments: [] }] }} />)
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
