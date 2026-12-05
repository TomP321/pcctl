import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { api, recordingPath } from "@/api/client"
import type { Recording } from "@/api/types"
import { Heading } from "@/app/heading"
import { QueryState, EmptyState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { CastPlayer } from "@/components/CastPlayer"
import { FilePreview } from "@/components/FilePreview"
import { bytes, date } from "@/lib/format"
function RecordingList({ records }: { records: Recording[] }) {
    const [selected, setSelected] = useState<string | null>(null)
    const current = records.find((r) => r.path === selected)
    return records.length ? (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
            <div className="max-h-[70vh] overflow-auto rounded-lg border">
                {[...records].reverse().map((r) => (
                    <Button
                        key={r.path}
                        variant={selected === r.path ? "secondary" : "ghost"}
                        className="h-auto w-full justify-start rounded-none border-b p-3 text-left"
                        onClick={() => setSelected(r.path)}
                    >
                        <span className="min-w-0">
                            <span className="block truncate">{r.path}</span>
                            <span className="block text-xs text-muted-foreground">
                                {date(r.modified)} · {bytes(r.bytes)}
                            </span>
                        </span>
                    </Button>
                ))}
            </div>
            <div className="space-y-3">
                {current ? (
                    <>
                        <h2 className="font-medium break-all">{current.path}</h2>
                        {current.path.endsWith(".cast") ? (
                            <CastPlayer url={recordingPath(current.path)} />
                        ) : (
                            <FilePreview url={recordingPath(current.path)} name={current.path} size={current.bytes} />
                        )}
                        <a className="underline" href={recordingPath(current.path)} download>
                            Download recording
                        </a>
                    </>
                ) : (
                    <EmptyState>Select a recording to play it.</EmptyState>
                )}
            </div>
        </div>
    ) : (
        <EmptyState />
    )
}
export function Recordings() {
    const [period, setPeriod] = useState("all")
    const query = useQuery({ queryKey: ["recordings"], queryFn: api.recordings, refetchInterval: 10000 })
    return (
        <>
            <Heading title="Recordings" description="Continuous screen and terminal recordings.">
                <select
                    className="rounded-md border bg-background p-2 text-sm"
                    aria-label="Recording period"
                    value={period}
                    onChange={(e) => setPeriod(e.target.value)}
                >
                    <option value="all">All time</option>
                    <option value="1">Past hour</option>
                    <option value="24">Past day</option>
                    <option value="168">Past week</option>
                    <option value="720">Past month</option>
                </select>
            </Heading>
            <QueryState query={query}>
                {(records) => (
                    <RecordingList
                        records={
                            period === "all"
                                ? records
                                : records.filter(
                                      (r) =>
                                          new Date(r.modified.replace(" ", "T")).getTime() >=
                                          Date.now() - Number(period) * 3600000,
                                  )
                        }
                    />
                )}
            </QueryState>
        </>
    )
}
