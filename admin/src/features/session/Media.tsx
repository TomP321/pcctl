import { useQuery } from "@tanstack/react-query"
import { plain } from "@/api/client"
import { QueryState } from "@/components/states"
import { CodeBlock } from "@/components/CodeBlock"
import { useRef, useState } from "react"
import { childPath } from "@/api/client"
import type { Entry } from "@/api/types"
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { ChevronLeft, ChevronRight } from "lucide-react"
import { FilePreview } from "@/components/FilePreview"
import { EmptyState } from "@/components/states"
export function Screenshots({ entries, url }: { entries: Entry[]; url: string }) {
    const trigger = useRef<HTMLButtonElement | null>(null)
    const [selected, setSelected] = useState<number | null>(null)
    const pictures = entries.filter((e) => !e.dir)
    const current = selected === null ? undefined : pictures[selected]
    function step(delta: number) {
        setSelected((i) => (i === null ? null : (i + delta + pictures.length) % pictures.length))
    }
    return (
        <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
                {pictures.map((pic, i) => (
                    <button
                        key={pic.name}
                        className="overflow-hidden rounded-lg border text-left focus-visible:ring-2"
                        onClick={(e) => {
                            trigger.current = e.currentTarget
                            setSelected(i)
                        }}
                    >
                        <img
                            className="aspect-video w-full bg-muted object-contain"
                            src={childPath(url, pic)}
                            alt={pic.name}
                            loading="lazy"
                        />
                        <span className="block truncate p-2 text-xs">{pic.name}</span>
                    </button>
                ))}
            </div>
            <Dialog
                open={current !== undefined}
                onOpenChange={(open) => {
                    if (!open) setSelected(null)
                }}
            >
                <DialogContent
                    className="max-w-[95vw] sm:max-w-[90vw]"
                    onCloseAutoFocus={(e) => {
                        e.preventDefault()
                        trigger.current?.focus()
                    }}
                    onKeyDown={(e) => {
                        if (e.key === "ArrowLeft") {
                            e.preventDefault()
                            step(-1)
                        }
                        if (e.key === "ArrowRight") {
                            e.preventDefault()
                            step(1)
                        }
                    }}
                >
                    <DialogTitle>{current?.name}</DialogTitle>
                    <DialogDescription>Use the arrow keys to navigate screenshots.</DialogDescription>
                    {current && (
                        <img
                            className="mx-auto max-h-[75vh] object-contain"
                            src={childPath(url, current)}
                            alt={current.name}
                        />
                    )}
                    <div className="flex justify-center gap-3">
                        <Button variant="outline" onClick={() => step(-1)} aria-label="Previous screenshot">
                            <ChevronLeft />
                        </Button>
                        <span className="self-center">
                            {(selected ?? 0) + 1} / {pictures.length}
                        </span>
                        <Button variant="outline" onClick={() => step(1)} aria-label="Next screenshot">
                            <ChevronRight />
                        </Button>
                    </div>
                </DialogContent>
            </Dialog>
        </>
    )
}
export function Videos({ entries, url }: { entries: Entry[]; url: string }) {
    const videos = entries.filter((e) => !e.dir && e.name.endsWith(".mp4"))
    return videos.length ? (
        <div className="space-y-5">
            {videos.map((e) => (
                <section key={e.name} className="space-y-2">
                    <h3 className="font-medium">{e.name}</h3>
                    <FilePreview url={childPath(url, e)} name={e.name} size={e.size} />
                </section>
            ))}
        </div>
    ) : (
        <EmptyState />
    )
}
export function Terminal({ entries, url }: { entries: Entry[]; url: string }) {
    return (
        <div className="space-y-4">
            {entries
                .filter((e) => !e.dir)
                .map((e) => (
                    <section key={e.name} className="space-y-2">
                        <h3 className="font-medium">{e.name}</h3>
                        {e.name.endsWith(".txt") ? (
                            <TerminalText url={childPath(url, e)} />
                        ) : (
                            <a
                                className="underline"
                                href={childPath(url, e)}
                                target="_blank"
                                rel="noopener noreferrer"
                                download={e.name.endsWith(".cast") ? e.name : undefined}
                            >
                                {e.name.endsWith(".html") ? "Open playback in new tab" : "Download recording"}
                            </a>
                        )}
                    </section>
                ))}
        </div>
    )
}
function TerminalText({ url }: { url: string }) {
    const query = useQuery({ queryKey: ["text", url], queryFn: () => plain(url) })
    return <QueryState query={query}>{(text) => <CodeBlock text={text} />}</QueryState>
}
