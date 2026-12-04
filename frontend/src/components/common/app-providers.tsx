/**
 * Client-side providers for the whole app: the light / dark theme (next-themes, a `.dark` class on
 * <html>), motion (reduced-motion aware), TanStack Query (cached server state; 4xx answers are not retried because they won't
 * change on retry) and the toast host.
 */
"use client"

import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { ThemeProvider } from "next-themes"
import { type ReactNode, useState } from "react"

import { MotionProvider } from "@/components/common/motion-provider"
import { useBreakpoint } from "@/components/common/use-breakpoint"
import { Toaster } from "@/components/ui/sonner"
import { ApiError } from "@/lib/api/client"

const MAX_RETRIES = 2
const STALE_MS = 30_000

function shouldRetry(failures: number, error: unknown): boolean {
  const clientError = error instanceof ApiError && error.status < 500
  return !clientError && failures < MAX_RETRIES
}

/** Toasts: top right on wide screens (bottom right would cover the sticky PageActions button),
 * top centre on phones. Sonner's own enter/exit motion, which honours reduced motion. */
function ResponsiveToaster() {
  const wide = useBreakpoint().atLeast("sm")
  return (
    <Toaster
      position={wide ? "top-right" : "top-center"}
      offset={{ top: 64 }}
      mobileOffset={{ top: 64 }}
      richColors
    />
  )
}

export function AppProviders({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: shouldRetry, staleTime: STALE_MS } } }),
  )
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <QueryClientProvider client={client}>
        <MotionProvider>{children}</MotionProvider>
        <ResponsiveToaster />
      </QueryClientProvider>
    </ThemeProvider>
  )
}
