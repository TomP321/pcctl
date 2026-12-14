import type { RequestMessage, RequestRow } from "@/api/types"
/** The address a row asked for: the URL of a request, the host and port of a tunnel. */
export function address(row: RequestRow) {
    if (row.kind === "tunnel") return `${row.host}:${row.port}`
    const standard = row.scheme === "https" ? 443 : 80
    return `${row.scheme}://${row.host}${row.port === standard ? "" : `:${row.port}`}${row.path ?? ""}`
}
/** What a row's Status column says: the status, or why there is none. */
export function outcome(row: RequestRow) {
    if (row.kind === "tunnel") return row.error ? "failed" : "not read"
    return row.status == null ? "no answer" : String(row.status)
}
/** Whether a row deserves attention: no answer, a failed tunnel or a 4xx or 5xx status. */
export function failed(row: RequestRow) {
    return !!row.error || (row.kind === "http" && (row.status == null || row.status >= 400))
}
/** Which of a session's containers a row came from. */
export function machineLabel(machine: string) {
    if (machine === "main") return "sandbox"
    return machine.startsWith("s-") ? "session" : `task ${machine.slice(-4)}`
}
/** A duration in milliseconds, in seconds from one second up. */
export function elapsed(ms: number) {
    return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10000 ? 2 : 1)} s`
}
/** A body's text as it is shown: JSON is indented, anything else stays as it came. */
export function bodyText(message: RequestMessage) {
    if (message.text == null) return null
    try {
        return JSON.stringify(JSON.parse(message.text), null, 2)
    } catch {
        return message.text
    }
}
