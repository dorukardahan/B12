import { expect, test } from "bun:test"

test("published dist entrypoint loads", async () => {
  const mod = await import("../dist/index.js")

  expect(typeof mod.default).toBe("function")
})
