import { describe, expect, it } from "vitest"
import { bounds, periodLabel, readPeriod, statsQuery, writePeriod, type Period } from "@/features/stats/period"

const now = new Date(2026, 0, 15, 10, 0)
const preset = (id: Period["preset"]): Period => ({ preset: id, from: "", to: "" })

describe("stats periods", () => {
    it("turns presets into inclusive local days across month and year ends", () => {
        expect(bounds(preset("today"), now)).toEqual({ from: "2026-01-15", to: "2026-01-15" })
        expect(bounds(preset("30d"), now)).toEqual({ from: "2025-12-17", to: "2026-01-15" })
        expect(bounds(preset("month"), now)).toEqual({ from: "2026-01-01", to: "2026-01-15" })
        expect(bounds(preset("last-month"), now)).toEqual({ from: "2025-12-01", to: "2025-12-31" })
        expect(bounds(preset("all"), now)).toEqual({ from: "", to: "" })
    })
    it("sends the day after the last one as the exclusive end, and every key", () => {
        const custom: Period = { preset: "custom", from: "2026-02-27", to: "2026-02-28" }
        expect(statsQuery(custom, ["a", "b"], now).toString()).toBe("since=2026-02-27&until=2026-03-01&key=a&key=b")
        expect(statsQuery({ ...custom, from: "" }, [], now).toString()).toBe("until=2026-03-01")
        expect(periodLabel(preset("all"), now)).toBe("All recorded sessions")
    })
    it("reads and writes the address, 30 days being the default", () => {
        expect(readPeriod(new URLSearchParams(""))).toEqual(preset("30d"))
        expect(readPeriod(new URLSearchParams("range=bogus"))).toEqual(preset("30d"))
        expect(readPeriod(new URLSearchParams("from=2026-01-02"))).toEqual({
            preset: "custom",
            from: "2026-01-02",
            to: "",
        })
        const search = new URLSearchParams("key=ci&range=7d")
        expect(writePeriod(search, preset("30d")).toString()).toBe("key=ci")
        expect(writePeriod(search, { preset: "custom", from: "2026-01-02", to: "2026-01-03" }).toString()).toBe(
            "key=ci&from=2026-01-02&to=2026-01-03",
        )
    })
})
