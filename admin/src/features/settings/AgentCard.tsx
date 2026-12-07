import { useState } from "react"
import { LogIn } from "lucide-react"
import type { AgentAccount, AgentAccountChange, AgentName, ModelChoice, StoredSecret } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
    agentTitles,
    changeOf,
    draftOf,
    efforts,
    loginMethods,
    loginTitles,
    secretFields,
    type SecretEdit,
    type SecretField,
} from "./account-fields"

function SecretInput({
    id,
    field,
    stored,
    edit,
    onEdit,
}: {
    id: string
    field: SecretField
    stored: StoredSecret | undefined
    edit: SecretEdit
    onEdit: (edit: SecretEdit) => void
}) {
    const label = (
        <Label htmlFor={id}>
            {field.label}
            {field.optional && <span className="font-normal text-muted-foreground"> (optional)</span>}
        </Label>
    )
    if (stored?.set && edit.mode !== "replace")
        return (
            <div className="grid gap-2">
                {label}
                <div className="flex flex-wrap items-center gap-2">
                    <span id={id} className="text-sm text-muted-foreground">
                        {edit.mode === "clear"
                            ? "cleared when you save"
                            : `set${stored.hint ? ` (${stored.hint})` : ""}`}
                    </span>
                    <Button size="sm" variant="outline" onClick={() => onEdit({ mode: "replace", text: "" })}>
                        Replace
                    </Button>
                    {edit.mode === "clear" ? (
                        <Button size="sm" variant="ghost" onClick={() => onEdit({ mode: "keep", text: "" })}>
                            Keep
                        </Button>
                    ) : (
                        <Button size="sm" variant="destructive" onClick={() => onEdit({ mode: "clear", text: "" })}>
                            Clear
                        </Button>
                    )}
                </div>
            </div>
        )
    return (
        <div className="grid gap-2">
            {label}
            <Input
                id={id}
                type="password"
                autoComplete="off"
                placeholder={stored?.set ? "New value" : "Not set"}
                value={edit.text}
                onChange={(event) => onEdit({ mode: "replace", text: event.target.value })}
            />
        </div>
    )
}

/** The models of the select: the account's choices, and the stored or drafted one when it is not among them. */
function modelOptions(account: AgentAccount, drafted: string): ModelChoice[] {
    const choices = account.choices ?? []
    const extra = [account.model, drafted].filter(
        (model, index, all) =>
            model && all.indexOf(model) === index && !choices.some((choice) => choice.model === model),
    )
    return [...choices, ...extra.map((model) => ({ model, label: null, description: null, offered: false }))]
}

/** The choices in two groups, the account's own first, leaving out an empty group. */
function modelGroups(choices: ModelChoice[]): [string, ModelChoice[]][] {
    const groups: [string, ModelChoice[]][] = [
        ["Offered by the account", choices.filter((choice) => choice.offered)],
        ["Other models", choices.filter((choice) => !choice.offered)],
    ]
    return groups.filter(([, items]) => items.length > 0)
}

function ModelSelect({
    id,
    account,
    model,
    onChange,
}: {
    id: string
    account: AgentAccount
    model: string
    onChange: (model: string) => void
}) {
    const selected = account.choices?.find((choice) => choice.model === model)
    return (
        <div className="grid gap-2">
            <Label htmlFor={id}>Model</Label>
            <select
                id={id}
                className="h-8 rounded-lg border border-input bg-background px-2 text-sm"
                value={model}
                onChange={(event) => onChange(event.target.value)}
            >
                {modelGroups(modelOptions(account, model)).map(([group, choices]) => (
                    <optgroup key={group} label={group}>
                        {choices.map((choice) => (
                            <option key={choice.model} value={choice.model} title={choice.description ?? undefined}>
                                {choice.label ? `${choice.label} (${choice.model})` : choice.model}
                            </option>
                        ))}
                    </optgroup>
                ))}
            </select>
            {selected?.description && <p className="text-xs text-muted-foreground">{selected.description}</p>}
        </div>
    )
}

/** A model typed freely, with the models the endpoint serves as suggestions when the sandbox reported them. */
function ModelInput({
    id,
    choices,
    model,
    onChange,
}: {
    id: string
    choices: ModelChoice[]
    model: string
    onChange: (model: string) => void
}) {
    return (
        <div className="grid gap-2">
            <Label htmlFor={id}>Model</Label>
            <Input
                id={id}
                list={`${id}-choices`}
                autoComplete="off"
                placeholder="The model id the endpoint serves"
                value={model}
                onChange={(event) => onChange(event.target.value)}
            />
            <datalist id={`${id}-choices`}>
                {choices.map((choice) => (
                    <option key={choice.model} value={choice.model} />
                ))}
            </datalist>
        </div>
    )
}

