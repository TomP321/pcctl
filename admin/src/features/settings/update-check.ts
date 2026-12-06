import { useQuery } from "@tanstack/react-query"
import { admin } from "@/api/client"
import { span } from "@/lib/format"

export const updatesKey = ["admin", "updates"]
// the api caches what is published for hours: asking again sooner reads the sandbox only
const STALE_MS = 10 * 60 * 1000

/** The updates of the sandbox, shared by the Updates page, the Accounts page and the sidebar. */
export function useUpdates() {
    return useQuery({ queryKey: updatesKey, queryFn: () => admin.updates(), staleTime: STALE_MS, retry: false })
}

/** How far a date is from now, such as "in 21 d 4 h" or "3 h ago". */
export function fromNow(value: string, now: number) {
    const seconds = (Date.parse(value) - now) / 1000
    if (Number.isNaN(seconds)) return ""
    return seconds >= 0 ? `in ${span(seconds)}` : `${span(-seconds)} ago`
}
