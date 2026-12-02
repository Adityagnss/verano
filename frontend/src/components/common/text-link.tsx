/**
 * The one readable style for inline links and disclosure toggles (`<summary>`): the existing
 * `text-lagoon-strong` link colour, medium weight, underline on hover. `Summary` adds a chevron
 * that turns when its `<details>` opens (instant under reduced motion).
 */
import { ChevronDown } from "lucide-react"
import type { ComponentProps } from "react"

import { cn } from "@/lib/utils"

export const LINK_CLASS = "text-lagoon-strong font-medium underline-offset-4 hover:underline"

export function Summary({ className, children, ...props }: ComponentProps<"summary">) {
  return (
    <summary
      className={cn(
        "text-lagoon-strong flex w-fit cursor-pointer list-none items-center gap-1 font-medium underline-offset-4 hover:underline [&::-webkit-details-marker]:hidden",
        className,
      )}
      {...props}
    >
      {children}
      <ChevronDown
        aria-hidden
        className="size-4 shrink-0 transition-transform duration-(--duration-base) ease-(--ease-out) motion-reduce:transition-none [details[open]>summary>&]:rotate-180"
      />
    </summary>
  )
}
