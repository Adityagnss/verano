/** Pure helpers for the command-line sign-in page: reading a typed code and building the page address. */

export const USER_CODE_LENGTH = 8
const USER_CODE_ALPHABET = "BCDFGHJKLMNPQRSTVWXZ"
const USER_CODE_GROUP = 4
const CLI_AUTH_PATH = "/cli-auth"

export function normalizeUserCode(raw: string): string | null {
  const letters = raw.replace(/[\s-]/g, "").toUpperCase()
  if (letters.length !== USER_CODE_LENGTH) return null
  if ([...letters].some((letter) => !USER_CODE_ALPHABET.includes(letter))) return null
  return `${letters.slice(0, USER_CODE_GROUP)}-${letters.slice(USER_CODE_GROUP)}`
}

export function cliAuthPath(code: string | null): string {
  return code ? `${CLI_AUTH_PATH}?code=${encodeURIComponent(code)}` : CLI_AUTH_PATH
}
