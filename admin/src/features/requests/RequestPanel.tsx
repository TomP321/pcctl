import { useQuery } from "@tanstack/react-query"
import { api } from "@/api/client"
import type { RequestDetail, RequestMessage, RequestRow } from "@/api/types"
import { CodeBlock } from "@/components/CodeBlock"
import { QueryState } from "@/components/states"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { bytes, date } from "@/lib/format"
import { address, bodyText, elapsed, machineLabel, outcome } from "./request-rows"
function Message({ title, message }: { title: string; message: RequestMessage | undefined }) {
    if (!message) return null
    const text = bodyText(message)
    return (
        <section className="space-y-2" aria-label={title}>
            <h3 className="text-sm font-semibold">{title}</h3>
            <dl className="grid grid-cols-[minmax(8rem,auto)_1fr] gap-x-3 gap-y-1 font-mono text-xs">
                {message.headers.map(([name, value], index) => (
                    <div key={index} className="contents">
                        <dt className="text-muted-foreground">{name}</dt>
                        <dd className="break-all">{value}</dd>
                    </div>
                ))}
            </dl>
            {message.size === 0 ? (
                <p className="text-xs text-muted-foreground">No body.</p>
            ) : (
                <>
                    <p className="text-xs text-muted-foreground">
                        Body: {bytes(message.size)}
                        {message.clipped && ", only its first part was kept"}
                        {message.coding && `, still encoded as ${message.coding}`}
                        {text == null && ", not text: shown as base64"}.
                    </p>
                    <CodeBlock text={text ?? message.base64 ?? ""} />
                </>
            )}
        </section>
    )
}
function Facts({ detail }: { detail: RequestDetail }) {
    const facts: [string, string][] = [
        ["When", date(detail.t)],
        ["Took", elapsed(detail.ms)],
        ["Outcome", outcome(detail)],
        ["Container", machineLabel(detail.machine)],
        ["Program", detail.program ? `${detail.program} (pid ${detail.pid})` : "not found"],
    ]
    if (detail.command) facts.push(["Command", detail.command])
    if (detail.reason) facts.push(["Not read because", detail.reason])
    if (detail.error) facts.push(["Error", detail.error])
    if (detail.upgraded != null) facts.push(["Upgraded to", detail.upgraded || "another protocol"])
    if (detail.sent != null) facts.push(["Sent", bytes(detail.sent)])
    if (detail.received != null) facts.push(["Received", bytes(detail.received)])
    return (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
            {facts.map(([name, value]) => (
                <div key={name} className="contents">
                    <dt className="text-muted-foreground">{name}</dt>
                    <dd className="break-all">{value}</dd>
                </div>
            ))}
        </dl>
    )
}
/** The side panel of one request: what it was, its headers and the first part of its bodies. */
export function RequestPanel({
    row,
    onClose,
    container,
}: {
    row: RequestRow | null
    onClose: () => void
    container?: HTMLElement | null
}) {
    const detail = useQuery({
        queryKey: ["request", row?.id],
        queryFn: () => api.request(row!.id),
        enabled: row != null,
    })
    return (
        <Sheet open={row != null} onOpenChange={(open) => !open && onClose()}>
            <SheetContent
                container={container}
                className="gap-0 overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-3xl"
            >
                {row && (
                    <>
                        <SheetHeader>
                            <SheetTitle className="break-all">
                                {row.kind === "tunnel" ? "Tunnel" : row.method} {address(row)}
                            </SheetTitle>
                            <SheetDescription>
                                {row.kind === "tunnel"
                                    ? "This connection was carried without being read."
                                    : "Secret headers and the fields that carry a credential are masked; the rest is as it was sent."}
                            </SheetDescription>
                        </SheetHeader>
                        <div className="space-y-6 px-4 pb-6">
                            <QueryState query={detail}>
                                {(found) => (
                                    <>
                                        <Facts detail={found} />
                                        <Message title="Request" message={found.request} />
                                        <Message title="Response" message={found.response} />
                                    </>
                                )}
                            </QueryState>
                        </div>
                    </>
                )}
            </SheetContent>
        </Sheet>
    )
}
