import { useQuery } from "@tanstack/react-query"
import { api, optional, plain, sessionPath } from "@/api/client"
export function useSessionUsage(id: string) {
    return useQuery({
        queryKey: ["usage", id],
        queryFn: async () => {
            const usage = await optional(api.usage(id))
            return usage
                ? { usage, text: null }
                : { usage: null, text: await optional(plain(sessionPath(id, "log/usage.txt"))) }
        },
        refetchInterval: 10000,
    })
}
