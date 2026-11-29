import { randomBytes } from "node:crypto";
import { NextRequest } from "next/server";
import { afterEach, expect, it, vi } from "vitest";
import { proxy } from "../proxy";

afterEach(() => vi.unstubAllEnvs());

it("redirects a visitor to the configured HTTPS entry page and keeps API replies machine-readable", async () => {
  vi.stubEnv("HOSTED_DEMO", "true");
  for (const key of ["DEMO_ACCESS_PASSWORD", "DEMO_SESSION_SECRET", "BACKEND_GATEWAY_SECRET"]) {
    vi.stubEnv(key, randomBytes(32).toString("hex"));
  }
  vi.stubEnv("DEMO_PUBLIC_ORIGIN", "https://preview.example.com");
  const redirect = proxy(new NextRequest("http://frontend.internal/patient"));
  expect(redirect.status).toBe(303);
  expect(redirect.headers.get("location")).toBe("https://preview.example.com/demo-access");
  expect(proxy(new NextRequest("http://frontend.internal/api/v1/ping")).status).toBe(401);
  vi.stubEnv("DEMO_PUBLIC_ORIGIN", "http://preview.example.com");
  expect(proxy(new NextRequest("http://frontend.internal/patient")).status).toBe(503);
});
