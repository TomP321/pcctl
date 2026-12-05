import { useState } from "react"
import { login, type Identity } from "@/api/client"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { ShieldCheck } from "lucide-react"
export function Login({ onLogin, expired }: { onLogin: (identity: Identity) => void; expired?: boolean }) {
    const [username, setUsername] = useState("")
    const [password, setPassword] = useState("")
    const [error, setError] = useState("")
    const [busy, setBusy] = useState(false)
    return (
        <main className="grid min-h-screen place-items-center bg-muted/30 p-6">
            <Card className="w-full max-w-sm">
                <CardHeader>
                    <ShieldCheck className="mb-3 size-8" />
                    <CardTitle className="text-xl">Sandbox admin</CardTitle>
                    <CardDescription>Sign in to review recorded sessions and manage access.</CardDescription>
                </CardHeader>
                <CardContent>
                    <form
                        className="space-y-4"
                        onSubmit={async (e) => {
                            e.preventDefault()
                            setBusy(true)
                            setError("")
                            try {
                                onLogin(await login(username.trim(), password))
                            } catch (e) {
                                setError(e instanceof Error ? e.message : "Sign-in failed")
                            } finally {
                                setBusy(false)
                            }
                        }}
                    >
                        {(error || expired) && (
                            <Alert variant="destructive">
                                <AlertDescription>
                                    {error || "Your session has expired. Sign in again."}
                                </AlertDescription>
                            </Alert>
                        )}
                        <div className="space-y-2">
                            <Label htmlFor="username">Username</Label>
                            <Input
                                id="username"
                                autoComplete="username"
                                required
                                value={username}
                                onChange={(e) => setUsername(e.target.value)}
                            />
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="password">Password</Label>
                            <Input
                                id="password"
                                autoComplete="current-password"
                                type="password"
                                required
                                value={password}
                                onChange={(e) => setPassword(e.target.value)}
                            />
                        </div>
                        <Button className="w-full" disabled={busy || !username.trim() || !password} type="submit">
                            {busy ? "Checking…" : "Sign in"}
                        </Button>
                    </form>
                </CardContent>
            </Card>
        </main>
    )
}
