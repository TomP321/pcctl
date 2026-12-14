import type { RequestRow } from "@/api/types"
import { address, failed, outcome } from "@/features/requests/request-rows"
import type { Mark } from "./mapping"

export interface RequestFilters {
    failed: boolean
    text: string
}

export const initialRequestFilters: RequestFilters = { failed: false, text: "" }

export const REQUEST_LEGEND = [
    ["Request", "bg-chart-2"],
    ["Not read", "bg-chart-3"],
    ["Failed", "bg-destructive"],
] as const

/** The requests made from the container a recording shows, oldest first. */
export function requestsOf(rows: RequestRow[], task: string | null) {
    return rows
        .filter((row) => (task ? row.machine === task : !row.machine.startsWith("t-")))
        .sort((first, second) => first.t - second.t)
}

/** A request in one line: what the list reads aloud, the filter searches and the timeline shows. */
export function requestText(row: RequestRow) {
    const method = row.kind === "tunnel" ? "TUNNEL" : row.method
    return [method, address(row), outcome(row), row.program].filter(Boolean).join(" ")
}

export function requestMatches(row: RequestRow, filters: RequestFilters) {
    return (!filters.failed || failed(row)) && requestText(row).toLowerCase().includes(filters.text.toLowerCase())
}

/** The positions of the requests that were still waiting for their answer at a moment. */
export function waitingAt(rows: RequestRow[], clock: number) {
    const waiting: number[] = []
    rows.forEach((row, index) => {
        if (row.t <= clock && clock < row.t + row.ms / 1000) waiting.push(index)
    })
    return waiting
}

export function requestMark(row: RequestRow): Mark {
    const color = failed(row) ? "z-[1] bg-destructive" : row.kind === "tunnel" ? "bg-chart-3" : "bg-chart-2"
    return { t: row.t, title: requestText(row), color }
}
