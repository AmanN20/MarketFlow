import { test as base, expect, type APIRequestContext, type Playwright } from "@playwright/test";
import { MarketFlowApi } from "../pages/MarketFlowApi";

type Fixtures = { adminApi: MarketFlowApi; operationsApi: MarketFlowApi; analystApi: MarketFlowApi; viewerApi: MarketFlowApi; campaignCreatorApi: MarketFlowApi };
const apiBaseURL = process.env.PLAYWRIGHT_API_URL || "http://127.0.0.1:28000";

async function authenticatedApi(playwright: Playwright, email: string): Promise<APIRequestContext> {
  const loginContext = await playwright.request.newContext({ baseURL: apiBaseURL });
  const response = await loginContext.post("/api/v1/auth/login", {
    data: { email, password: "MarketFlow!2026" },
  });
  if (!response.ok()) throw new Error(`Test account login failed (${response.status()}): ${await response.text()}`);
  const { access_token: token } = await response.json() as { access_token: string };
  await loginContext.dispose();
  return playwright.request.newContext({
    baseURL: apiBaseURL,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  });
}

export const test = base.extend<Fixtures>({
  adminApi: [async ({ playwright }, use) => {
    const request = await authenticatedApi(playwright, "admin@marketflow.local");
    await use(new MarketFlowApi(request));
    await request.dispose();
  }, { scope: "worker" }],
  operationsApi: [async ({ playwright }, use) => {
    const request = await authenticatedApi(playwright, "ops@marketflow.local");
    await use(new MarketFlowApi(request));
    await request.dispose();
  }, { scope: "worker" }],
  analystApi: [async ({ playwright }, use) => {
    const request = await authenticatedApi(playwright, "analyst@marketflow.local");
    await use(new MarketFlowApi(request));
    await request.dispose();
  }, { scope: "worker" }],
  viewerApi: [async ({ playwright }, use) => {
    const request = await authenticatedApi(playwright, "viewer@marketflow.local");
    await use(new MarketFlowApi(request));
    await request.dispose();
  }, { scope: "worker" }],
  campaignCreatorApi: [async ({ playwright }, use) => {
    const context = await playwright.request.newContext({ baseURL: apiBaseURL });
    const email = `campaign-creator-${process.pid}@marketflow.local`;
    const registered = await context.post("/api/v1/auth/register", { data: { email, full_name: "Playwright Campaign Creator", password: "MarketFlow!2026", role: "CAMPAIGN_CREATOR" } });
    if (registered.status() !== 201 && registered.status() !== 400) throw new Error(`Campaign Creator setup failed (${registered.status()}): ${await registered.text()}`);
    const login = await context.post("/api/v1/auth/login", { data: { email, password: "MarketFlow!2026" } });
    if (!login.ok()) throw new Error(`Campaign Creator login failed (${login.status()}): ${await login.text()}`);
    const { access_token: token } = await login.json() as { access_token: string };
    await context.dispose();
    const request = await playwright.request.newContext({ baseURL: apiBaseURL, extraHTTPHeaders: { Authorization: `Bearer ${token}` } });
    await use(new MarketFlowApi(request));
    await request.dispose();
  }, { scope: "worker" }],
});

export { expect };
