import { useEffect, useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { plain } from "@/api/client"
import { Button } from "@/components/ui/button"
import { QueryState, EmptyState } from "./states"
import { duration } from "@/lib/format"

function castEvents(text: string) {
    return text
        .split("\n")
        .slice(1)
        .flatMap((line) => {
            try {
                const value: unknown = JSON.parse(line)
                if (
                    Array.isArray(value) &&
                    typeof value[0] === "number" &&
                    value[1] === "o" &&
                    typeof value[2] === "string"
                )
                    // oxlint-disable-next-line eslint/no-control-regex -- Terminal escape sequences contain ESC.
                    return [{ time: value[0], text: value[2].replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "") }]
            } catch {
                /* An incomplete recording can have a partial final line. */
            }
            return []
        })
}
function Playback({ text }: { text: string }) {
    const events = useMemo(() => castEvents(text), [text])
    const end = events.at(-1)?.time ?? 0
    const [time, setTime] = useState(0)
    const [playing, setPlaying] = useState(false)
    const active = playing && time < end
    useEffect(() => {
        if (!active) return
        const timer = window.setInterval(() => setTime((value) => Math.min(end, value + 0.2)), 100)
        return () => window.clearInterval(timer)
    }, [active, end])
    if (!events.length) return <EmptyState>No terminal output recorded.</EmptyState>
    return (
        <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-3">
                <Button
                    variant="outline"
                    onClick={() => {
                        if (time >= end) {
                            setTime(0)
                            setPlaying(true)
                        } else setPlaying(!playing)
                    }}
                >
                    {active ? "Pause" : "Play"}
                </Button>
                <input
                    className="min-w-24 flex-1 accent-primary"
                    type="range"
                    min={0}
                    max={end || 1}
                    step={0.1}
                    value={time}
                    aria-label="Terminal playback position"
                    onChange={(e) => setTime(Number(e.target.value))}
                />
                <span className="text-xs text-muted-foreground">
                    {duration(time)} / {duration(end)}
                </span>
            </div>
            <pre
                className="max-h-[60vh] min-h-48 overflow-auto rounded-lg border bg-muted p-4 font-mono text-xs whitespace-pre-wrap"
                tabIndex={0}
            >
                {events
                    .filter((e) => e.time <= time)
                    .map((e) => e.text)
                    .join("")}
            </pre>
        </div>
    )
}
export function CastPlayer({ url }: { url: string }) {
    const query = useQuery({ queryKey: ["cast", url], queryFn: () => plain(url) })
    return <QueryState query={query}>{(text) => <Playback key={url} text={text} />}</QueryState>
}
