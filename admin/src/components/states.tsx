import type { ReactNode } from "react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Skeleton } from "@/components/ui/skeleton"
import { Archive, AlertCircle } from "lucide-react"
export function EmptyState({ children = "Nothing recorded yet." }: { children?: ReactNode }) {
    return (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed p-12 text-center text-muted-foreground">
            <Archive className="size-8" aria-hidden />
            {children}
        </div>
    )
}
export function Loading() {
    return (
        <div aria-label="Loading" role="status" className="space-y-3">
            {[0, 1, 2, 3].map((i) => (
                <Skeleton key={i} className="h-12 w-full" />
            ))}
        </div>
    )
}
export function Failure({ error }: { error: unknown }) {
    return (
        <Alert variant="destructive">
            <AlertCircle />
            <AlertTitle>Could not load records</AlertTitle>
            <AlertDescription>{error instanceof Error ? error.message : String(error)}</AlertDescription>
        </Alert>
    )
}
export function QueryState<T>({
    query,
    children,
}: {
    query: { isPending: boolean; error: unknown; data: T | undefined }
    children: (value: T) => ReactNode
}) {
    if (query.isPending) return <Loading />
    if (query.error) return <Failure error={query.error} />
    return query.data === undefined ? <EmptyState /> : children(query.data)
}
