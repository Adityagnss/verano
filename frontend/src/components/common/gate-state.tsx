/**
 * What a guided page shows while an earlier step is missing: the page keeps its `PageIntro` (the
 * one h1), then this invitation names the missing page by its nav label and links straight to it
 * with a real button. Never a dead end.
 *
 *   <GateState projectId={id} blockedBy="prompt" description={TESTS_COPY.noPrompt} />
 */
import Link from "next/link"

import { EmptyState } from "@/components/common/empty-state"
import { buttonVariants } from "@/components/ui/button"
import { ALL_PROJECT_PAGES, projectHref } from "@/lib/nav"

export function gateTitle(label: string): string {
  return `First, ${label.charAt(0).toLowerCase()}${label.slice(1)}`
}

export function GateState({
  projectId,
  blockedBy,
  description,
}: {
  projectId: string
  /** Nav key of the page that has to be done first. */
  blockedBy: string
  description: string
}) {
  const page = ALL_PROJECT_PAGES.find((p) => p.key === blockedBy)
  if (!page) return null
  return (
    <EmptyState
      icon={page.icon}
      title={gateTitle(page.label)}
      description={description}
      action={
        // A link styled as a button (Base UI buttons should not render <a>).
        <Link href={projectHref(projectId, page)} className={buttonVariants({ size: "lg" })}>
          {page.label}
        </Link>
      }
    />
  )
}
