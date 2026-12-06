import { useEffect, useRef, useState } from "react"
import { Filter } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"

/** A value present in a column, with the rows that have it among those the other filters leave. */
export interface ColumnValue {
    value: string
    count: number
}

// a column with thousands of distinct values is searched, not scrolled
const SHOWN = 300

/**
 * The filter of one column: the values it holds, each with its row count, to keep some of them.
 * `selected` null keeps every row.
 */
export function ColumnFilter({
    label,
    values,
    selected,
    onChange,
    ranges = false,
}: {
    label: string
    values: ColumnValue[]
    /** the values are a few ranges, such as "< 30 s", that need no search */
    ranges?: boolean
    selected: Set<string> | null
    onChange: (selected: Set<string> | null) => void
}) {
    const [open, setOpen] = useState(false)
    const [search, setSearch] = useState("")
    const box = useRef<HTMLDivElement>(null)
    useEffect(() => {
        if (!open) return
        function close(event: MouseEvent | KeyboardEvent) {
            if (event instanceof KeyboardEvent ? event.key === "Escape" : !box.current?.contains(event.target as Node))
                setOpen(false)
        }
        document.addEventListener("mousedown", close)
        document.addEventListener("keydown", close)
        return () => {
            document.removeEventListener("mousedown", close)
            document.removeEventListener("keydown", close)
        }
    }, [open])
    const needle = search.trim().toLowerCase()
    const matching = values.filter((item) => !needle || item.value.toLowerCase().includes(needle))
    const kept = (value: string) => !selected || selected.has(value)
    function toggle(value: string) {
        const next = new Set(selected ?? values.map((item) => item.value))
        if (next.has(value)) next.delete(value)
        else next.add(value)
        onChange(next.size === values.length && values.every((item) => next.has(item.value)) ? null : next)
    }
    return (
        <div ref={box} className="relative inline-block">
            <button
                type="button"
                aria-label={`Filter ${label}`}
                aria-pressed={!!selected}
                aria-expanded={open}
                className={cn(
                    "rounded-sm p-0.5 hover:text-foreground focus-visible:outline-2",
                    selected ? "text-primary" : "text-muted-foreground/60",
                )}
                onClick={() => setOpen(!open)}
            >
                <Filter className={cn("size-3.5", selected && "fill-current")} aria-hidden />
            </button>
            {open && (
                <div
                    role="dialog"
                    aria-label={`${label} values`}
                    className="absolute top-full left-0 z-30 mt-1 w-64 space-y-2 rounded-md border bg-popover p-2 text-sm font-normal text-popover-foreground shadow-md"
                >
                    {!ranges && (
                        <Input
                            autoFocus
                            aria-label={`Search ${label} values`}
                            placeholder="Search values…"
                            value={search}
                            onChange={(event) => setSearch(event.target.value)}
                        />
                    )}
                    <div className="flex gap-1">
                        <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => {
                                if (!needle) return onChange(null)
                                const next = new Set(selected ?? [])
                                matching.forEach((item) => next.add(item.value))
                                onChange(next.size >= values.length ? null : next)
                            }}
                        >
                            {needle ? "Add matches" : "Select all"}
                        </Button>
                        <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => onChange(needle ? new Set(matching.map((item) => item.value)) : new Set())}
                        >
                            {needle ? "Only matches" : "Clear"}
                        </Button>
                    </div>
                    <ul className="max-h-64 overflow-auto">
                        {matching.slice(0, SHOWN).map((item) => (
                            <li key={item.value}>
                                <label
                                    className={cn(
                                        "flex cursor-pointer items-center gap-2 rounded-sm px-1 py-0.5 hover:bg-muted",
                                        !item.count && "text-muted-foreground",
                                    )}
                                    title={item.count ? undefined : "No row left by the other filters has it"}
                                >
                                    <input
                                        type="checkbox"
                                        checked={kept(item.value)}
                                        onChange={() => toggle(item.value)}
                                    />
                                    <span className="min-w-0 flex-1 truncate" title={item.value}>
                                        {item.value}
                                    </span>
                                    <span className="text-xs text-muted-foreground tabular-nums">{item.count}</span>
                                </label>
                            </li>
                        ))}
                    </ul>
                    {matching.length > SHOWN && (
                        <p className="text-xs text-muted-foreground">
                            {matching.length - SHOWN} more: search to find them.
                        </p>
                    )}
                    {!matching.length && <p className="text-xs text-muted-foreground">No value matches.</p>}
                </div>
            )}
        </div>
    )
}
