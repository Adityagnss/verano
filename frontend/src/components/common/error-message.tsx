/**
 * Shows an error in words that say what to do; API errors already carry such a message. It fades
 * in and settles 2px (no shake); only the fade under reduced motion.
 */
import { CircleAlert } from "lucide-react"

import { Alert, AlertDescription } from "@/components/ui/alert"
import { ApiError } from "@/lib/api/client"

const FALLBACK = "Something went wrong. Try again in a moment."

export function ErrorMessage({ error }: { error: unknown }) {
  if (!error) return null
  const message = error instanceof ApiError || error instanceof Error ? error.message : FALLBACK
  return (
    <Alert
      variant="destructive"
      role="alert"
      className="animate-in fade-in-0 motion-safe:slide-in-from-top-0.5 duration-(--duration-fast) ease-(--ease-out)"
    >
      <CircleAlert />
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  )
}
