import { useEffect, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { Route, Routes } from "react-router"
import { authEvent, getKey } from "@/api/client"
import { Login } from "@/features/login/Login"
import { Sessions } from "@/features/sessions/Sessions"
import { SessionDetail } from "@/features/session/Session"
import { Trace } from "@/features/journal/Trace"
import { Commands } from "@/features/commands/Commands"
import { Recordings } from "@/features/recordings/Recordings"
import { Stats } from "@/features/stats/Stats"
import { Usage } from "@/features/usage/Usage"
import { Layout } from "./Layout"
import { EmptyState } from "@/components/states"
export function App() {
    const [authenticated, setAuthenticated] = useState(() => !!getKey())
    const [expired, setExpired] = useState(false)
    const queryClient = useQueryClient()
    useEffect(() => {
        const listener = (e: Event) => {
            setAuthenticated(false)
            setExpired(e instanceof CustomEvent && e.detail === true)
            queryClient.clear()
        }
        window.addEventListener(authEvent, listener)
        return () => window.removeEventListener(authEvent, listener)
    }, [queryClient])
    if (!authenticated)
        return (
            <Login
                expired={expired}
                onLogin={() => {
                    setExpired(false)
                    setAuthenticated(true)
                }}
            />
        )
    return (
        <Routes>
            <Route element={<Layout />}>
                <Route index element={<Sessions />} />
                <Route path="sessions/:id" element={<SessionDetail />} />
                <Route path="journal" element={<Trace kind="log" />} />
                <Route path="commands" element={<Commands />} />
                <Route path="recordings" element={<Recordings />} />
                <Route path="usage" element={<Usage />} />
                <Route path="stats" element={<Stats />} />
                <Route path="*" element={<EmptyState>Page not found.</EmptyState>} />
            </Route>
        </Routes>
    )
}
