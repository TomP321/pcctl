import { describe, expect, it } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router"
import { Docs } from "@/features/docs/Docs"
import { filled, linkTarget, slug } from "@/features/docs/guides"

describe("Docs", () => {
    it("opens the repository's files on GitHub and keeps headings in the page", () => {
        expect(linkTarget("../../README.md")).toBe("https://github.com/TomP321/pcctl/blob/main/sandbox/README.md")
        expect(linkTarget("../README.md")).toBe("https://github.com/TomP321/pcctl/blob/main/sandbox/docs/README.md")
        expect(linkTarget("https://claude.com/docs")).toBe("https://claude.com/docs")
        expect(linkTarget("#claude-desktop")).toBe("#claude-desktop")
    })

    it("fills the address and the key into the commands", () => {
        expect(slug("From a MacBook, from scratch")).toBe("from-a-macbook-from-scratch")
        expect(filled("https://HOST/mcp Bearer KEY KEYS", "box.example", "")).toBe(
            "https://box.example/mcp Bearer KEY KEYS",
        )
        expect(filled("Bearer KEY KEYS", "h", "sbx_1")).toBe("Bearer sbx_1 KEYS")
    })

    it("shows the clients guide with the address and the key typed in its commands", () => {
        render(
            <MemoryRouter>
                <Docs />
            </MemoryRouter>,
        )
        expect(screen.getByRole("heading", { name: "From a MacBook, from scratch" })).toHaveAttribute(
            "id",
            "from-a-macbook-from-scratch",
        )
        fireEvent.change(screen.getByLabelText("API key for the commands"), { target: { value: "sbx_fixture" } })
        const command = screen.getByText(/claude mcp add/)
        expect(command).toHaveTextContent("Authorization: Bearer sbx_fixture")
        expect(command).toHaveTextContent(`https://${location.host}/mcp`)
        fireEvent.change(screen.getByLabelText("Address for HOST"), { target: { value: "box.example" } })
        expect(screen.getByText(/claude mcp add/)).toHaveTextContent("https://box.example/mcp")
        expect(screen.getAllByText("https://box.example/mcp").length).toBeGreaterThan(0)
        expect(screen.queryByRole("heading", { name: "The tools" })).toBeNull()
    })
})
