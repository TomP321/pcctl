import { useQuery } from "@tanstack/react-query"
import { Link, Outlet, useLocation } from "react-router"
import { toast } from "sonner"
import {
    Archive,
    ChartNoAxesCombined,
    ChartColumn,
    List,
    LogOut,
    ShieldCheck,
    KeyRound,
    Users,
    BadgeDollarSign,
    UserRoundCog,
    ArrowUpCircle,
    BookOpen,
} from "lucide-react"
import {
    Sidebar,
    SidebarContent,
    SidebarFooter,
    SidebarGroup,
    SidebarGroupLabel,
    SidebarHeader,
    SidebarInset,
    SidebarMenu,
    SidebarMenuButton,
    SidebarMenuItem,
    SidebarProvider,
    SidebarTrigger,
} from "@/components/ui/sidebar"
import { api, signOut, type Identity } from "@/api/client"
import { ThemeSwitch } from "./Theme"
import { duration } from "@/lib/format"
import { Badge } from "@/components/ui/badge"
import { useUpdates } from "@/features/settings/update-check"
const nav = [
    { path: "/", label: "Sessions", icon: List },
    { path: "/usage", label: "Usage", icon: ChartNoAxesCombined },
    { path: "/stats", label: "Stats", icon: ChartColumn },
    { path: "/docs", label: "Docs", icon: BookOpen },
]
const settings = [
    { path: "/settings/accounts", label: "Accounts", icon: UserRoundCog },
    { path: "/settings/keys", label: "API keys", icon: KeyRound },
    { path: "/settings/users", label: "Users", icon: Users },
    { path: "/settings/prices", label: "Prices", icon: BadgeDollarSign },
    { path: "/settings/updates", label: "Updates", icon: ArrowUpCircle },
]
export function Layout({ identity }: { identity: Identity }) {
    const { pathname } = useLocation()
    const status = useQuery({ queryKey: ["status"], queryFn: () => api.status(), refetchInterval: 10000 })
    const value = status.data
    const updates = useUpdates()
    const suggested = updates.data?.suggestions.length ?? 0
    return (
        <SidebarProvider>
            <Sidebar>
                <SidebarHeader className="p-4">
                    <div className="flex items-center gap-2 font-semibold">
                        <ShieldCheck className="size-5" />
                        Sandbox admin
                    </div>
                    <span className="text-xs text-muted-foreground">Review session records</span>
                </SidebarHeader>
                <SidebarContent className="p-2">
                    <SidebarMenu>
                        {nav.map(({ path, label, icon: Icon }) => (
                            <SidebarMenuItem key={path}>
                                <SidebarMenuButton
                                    asChild
                                    isActive={pathname === path || (path === "/" && pathname.startsWith("/sessions/"))}
                                >
                                    <Link to={path}>
                                        <Icon />
                                        {label}
                                    </Link>
                                </SidebarMenuButton>
                            </SidebarMenuItem>
                        ))}
                    </SidebarMenu>
                    <SidebarGroup className="mt-auto px-0">
                        <SidebarGroupLabel>Settings</SidebarGroupLabel>
                        <SidebarMenu>
                            {settings.map(({ path, label, icon: Icon }) => (
                                <SidebarMenuItem key={path}>
                                    <SidebarMenuButton asChild isActive={pathname === path}>
                                        <Link to={path}>
                                            <Icon />
                                            {label}
                                            {path === "/settings/updates" && suggested > 0 && (
                                                <Badge className="ml-auto" aria-label={`${suggested} suggested`}>
                                                    {suggested}
                                                </Badge>
                                            )}
                                        </Link>
                                    </SidebarMenuButton>
                                </SidebarMenuItem>
                            ))}
                        </SidebarMenu>
                    </SidebarGroup>
                </SidebarContent>
                <SidebarFooter>
                    <span className="px-2 text-sm">{identity.username}</span>
                    <SidebarMenu>
                        <SidebarMenuItem>
                            <SidebarMenuButton
                                onClick={() => void signOut().catch(() => toast.error("Sign out failed. Try again."))}
                            >
                                <LogOut />
                                Sign out
                            </SidebarMenuButton>
                        </SidebarMenuItem>
                    </SidebarMenu>
                </SidebarFooter>
            </Sidebar>
            <SidebarInset className="min-w-0">
                <header className="sticky top-0 z-10 flex min-h-14 flex-wrap items-center gap-3 border-b bg-background px-4">
                    <SidebarTrigger />
                    <Badge variant="outline">
                        <Archive className="size-3" />{" "}
                        {status.error
                            ? "Monitor unavailable"
                            : !value
                              ? "Checking monitor…"
                              : value.recording.headless
                                ? "Headless"
                                : value.recording.alive
                                  ? "Recording"
                                  : "Not recording"}
                    </Badge>
                    {value && (
                        <span className="text-xs text-muted-foreground">
                            {value.store.free_gb} GB free ·{" "}
                            {value.sources.journal?.last_line
                                ? `Journal ${duration(value.now - value.sources.journal.last_line)} ago`
                                : "No journal yet"}
                        </span>
                    )}
                    <div className="ml-auto">
                        <ThemeSwitch />
                    </div>
                </header>
                <main className="mx-auto w-full max-w-[1600px] space-y-6 p-4 md:p-8">
                    <Outlet />
                </main>
            </SidebarInset>
        </SidebarProvider>
    )
}
