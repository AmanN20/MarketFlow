import { expect, type Page } from "@playwright/test";

export class LoginPage {
  constructor(private readonly page: Page) {}

  async signInAs(role: "admin" | "operations") {
    const email = role === "admin" ? "admin@marketflow.local" : "ops@marketflow.local";
    const portal = role === "admin" ? "admin" : "operations";
    await this.page.goto(`/login/${portal}`);
    await this.page.getByPlaceholder("name@organization.com").fill(email);
    await this.page.getByPlaceholder("Minimum 8 characters").fill("MarketFlow!2026");
    await this.page.getByRole("button", { name: role === "admin" ? /Sign In.*ADMIN/ : /Sign In.*DATA_OPS/ }).click();
    await this.page.waitForURL(url => url.pathname === `/${portal}`);
    await expect(this.page.getByRole("heading", { name: "Pipeline Designer" })).toBeVisible();
  }
}
