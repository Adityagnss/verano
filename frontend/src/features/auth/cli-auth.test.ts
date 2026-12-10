import { describe, expect, test } from "vitest"

import { cliAuthPath, normalizeUserCode } from "./cli-auth"

describe("cli sign-in code", () => {
  test("a typed code becomes the form the terminal shows, and a wrong one is refused", () => {
    expect(normalizeUserCode("bcdf ghjk")).toBe("BCDF-GHJK")
    expect(normalizeUserCode("BCDF-GHJA")).toBeNull()
    expect(normalizeUserCode("BCD")).toBeNull()
  })

  test("the sign-in redirect keeps the code", () => {
    expect(cliAuthPath("BCDF-GHJK")).toBe("/cli-auth?code=BCDF-GHJK")
    expect(cliAuthPath(null)).toBe("/cli-auth")
  })
})