function EffortSelect({ id, effort, onChange }: { id: string; effort: string; onChange: (effort: string) => void }) {
    return (
        <div className="grid gap-2">
            <Label htmlFor={id}>Effort</Label>
            <select
                id={id}
                className="h-8 rounded-lg border border-input bg-background px-2 text-sm"
                value={effort}
                onChange={(event) => onChange(event.target.value)}
            >
                {efforts.map((value) => (
                    <option key={value} value={value}>
                        {value || "default"}
                    </option>
                ))}
            </select>
        </div>
    )
}

/** One agent's login method, secrets, model and effort, and OpenCode's endpoint, saved together. */
export function AgentCard({
    agent,
    account,
    saving,
    onSave,
    onLogin,
}: {
    agent: AgentName
    account: AgentAccount
    saving: boolean
    onSave: (change: AgentAccountChange) => void
    onLogin: () => void
}) {
    const [draft, setDraft] = useState(() => draftOf(account))
    const change = changeOf(agent, account, draft)
    const title = agentTitles[agent]
    const endpoint = draft.login === "endpoint"
    function editSecret(field: SecretField, edit: SecretEdit) {
        // without its key the API key method would be refused: clearing it selects None
        const login = edit.mode === "clear" && !field.optional && draft.login === "api-key" ? "none" : draft.login
        setDraft({ ...draft, login, secrets: { ...draft.secrets, [field.name]: edit } })
    }
    return (
        <Card>
            <CardHeader>
                <CardTitle>{title}</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4">
                <fieldset className="grid gap-2">
                    <legend className="mb-2 text-sm font-medium">Login method</legend>
                    <div className="flex flex-wrap gap-4">
                        {loginMethods(agent).map((method) => (
                            <label key={method} className="flex items-center gap-2 text-sm">
                                <input
                                    type="radio"
                                    name={`${agent}-login`}
                                    value={method}
                                    checked={draft.login === method}
                                    onChange={() => setDraft({ ...draft, login: method })}
                                />
                                {loginTitles[method]}
                            </label>
                        ))}
                    </div>
                </fieldset>
                {endpoint && (
                    <div className="grid gap-2">
                        <Label htmlFor={`${agent}-base-url`}>Base URL</Label>
                        <Input
                            id={`${agent}-base-url`}
                            type="url"
                            autoComplete="off"
                            placeholder="http://host:port/v1"
                            value={draft.baseUrl}
                            onChange={(event) => setDraft({ ...draft, baseUrl: event.target.value })}
                        />
                    </div>
                )}
                {secretFields(agent, draft.login).map((field) => (
                    <SecretInput
                        key={field.name}
                        id={`${agent}-${field.name}`}
                        field={field}
                        stored={account.secrets[field.name]}
                        edit={draft.secrets[field.name] ?? { mode: "keep", text: "" }}
                        onEdit={(edit) => editSecret(field, edit)}
                    />
                ))}
                {draft.login === "subscription" && (
                    <div>
                        <Button variant="outline" onClick={onLogin}>
                            <LogIn /> Log in with the browser
                        </Button>
                    </div>
                )}
                {endpoint && (
                    <div className="grid gap-4 sm:grid-cols-2">
                        <ModelInput
                            id={`${agent}-model`}
                            choices={account.choices ?? []}
                            model={draft.model}
                            onChange={(model) => setDraft({ ...draft, model })}
                        />
                        <div className="grid gap-2">
                            <Label htmlFor={`${agent}-context`}>Context window</Label>
                            <Input
                                id={`${agent}-context`}
                                type="number"
                                min={1024}
                                max={4000000}
                                step={1}
                                value={draft.context}
                                onChange={(event) => setDraft({ ...draft, context: event.target.value })}
                            />
                        </div>
                        <EffortSelect
                            id={`${agent}-effort`}
                            effort={draft.effort}
                            onChange={(effort) => setDraft({ ...draft, effort })}
                        />
                    </div>
                )}
                {agent !== "opencode" && (
                    <div className="grid gap-4 sm:grid-cols-2">
                        <ModelSelect
                            id={`${agent}-model`}
                            account={account}
                            model={draft.model}
                            onChange={(model) => setDraft({ ...draft, model })}
                        />
                        <EffortSelect
                            id={`${agent}-effort`}
                            effort={draft.effort}
                            onChange={(effort) => setDraft({ ...draft, effort })}
                        />
                    </div>
                )}
            </CardContent>
            <CardFooter className="justify-end gap-2 border-t py-3">
                <Button variant="ghost" disabled={saving} onClick={() => setDraft(draftOf(account))}>
                    Reset
                </Button>
                <Button
                    aria-label={`Save ${title}`}
                    disabled={saving || Object.keys(change).length === 0}
                    onClick={() => onSave(change)}
                >
                    {saving ? "Saving…" : "Save"}
                </Button>
            </CardFooter>
        </Card>
    )
}
