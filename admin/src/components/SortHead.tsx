import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react"
import { TableHead } from "@/components/ui/table"
import type { Direction } from "@/lib/sort"

export function SortHead({
    label,
    active,
    direction,
    onSort,
}: {
    label: string
    active: boolean
    direction: Direction
    onSort: () => void
}) {
    const Icon = active ? (direction === "desc" ? ArrowDown : ArrowUp) : ArrowUpDown
    return (
        <TableHead aria-sort={active ? (direction === "desc" ? "descending" : "ascending") : "none"}>
            <button
                type="button"
                className="inline-flex items-center gap-1 rounded-sm hover:text-muted-foreground focus-visible:outline-2"
                onClick={onSort}
            >
                {label}
                <Icon className="size-3.5" aria-hidden />
            </button>
        </TableHead>
    )
}
