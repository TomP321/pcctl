import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { api, childPath } from "@/api/client"
import type { Entry } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Download, File, Folder, ChevronDown, ChevronRight } from "lucide-react"
import { bytes } from "@/lib/format"
import { QueryState, EmptyState } from "./states"
import { FilePreview } from "./FilePreview"
function FileRow({ entry, parent }: { entry: Entry; parent: string }) {
    const [open, setOpen] = useState(false)
    const url = childPath(parent, entry)
    return (
        <div className="border-b last:border-0">
            <div className="flex items-center gap-2 px-2 py-1">
                <Button
                    variant="ghost"
                    className="min-w-0 flex-1 justify-start"
                    onClick={() => setOpen(!open)}
                    aria-expanded={open}
                >
                    {open ? <ChevronDown /> : <ChevronRight />}
                    {entry.dir ? <Folder /> : <File />}
                    <span className="truncate">{entry.name}</span>
                </Button>
                <span className="text-xs text-muted-foreground">{bytes(entry.size)}</span>
                {!entry.dir && (
                    <Button asChild variant="ghost" size="icon">
                        <a href={url} download={entry.name} aria-label={"Download " + entry.name}>
                            <Download />
                        </a>
                    </Button>
                )}
            </div>
            {open && (
                <div className="p-3 pl-5">
                    {entry.dir ? (
                        <FolderList url={url} />
                    ) : (
                        <FilePreview url={url} name={entry.name} size={entry.size} />
                    )}
                </div>
            )}
        </div>
    )
}
function FolderList({ url }: { url: string }) {
    const query = useQuery({ queryKey: ["listing", url], queryFn: () => api.listing(url) })
    return <QueryState query={query}>{(listing) => <FileList entries={listing.entries} url={url} />}</QueryState>
}
export function FileList({ entries, url }: { entries: Entry[]; url: string }) {
    return entries.length ? (
        <div className="rounded-lg border">
            {entries.map((entry) => (
                <FileRow key={entry.name} entry={entry} parent={url} />
            ))}
        </div>
    ) : (
        <EmptyState />
    )
}
