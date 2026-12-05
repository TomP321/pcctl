import { useState } from "react"
import { Input } from "@/components/ui/input"
import { EmptyState } from "./states"
export function CodeBlock({ text, filter = false }: { text: string; filter?: boolean }) {
    const [search, setSearch] = useState("")
    const visible = search
        ? text
              .split("\n")
              .filter((line) => line.toLowerCase().includes(search.toLowerCase()))
              .join("\n")
        : text
    return (
        <div className="space-y-3">
            {filter && (
                <Input
                    aria-label="Filter lines"
                    placeholder="Filter lines…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                />
            )}
            {visible.trim() ? (
                <pre
                    className="max-h-[70vh] overflow-auto rounded-lg border bg-muted/30 p-4 font-mono text-xs leading-relaxed"
                    tabIndex={0}
                >
                    {visible}
                </pre>
            ) : (
                <EmptyState>No matching records.</EmptyState>
            )}
        </div>
    )
}
