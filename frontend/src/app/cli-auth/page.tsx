/** Page where a signed-in user approves a code shown by the command line. */
import { Suspense } from "react"

import { CliAuthPage } from "@/features/auth/components/cli-auth-page"

export default function Page() {
  return (
    <Suspense>
      <CliAuthPage />
    </Suspense>
  )
}
