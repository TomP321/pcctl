import type { ReplayEvent } from "@/api/types"
import { eventDetail } from "./event-kind"

export interface Filters {
    journal: boolean
    call: boolean
    exec: boolean
    errors: boolean
    text: string
}

export const initialFilters: Filters = { journal: true, call: true, exec: false, errors: false, text: "" }

export function matches(event: ReplayEvent, filters: Filters) {
    return (
        filters[event.source] &&
        (!filters.errors || !!event.error) &&
        eventDetail(event).toLowerCase().includes(filters.text.toLowerCase())
    )
}
