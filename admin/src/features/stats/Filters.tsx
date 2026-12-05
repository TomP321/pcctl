import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { bounds, periodLabel, presets, type Period } from "./period"

const select = "h-8 rounded-lg border border-input bg-background px-2 text-sm"

export function Filters({
    period,
    onPeriod,
    keyName,
    keys,
    onKey,
}: {
    period: Period
    onPeriod: (period: Period) => void
    keyName: string
    keys: { name: string; sessions: number }[]
    onKey: (key: string) => void
}) {
    const choices =
        keyName && !keys.some((key) => key.name === keyName) ? [...keys, { name: keyName, sessions: 0 }] : keys
    return (
        <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-3">
                <div role="group" aria-label="Period" className="inline-flex flex-wrap rounded-lg border p-0.5">
                    {presets.map((preset) => (
                        <Button
                            key={preset.id}
                            size="sm"
                            variant={period.preset === preset.id ? "secondary" : "ghost"}
                            aria-pressed={period.preset === preset.id}
                            onClick={() =>
                                onPeriod(
                                    preset.id === "custom"
                                        ? { preset: "custom", ...bounds(period) }
                                        : { preset: preset.id, from: "", to: "" },
                                )
                            }
                        >
                            {preset.label}
                        </Button>
                    ))}
                </div>
                <select
                    className={select}
                    aria-label="API key"
                    value={keyName}
                    onChange={(event) => onKey(event.target.value)}
                >
                    <option value="">All keys</option>
                    {choices.map((key) => (
                        <option key={key.name} value={key.name}>
                            {key.name} ({key.sessions})
                        </option>
                    ))}
                </select>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                {period.preset === "custom" && (
                    <>
                        <label className="flex items-center gap-2">
                            From
                            <Input
                                type="date"
                                className="w-40"
                                value={period.from}
                                max={period.to || undefined}
                                onChange={(event) => onPeriod({ ...period, from: event.target.value })}
                            />
                        </label>
                        <label className="flex items-center gap-2">
                            To
                            <Input
                                type="date"
                                className="w-40"
                                value={period.to}
                                min={period.from || undefined}
                                onChange={(event) => onPeriod({ ...period, to: event.target.value })}
                            />
                        </label>
                    </>
                )}
                <span aria-live="polite">{periodLabel(period)}</span>
            </div>
        </div>
    )
}
