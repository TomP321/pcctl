import { useEffect, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { Route, Routes } from "react-router"
import { authEvent, me, type Identity } from "@/api/client"
import { Login } from "@/features/login/Login"
import { Sessions } from "@/features/sessions/Sessions"
import { SessionDetail } from "@/features/session/Session"
import { Stats } from "@/features/stats/Stats"
import { Usage } from "@/features/usage/Usage"
import { Accounts } from "@/features/settings/Accounts"
import { Updates } from "@/features/settings/Updates"
import { Docs } from "@/features/docs/Docs"
import { Keys } from "@/features/settings/Keys"
import { Prices } from "@/features/settings/Prices"
import { Users } from "@/features/settings/Users"
import { Layout } from "./Layout"
import { EmptyState } from "@/components/states"
export function App() {
    const [identity, setIdentity] = useState<Identity | null>(null)
    const [checking, setChecking] = useState(true)
    const [expired, setExpired] = useState(false)
    const queryClient = useQueryClient()
    useEffect(() => {
        const listener = (e: Event) => {
            setIdentity(null)
            setExpired(e instanceof CustomEvent && e.detail === true)
            queryClient.clear()
        }
        window.addEventListener(authEvent, listener)
        return () => window.removeEventListener(authEvent, listener)
    }, [queryClient])
    useEffect(() => {
        let active = true
        void me()
            .then((value) => {
                if (active) setIdentity(value)
            })
            .catch(() => {})
            .finally(() => {
                if (active) setChecking(false)
            })
        return () => {
            active = false
        }
    }, [])
    if (checking) return <EmptyState>Checking session…</EmptyState>
    if (!identity)
        return (
            <Login
                expired={expired}
                onLogin={(value) => {
                    setExpired(false)
                    setIdentity(value)
                }}
            />
        )
    return (
        <Routes>
            <Route element={<Layout identity={identity} />}>
                <Route index element={<Sessions />} />
                <Route path="sessions/:id" element={<SessionDetail />} />
                <Route path="usage" element={<Usage />} />
                <Route path="stats" element={<Stats />} />
                <Route path="docs" element={<Docs />} />
                <Route path="settings/accounts" element={<Accounts />} />
                <Route path="settings/updates" element={<Updates />} />
                <Route path="settings/keys" element={<Keys />} />
                <Route path="settings/users" element={<Users identity={identity} />} />
                <Route path="settings/prices" element={<Prices />} />
                <Route path="*" element={<EmptyState>Page not found.</EmptyState>} />
            </Route>
        </Routes>
    )
}
