import { Children, isValidElement, useEffect, useState, type ReactNode } from "react"
import { useLocation } from "react-router"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import { Heading } from "@/app/heading"
import { CopyButton } from "@/components/CopyButton"
import { Input } from "@/components/ui/input"
import { filled, GUIDE, linkTarget, slug } from "./guides"

// the guide names them in its prose: those stay
const PLACEHOLDERS = ["HOST", "KEY"]

function textOf(node: ReactNode): string {
    if (typeof node === "string" || typeof node === "number") return String(node)
    if (Array.isArray(node)) return node.map(textOf).join("")
    if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children)
    return ""
}

function Guide({ host, apiKey }: { host: string; apiKey: string }) {
    const heading =
        (Tag: "h1" | "h2" | "h3") =>
        ({ children }: { children?: ReactNode }) => <Tag id={slug(textOf(children))}>{children}</Tag>
    return (
        <article className="min-w-0 space-y-3 break-words [&_:not(pre)>code]:rounded [&_:not(pre)>code]:bg-muted [&_:not(pre)>code]:px-1 [&_code]:font-mono [&_code]:text-[0.85em] [&_h1]:text-2xl [&_h1]:font-semibold [&_h2]:mt-8 [&_h2]:text-lg [&_h2]:font-semibold [&_h3]:mt-6 [&_h3]:font-semibold [&_li]:ml-5 [&_li]:list-disc [&_p]:my-3 [&_table]:text-sm [&_td]:border [&_td]:p-2 [&_td]:align-top [&_th]:border [&_th]:p-2 [&_th]:text-left">
            <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                    h1: heading("h1"),
                    h2: heading("h2"),
                    h3: heading("h3"),
                    code: ({ className, children }) => (
                        <code className={className}>
                            {typeof children === "string" && !PLACEHOLDERS.includes(children)
                                ? filled(children, host, apiKey)
                                : children}
                        </code>
                    ),
                    a: ({ href, children }) => {
                        const target = href ? linkTarget(href) : ""
                        return target ? (
                            <a
                                className="underline"
                                href={target}
                                {...(target.startsWith("#") ? {} : { target: "_blank", rel: "noopener noreferrer" })}
                            >
                                {children}
                            </a>
                        ) : (
                            <span>{children}</span>
                        )
                    },
                    pre: ({ children }) => {
                        const code = filled(textOf(Children.toArray(children)), host, apiKey)
                        return (
                            <div className="relative">
                                <pre className="overflow-auto rounded-md bg-muted p-3 pr-20 text-xs">{code}</pre>
                                <div className="absolute top-1.5 right-1.5">
                                    <CopyButton text={code.trimEnd()} what="Command" />
                                </div>
                            </div>
                        )
                    },
                    table: ({ children }) => (
                        <div className="overflow-x-auto">
                            <table>{children}</table>
                        </div>
                    ),
                }}
            >
                {GUIDE}
            </ReactMarkdown>
        </article>
    )
}

/** sandbox/docs/clients: how to connect a client, with the address and an optional key filled into its commands. */
export function Docs() {
    const { hash } = useLocation()
    const [apiKey, setApiKey] = useState("")
    const [host, setHost] = useState(location.host)
    useEffect(() => {
        const target = hash ? document.getElementById(decodeURIComponent(hash.slice(1))) : null
        target?.scrollIntoView()
    }, [hash])
    return (
        <>
            <Heading title="Docs" description="Connect a client to this sandbox's MCP." />
            <div className="min-w-0 space-y-4">
                <div className="flex flex-wrap items-center gap-2 rounded-lg border p-3 text-sm">
                    <span>HOST</span>
                    <Input
                        className="max-w-xs"
                        aria-label="Address for HOST"
                        value={host}
                        onChange={(event) => setHost(event.target.value.trim() || location.host)}
                    />
                    <span>KEY</span>
                    <Input
                        className="max-w-xs"
                        type="password"
                        autoComplete="off"
                        aria-label="API key for the commands"
                        placeholder="sbx_…"
                        value={apiKey}
                        onChange={(event) => setApiKey(event.target.value.trim())}
                    />
                    <span className="text-muted-foreground">Filled into the commands; the key stays in this page.</span>
                </div>
                <Guide host={host} apiKey={apiKey} />
            </div>
        </>
    )
}
