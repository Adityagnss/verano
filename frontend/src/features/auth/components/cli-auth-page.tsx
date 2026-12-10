/**
 * Approval page for the command line's browser sign-in. It needs a signed-in user (and
 * keeps the code in the address while the user signs in first), shows the code from the
 * terminal and, once approved, tells the user to go back to the terminal.
 */
"use client"

import { useRouter, useSearchParams } from "next/navigation"
import { type FormEvent, useEffect, useState } from "react"

import { COMMON_COPY } from "@/components/common/copy"
import { ErrorMessage } from "@/components/common/error-message"
import { Button } from "@/components/ui/button"
import { refreshSession } from "@/lib/auth/session"
import { useSession } from "@/lib/auth/use-session"

import { cliAuthPath, normalizeUserCode } from "../cli-auth"
import { AUTH_COPY } from "../copy"
import { useApproveCliRequest } from "../hooks"
import { AuthCard } from "./auth-card"
import { Field } from "./field"

export function CliAuthPage() {
  const code = useSearchParams().get("code")
  const { status } = useSession()
  const router = useRouter()
  const approve = useApproveCliRequest()
  const [invalid, setInvalid] = useState(false)

  useEffect(() => {
    if (status === "unknown") void refreshSession()
    if (status === "signed-out") router.replace(`/login?next=${encodeURIComponent(cliAuthPath(code))}`)
  }, [status, router, code])

  if (status !== "signed-in") {
    return <div className="text-muted-foreground p-8 text-sm">{COMMON_COPY.loading}</div>
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const typed = normalizeUserCode(String(new FormData(event.currentTarget).get("user-code")))
    setInvalid(typed === null)
    if (typed !== null) await approve.mutateAsync(typed)
  }

  return (
    <AuthCard title={AUTH_COPY.cliTitle} subtitle={AUTH_COPY.cliSubtitle}>
      {approve.data ? (
        <p className="text-sm">{AUTH_COPY.cliDone(approve.data.token_name)}</p>
      ) : (
        <form onSubmit={(event) => void submit(event).catch(() => undefined)} className="flex flex-col gap-4">
          <Field
            id="user-code"
            label={AUTH_COPY.cliCode}
            hint={AUTH_COPY.cliCodeHint}
            defaultValue={normalizeUserCode(code ?? "") ?? ""}
            autoComplete="off"
            required
          />
          {invalid ? <p className="text-destructive text-sm">{AUTH_COPY.cliInvalid}</p> : null}
          <ErrorMessage error={approve.error} />
          <Button type="submit" size="lg" disabled={approve.isPending}>
            {approve.isPending ? AUTH_COPY.cliApproving : AUTH_COPY.cliApprove}
          </Button>
        </form>
      )}
    </AuthCard>
  )
}
