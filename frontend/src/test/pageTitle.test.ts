import { describe, expect, it } from "vitest"

import indexHtml from "../../index.html?raw"

describe("index.html", () => {
  it("titles the page Company Knowledge Assistant", () => {
    const page = new DOMParser().parseFromString(indexHtml, "text/html")

    expect(page.title).toBe("Company Knowledge Assistant")
  })
})
