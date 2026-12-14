import { Fragment, useState } from "react"
import { useQueries, useQuery } from "@tanstack/react-query"
import { Link, useNavigate, useParams } from "react-router"
import { api, optional, plain, sessionPath, zipPath } from "@/api/client"
import { Heading } from "@/app/heading"
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs"
import { QueryState, EmptyState } from "@/components/states"
import { CodeBlock } from "@/components/CodeBlock"
import { Markdown } from "@/components/Markdown"
import { FileList } from "@/components/FileList"
import { OverviewPanel, Summary } from "./Overview"
import { useSessionUsage } from "./use-session-usage"
import { Screenshots, Videos, Terminal } from "./Media"
import { Workspace } from "./Workspace"
import { Network } from "@/features/requests/Network"
import { Replay } from "./replay/Replay"
import { Download, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/CopyButton"
import { DeleteSessions } from "@/features/sessions/DeleteSessions"

const tabs = [
    { label: "Conversation", folder: "messages", file: "transcript.md" },
    { label: "Commands", folder: "log", file: "exec.log" },
    { label: "Journal", folder: "log", file: "journal.log" },
    { label: "Input", folder: "input" },
    { label: "Output", folder: "output" },
    { label: "Screenshots", folder: "screenshot" },
    { label: "Video", folder: "video" },
    { label: "Terminal", folder: "terminal" },
]
const directories = [...new Set(tabs.map((tab) => tab.folder))]
function RecordedText({ url, conversation }: { url: string; conversation: boolean }) {
    const query = useQuery({ queryKey: ["text", url], queryFn: () => optional(plain(url)), refetchInterval: 10000 })
    return (
        <QueryState query={query}>
            {(text) =>
                text ? (
                    <div className="space-y-3">
                        <div className="flex justify-end">
                            <CopyButton text={text} label="Copy all" what={conversation ? "Conversation" : "Text"} />
                        </div>
                        {conversation ? <Markdown text={text} base={url} /> : <CodeBlock text={text} filter />}
                    </div>
                ) : (
                    <EmptyState />
                )
            }
        </QueryState>
    )
}
export function SessionDetail() {
    const { id = "" } = useParams()
    return <SessionPage key={id} id={id} />
}
function SessionPage({ id }: { id: string }) {
    const [selected, setSelected] = useState<string | null>(null)
    const usage = useSessionUsage(id)
    const navigate = useNavigate()
    const [deleting, setDeleting] = useState(false)
    const status = useQuery({ queryKey: ["status"], queryFn: () => api.status(), refetchInterval: 10000 })
    const sessions = useQuery({
        queryKey: ["sessions"],
        queryFn: api.sessions,
        enabled: status.data?.can_delete === true,
        refetchInterval: 10000,
    })
    const session = sessions.data?.find((row) => row.id === id)
    const listings = useQueries({
        queries: directories.map((folder) => ({
            queryKey: ["listing", sessionPath(id, folder)],
            queryFn: () => optional(api.listing(sessionPath(id, folder))),
            refetchInterval: 10000,
        })),
    })
    const panels = tabs.map((tab) => {
        const query = listings[directories.indexOf(tab.folder)]
        const entries = query.data?.entries ?? []
        const present = tab.file
            ? entries.some((e) => e.name === tab.file && !!e.size)
            : tab.folder === "video"
              ? entries.some((e) => e.name.endsWith(".mp4"))
              : entries.length > 0
        return { ...tab, query, disabled: !query.isPending && !query.error && !present }
    })
    const hasVideo =
        listings[directories.indexOf("video")].data?.entries.some(
            (entry) => !entry.dir && entry.name.endsWith(".mp4") && !entry.name.endsWith(".part.mp4"),
        ) ?? false
    const activeTab = selected && (selected !== "Replay" || hasVideo) ? selected : hasVideo ? "Replay" : "Overview"
    return (
        <>
            <Link className="text-sm text-muted-foreground underline-offset-4 hover:underline" to="/">
                ← Sessions
            </Link>
            <Heading
                title="Session detail"
                description={
                    usage.data?.usage
                        ? [usage.data.usage.client, usage.data.usage.key, id].filter(Boolean).join(" · ")
                        : id
                }
            >
                <div className="flex flex-wrap gap-2">
                    <Button asChild variant="outline">
                        <a href={zipPath(id)} download={`session-${id.slice(0, 8)}.zip`}>
                            <Download /> Download session (.zip)
                        </a>
                    </Button>
                    {status.data?.can_delete && (
                        <span title={session?.active !== false ? "Active sessions cannot be deleted." : undefined}>
                            <Button
                                variant="destructive"
                                disabled={session?.active !== false}
                                onClick={() => setDeleting(true)}
                            >
                                <Trash2 /> Delete session
                            </Button>
                        </span>
                    )}
                </div>
            </Heading>
            {deleting && session && (
                <DeleteSessions
                    sessions={[session]}
                    onClose={() => setDeleting(false)}
                    onDeleted={(ids) => {
                        if (ids.length) void navigate("/")
                    }}
                />
            )}
            {usage.data?.usage && <Summary usage={usage.data.usage} />}
            <Tabs value={activeTab} onValueChange={setSelected}>
                <TabsList className="h-auto flex-wrap justify-start">
                    {hasVideo && <TabsTrigger value="Replay">Replay</TabsTrigger>}
                    <TabsTrigger value="Overview">Overview</TabsTrigger>
                    {panels.map((panel) => (
                        <Fragment key={panel.label}>
                            <TabsTrigger value={panel.label} disabled={panel.disabled}>
                                {panel.label}
                            </TabsTrigger>
                            {panel.label === "Journal" && <TabsTrigger value="Network">Network</TabsTrigger>}
                            {panel.label === "Output" && <TabsTrigger value="Files">Files</TabsTrigger>}
                        </Fragment>
                    ))}
                </TabsList>
                {hasVideo && (
                    <TabsContent value="Replay" className="pt-4">
                        <Replay id={id} />
                    </TabsContent>
                )}
                <TabsContent value="Overview" className="pt-4">
                    <OverviewPanel id={id} />
                </TabsContent>
                <TabsContent value="Network" className="pt-4">
                    <Network id={id} />
                </TabsContent>
                <TabsContent value="Files" className="pt-4">
                    <Workspace id={id} />
                </TabsContent>
                {panels.map(({ label, folder, file, query }) => (
                    <TabsContent key={label} value={label} className="pt-4">
                        <QueryState query={query}>
                            {(listing) => {
                                const entries = listing?.entries ?? [],
                                    url = sessionPath(id, folder)
                                if (file)
                                    return (
                                        <RecordedText
                                            url={sessionPath(id, folder + "/" + file)}
                                            conversation={label === "Conversation"}
                                        />
                                    )
                                if (label === "Screenshots") return <Screenshots entries={entries} url={url} />
                                if (label === "Video") return <Videos entries={entries} url={url} />
                                if (label === "Terminal") return <Terminal entries={entries} url={url} />
                                return <FileList entries={entries} url={url} zipUrl={zipPath(id, "record", folder)} />
                            }}
                        </QueryState>
                    </TabsContent>
                ))}
            </Tabs>
        </>
    )
}
