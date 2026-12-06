import { describe, expect, it } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter, useLocation } from "react-router"
import type { Session } from "@/api/types"
import { SessionsTable } from "@/features/sessions/Sessions"
import { inRange, keyCounts } from "@/features/sessions/filters"
import { keepOnly } from "./column-filter"

const now = Date.parse("2026-12-06T12:00:00Z") / 1000
const base: Session = { id: "", client: null, key: "alpha", started: null, last: null, calls: 1, video: false }
const sessions: Session[] = [
    { ...base, id: "hour", client: "hour", started: "2026-12-06T11:00:00Z" },
    { ...base, id: "days", client: "days", key: "beta", started: "2026-12-03T12:00:00Z" },
    { ...base, id: "weeks", client: "weeks", started: "2026-11-20T12:00:00Z" },
    { ...base, id: "old", client: "old", key: "beta", started: "2026-09-01T12:00:00Z" },
    { ...base, id: "unknown", client: "unknown", key: null },
]

function Query() {
    return <output aria-label="Query">{useLocation().search}</output>
}
function view(path = "/") {
    render(
        <MemoryRouter initialEntries={[path]}>
            <Query />
            <SessionsTable sessions={sessions} now={now} />
        </MemoryRouter>,
    )
}
const shown = () => ["hour", "days", "weeks", "old", "unknown"].filter((name) => screen.queryAllByText(name).length)

describe("session filters", () => {
    it("keeps the sessions started within each window", () => {
        expect(inRange(sessions, "all", now)).toHaveLength(5)
        expect(inRange(sessions, "1d", now).map((s) => s.id)).toEqual(["hour"])
        expect(inRange(sessions, "7d", now).map((s) => s.id)).toEqual(["hour", "days"])
        expect(inRange(sessions, "30d", now).map((s) => s.id)).toEqual(["hour", "days", "weeks"])
    })
    it("counts the keys, most used first", () => {
        expect(keyCounts(sessions)).toEqual([
            { name: "alpha", count: 2 },
            { name: "beta", count: 2 },
        ])
    })
    it("filters by window and key and keeps both in the address", () => {
        view()
        expect(shown()).toHaveLength(5)
        fireEvent.click(screen.getByRole("button", { name: "1 week" }))
        expect(shown()).toEqual(["hour", "days"])
        expect(screen.getByRole("option", { name: "beta (1)" })).toBeInTheDocument()
        fireEvent.change(screen.getByRole("combobox", { name: "API key" }), { target: { value: "beta" } })
        expect(shown()).toEqual(["days"])
        expect(screen.getByLabelText("Query")).toHaveTextContent("?range=7d&key=beta")
        fireEvent.click(screen.getByRole("button", { name: "All" }))
        expect(shown()).toEqual(["days", "old"])
    })
    it("reads the filters from the address", () => {
        view("/?range=30d&key=alpha")
        expect(shown()).toEqual(["hour", "weeks"])
        expect(screen.getByRole("button", { name: "1 month" })).toHaveAttribute("aria-pressed", "true")
    })
    it("filters by the values of a column, alongside the window", () => {
        view()
        keepOnly(screen, "Key", "beta")
        expect(shown()).toEqual(["days", "old"])
        fireEvent.click(screen.getByRole("button", { name: "1 week" }))
        expect(shown()).toEqual(["days"])
        fireEvent.click(screen.getByRole("button", { name: "Clear column filters" }))
        expect(shown()).toEqual(["hour", "days"])
    })
})
