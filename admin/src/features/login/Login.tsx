import { useState } from "react"
import { api, saveKey } from "@/api/client"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { ShieldCheck } from "lucide-react"
export function Login({ onLogin, expired }: { onLogin: () => void; expired?: boolean }) {
    const [key, setKey] = useState("")
    const [error, setError] = useState("")
    const [busy, setBusy] = useState(false)
    return (
        <main className="grid min-h-screen place-items-center bg-muted/30 p-6">
            <Card className="w-full max-w-sm">
                <CardHeader>
                    <ShieldCheck className="mb-3 size-8" />
                    <CardTitle className="text-xl">Sandbox admin</CardTitle>
                    <CardDescription>
                        Sign in to review recorded sessions and manage them with an admin key.
                    </CardDescription>
                </CardHeader>
                <CardContent>
                    <form
                        className="space-y-4"
                        onSubmit={async (e) => {
                            e.preventDefault()
                            setBusy(true)
                            setError("")
                            try {
                                await api.status(key.trim())
                                saveKey(key.trim())
                                onLogin()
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
                                    {error || "Your key is no longer valid. Sign in again."}
                                </AlertDescription>
                            </Alert>
                        )}
                        <div className="space-y-2">
                            <Label htmlFor="api-key">API key</Label>
                            <Input
                                id="api-key"
                                autoComplete="current-password"
                                type="password"
                                required
                                value={key}
                                onChange={(e) => setKey(e.target.value)}
                            />
                        </div>
                        <Button className="w-full" disabled={busy || !key.trim()} type="submit">
                            {busy ? "Checking…" : "Sign in"}
                        </Button>
                    </form>
                </CardContent>
            </Card>
        </main>
    )
}
