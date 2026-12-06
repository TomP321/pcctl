import { fireEvent, screen } from "@testing-library/react"

/** Keep only one value of a column through its filter, then close the filter. */
export function keepOnly(scope: Pick<typeof screen, "getByRole" | "getByLabelText">, column: string, value: string) {
    fireEvent.click(scope.getByRole("button", { name: `Filter ${column}` }))
    fireEvent.click(scope.getByRole("button", { name: "Clear" }))
    fireEvent.click(scope.getByLabelText(new RegExp(`^${value}`)))
    fireEvent.keyDown(document, { key: "Escape" })
}
