import { expect, type Page } from "@playwright/test";

export class WorkspacePage {
  constructor(private readonly page: Page) {}

  async signIn(portal: "admin" | "operations" | "analyst" | "readonly" | "campaigns", email: string, roleLabel: RegExp) {
    await this.page.goto(`/login/${portal}`);
    await this.page.getByPlaceholder("name@organization.com").fill(email);
    await this.page.getByPlaceholder("Minimum 8 characters").fill("MarketFlow!2026");
    await this.page.getByRole("button", { name: new RegExp(`Sign In.*${roleLabel.source}`, "i") }).click();
    await this.page.waitForURL(new RegExp(`/${portal}(?:\\?|$)`));
  }

  async openSection(group: string, label: string, workflowName: RegExp = /workflow/i) {
    await this.page.getByRole("navigation", { name: workflowName }).getByRole("button", { name: group, exact: true }).click();
    await this.page.getByRole("navigation", { name: new RegExp(`${group} sections`, "i") }).getByRole("button", { name: label, exact: true }).click();
    await expect(this.page.getByRole("navigation", { name: new RegExp(`${group} sections`, "i") }).getByRole("button", { name: label, exact: true })).toHaveAttribute("aria-current", "page");
  }

  async openReadOnlySection(label: string) {
    await this.page.getByRole("navigation", { name: "Monitoring sections" }).getByRole("button", { name: label, exact: true }).click();
    await expect(this.page.getByRole("navigation", { name: "Monitoring sections" }).getByRole("button", { name: label, exact: true })).toHaveAttribute("aria-current", "page");
  }
}
