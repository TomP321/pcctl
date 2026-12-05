import { useQuery } from "@tanstack/react-query"
import { api, workspacePath, zipPath } from "@/api/client"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { FolderList } from "@/components/FileList"
import { QueryState, EmptyState } from "@/components/states"
import { bytes } from "@/lib/format"
import { Download } from "lucide-react"

export function Workspace({ id }: { id: string }) {
    const query = useQuery({ queryKey: ["workspace", id], queryFn: () => api.workspace(id), refetchInterval: 10000 })
    return (
        <QueryState query={query}>
            {(roots) =>
                roots.length ? (
                    <div className="space-y-4">
                        {roots.map((root) => {
                            const zipUrl = zipPath(id, root.name)
                            return (
                                <Card key={root.name}>
                                    <CardHeader className="flex flex-wrap items-center justify-between gap-3">
                                        <div className="space-y-1">
                                            <CardTitle>
                                                {root.kind === "session" ? "Session container" : root.name}
                                            </CardTitle>
                                            <p className="text-sm text-muted-foreground">
                                                {bytes(root.size)} · {root.files} {root.files === 1 ? "file" : "files"}
                                            </p>
                                        </div>
                                        <Button asChild variant="outline">
                                            <a href={zipUrl} download={root.name + ".zip"}>
                                                <Download /> Download .zip
                                            </a>
                                        </Button>
                                    </CardHeader>
                                    <CardContent>
                                        <FolderList url={workspacePath(id, root.name)} zipUrl={zipUrl} />
                                    </CardContent>
                                </Card>
                            )
                        })}
                    </div>
                ) : (
                    <EmptyState>No workspace files for this session.</EmptyState>
                )
            }
        </QueryState>
    )
}
