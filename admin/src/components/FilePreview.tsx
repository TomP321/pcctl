import { useQuery } from "@tanstack/react-query"
import { plain } from "@/api/client"
import { CodeBlock } from "./CodeBlock"
import { Markdown } from "./Markdown"
import { QueryState, EmptyState } from "./states"
import { fileKind } from "@/lib/file-kind"
function TextPreview({ url, markdown }: { url: string; markdown: boolean }) {
    const query = useQuery({ queryKey: ["text", url], queryFn: () => plain(url) })
    return (
        <QueryState query={query}>
            {(text) => (markdown ? <Markdown text={text} base={url} /> : <CodeBlock text={text} />)}
        </QueryState>
    )
}
export function FilePreview({ url, name, size }: { url: string; name: string; size: number | null }) {
    switch (fileKind(name, size)) {
        case "image":
            return (
                <img
                    className="max-h-[65vh] max-w-full rounded-lg object-contain"
                    src={url}
                    alt={name}
                    loading="lazy"
                />
            )
        case "video":
            return (
                <video
                    className="max-h-[65vh] w-full rounded-lg bg-muted"
                    src={url}
                    controls
                    preload="metadata"
                    aria-label={name}
                />
            )
        case "audio":
            return <audio className="w-full" src={url} controls preload="metadata" aria-label={name} />
        case "pdf":
            return (
                <a className="underline" href={url} target="_blank" rel="noopener noreferrer">
                    Open PDF in new tab
                </a>
            )
        case "markdown":
            return <TextPreview url={url} markdown />
        case "text":
            return <TextPreview url={url} markdown={false} />
        default:
            return <EmptyState>Preview unavailable. Download the file to open it.</EmptyState>
    }
}
