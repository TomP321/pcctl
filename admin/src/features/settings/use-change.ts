import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

/** A change to users or keys: refreshes the lists and reports the outcome in a toast. */
export function useChange<T, R>(work: (value: T) => Promise<R>, success: (value: T) => string | null) {
    const queryClient = useQueryClient()
    return useMutation({
        mutationFn: async (value: T) => ({ value, result: await work(value) }),
        onSuccess: ({ value }) => {
            void queryClient.invalidateQueries({ queryKey: ["admin"] })
            const message = success(value)
            if (message) toast.success(message)
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
    })
}
