/**
 * The guided path on Home: the same seven steps as the sidebar (from `STEPS`), each linking to its
 * page with its state in the link name. From 768px the nodes sit in a row joined by animated beams
 * (a beam runs only between two finished steps). On phones it is one compact row of numbered dots
 * plus "Step 3 of 7 · Approve test cases", so the next action stays on the first screen.
 */
"use client"

import { Check } from "lucide-react"
import Link from "next/link"
import { createRef, useMemo, useRef, type RefObject } from "react"

import { useBreakpoint } from "@/components/common/use-breakpoint"
import { AnimatedBeam } from "@/components/ui/animated-beam"
import { cn } from "@/lib/utils"

import { PIPELINE, type NodeKey, type NodeState } from "./home-logic"

const STATE_TEXT: Record<NodeState, string> = {
  done: "Done",
  current: "Up next",
  todo: "To do",
  optional: "Optional",
}

function Dot({ state, index, small = false }: { state: NodeState; index: number; small?: boolean }) {
  return (
    <span
      className={cn(
        "flex items-center justify-center rounded-full font-semibold tabular-nums ring-2",
        small ? "size-7 text-xs" : "size-12 text-sm",
        state === "done" && "bg-success-soft text-success-strong ring-success",
        state === "current" && "bg-lagoon ring-lagoon text-white",
        state === "todo" && "bg-card text-text-muted ring-border",
        state === "optional" && "bg-card text-text-muted ring-border-strong ring-1",
      )}
    >
      {state === "done" ? <Check className={small ? "size-3.5" : "size-5"} aria-hidden /> : index + 1}
    </span>
  )
}

function linkName(label: string, state: NodeState): string {
  return `${label}: ${STATE_TEXT[state]}`
}

export function Pipeline({ base, states }: { base: string; states: Record<NodeKey, NodeState> }) {
  const { atLeast } = useBreakpoint()
  const wide = atLeast("md")
  const container = useRef<HTMLDivElement>(null)
  const refs = useMemo(() => PIPELINE.map(() => createRef<HTMLSpanElement>()), [])

  if (!wide) {
    const currentIndex = PIPELINE.findIndex((node) => states[node.key] === "current")
    const current = currentIndex >= 0 ? PIPELINE[currentIndex] : null
    const doneCount = PIPELINE.filter((node) => states[node.key] === "done").length
    return (
      <div className="flex flex-col gap-3">
        <p className="text-sm">
          {current ? (
            <>
              <span className="text-text-secondary tabular-nums">
                Step {currentIndex + 1} of {PIPELINE.length}
              </span>{" "}
              · <span className="font-medium">{current.label}</span>
            </>
          ) : (
            <span className="font-medium tabular-nums">
              {doneCount} of {PIPELINE.length} steps done
            </span>
          )}
        </p>
        <ol aria-label="Your progress" className="flex items-center justify-between">
          {PIPELINE.map((node, i) => (
            <li key={node.key} className="flex flex-1 items-center last:flex-none">
              <Link
                href={`${base}/${node.segment}`}
                aria-label={linkName(node.label, states[node.key])}
                title={node.label}
                className="flex size-10 shrink-0 items-center justify-center rounded-full"
              >
                <Dot state={states[node.key]} index={i} small />
              </Link>
              {i < PIPELINE.length - 1 ? (
                <span
                  aria-hidden
                  className={cn(
                    "h-0.5 min-w-1 flex-1",
                    states[node.key] === "done" && states[PIPELINE[i + 1].key] === "done"
                      ? "bg-success"
                      : "bg-border",
                  )}
                />
              ) : null}
            </li>
          ))}
        </ol>
      </div>
    )
  }

  return (
    <div ref={container} className="relative">
      <ol aria-label="Your progress" className="relative z-10 flex items-start justify-between gap-2">
        {PIPELINE.map((node, i) => (
          <li key={node.key} className="min-w-0 flex-1">
            <Link
              href={`${base}/${node.segment}`}
              aria-label={linkName(node.label, states[node.key])}
              className="flex flex-col items-center gap-2 rounded-lg py-1 text-center"
            >
              <span ref={refs[i]} className="rounded-full">
                <Dot state={states[node.key]} index={i} />
              </span>
              <span className="min-h-10 text-sm leading-5 font-medium text-balance">{node.label}</span>
              <span className="text-text-secondary text-xs">{STATE_TEXT[states[node.key]]}</span>
            </Link>
          </li>
        ))}
      </ol>
      {PIPELINE.slice(0, -1).map((node, i) =>
        states[node.key] === "done" && states[PIPELINE[i + 1].key] === "done" ? (
          <AnimatedBeam
            key={node.key}
            containerRef={container as RefObject<HTMLElement | null>}
            fromRef={refs[i]}
            toRef={refs[i + 1]}
            pathColor="#22804a"
            pathOpacity={0.35}
            gradientStartColor="#22804a"
            gradientStopColor="#2563eb"
            duration={4}
            delay={i * 0.4}
          />
        ) : null,
      )}
    </div>
  )
}
