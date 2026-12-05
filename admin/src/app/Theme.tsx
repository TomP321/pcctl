import { useEffect, useState, type ReactNode } from "react"
import { Button } from "@/components/ui/button"
import { Moon, Sun } from "lucide-react"
import { ThemeContext, useTheme } from "./theme-state"
import { Toaster } from "sonner"
export function ThemeProvider({ children }: { children: ReactNode }) {
    const [dark, setDark] = useState(
        () =>
            localStorage.getItem("admin-theme") === "dark" ||
            (!localStorage.getItem("admin-theme") && matchMedia("(prefers-color-scheme: dark)").matches),
    )
    useEffect(() => {
        document.documentElement.classList.toggle("dark", dark)
    }, [dark])
    function toggle() {
        localStorage.setItem("admin-theme", dark ? "light" : "dark")
        setDark(!dark)
    }
    return (
        <ThemeContext.Provider value={{ dark, toggle }}>
            {children}
            <Toaster theme={dark ? "dark" : "light"} />
        </ThemeContext.Provider>
    )
}
export function ThemeSwitch() {
    const { dark, toggle } = useTheme()
    return (
        <Button variant="ghost" size="icon" aria-label={dark ? "Light theme" : "Dark theme"} onClick={toggle}>
            {dark ? <Sun /> : <Moon />}
        </Button>
    )
}
