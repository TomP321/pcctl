import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { BrowserRouter } from "react-router"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ThemeProvider } from "@/app/Theme"
import { ApiError } from "@/api/client"
import { App } from "@/app/App"
import "./index.css"
const client = new QueryClient({
    defaultOptions: {
        queries: {
            retry: (attempt, error) => !(error instanceof ApiError && error.status < 500) && attempt < 2,
            staleTime: 5000,
        },
    },
})
createRoot(document.getElementById("root")!).render(
    <StrictMode>
        <QueryClientProvider client={client}>
            <BrowserRouter basename="/admin">
                <TooltipProvider>
                    <ThemeProvider>
                        <App />
                    </ThemeProvider>
                </TooltipProvider>
            </BrowserRouter>
        </QueryClientProvider>
    </StrictMode>,
)
