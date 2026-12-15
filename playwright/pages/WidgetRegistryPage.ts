import { expect, type Page } from "@playwright/test";

export const demoTemplates = [
  { id: "python_address_case", label: "Python · Normalize city and state", mode: "PYTHON" },
  { id: "python_zip_guard", label: "Python · Reject records missing ZIP", mode: "PYTHON" },
  { id: "sql_zip_guard", label: "MySQL-style SQL · Keep five-character ZIPs", mode: "SQL" },
  { id: "json_zip_guard", label: "JSON · Reject records missing ZIP", mode: "JSON" },
  { id: "json_city_case", label: "JSON · Uppercase city and state", mode: "JSON" },
] as const;

export class WidgetRegistryPage {
  constructor(private readonly page: Page) {}

  async open(portal: "admin" | "operations" = "admin") {
    const route = portal === "admin" ? "/admin" : "/operations";
    await this.page.goto(`${route}?section=widget-registry`);
    await expect(this.page.getByRole("heading", { name: "Widget Registry" })).toBeVisible();
  }

  async loadTemplate(templateId: string, key: string, name: string) {
    await this.page.getByRole("button", { name: /Create custom widget/i }).click();
    await this.page.getByLabel("Ready-made template").selectOption(templateId);
    const keyInput = this.page.locator(".wr-grid-four label").filter({ hasText: "Widget key *" }).locator("input");
    const nameInput = this.page.locator(".wr-grid-four label").filter({ hasText: "Display name *" }).locator("input");
    await expect(keyInput).not.toHaveValue("");
    await expect(nameInput).not.toHaveValue("");
    await keyInput.fill(key);
    await nameInput.fill(name);
    return { keyInput, nameInput };
  }

  async validateAndSaveDraft() {
    await this.page.getByRole("button", { name: "Validate safely" }).click();
    await expect(this.page.getByRole("status").filter({ hasText: "passed safe validation" })).toBeVisible();
    await this.page.getByRole("button", { name: "Save widget draft" }).click();
    await expect(this.page.getByRole("status").filter({ hasText: "saved as draft" })).toBeVisible();
  }

  async publishCard(name: string) {
    const card = this.page.getByRole("article").filter({ hasText: name });
    await expect(card).toBeVisible();
    await card.getByRole("button", { name: "Publish" }).click();
    await expect(this.page.getByRole("status").filter({ hasText: `${name} v1 published` })).toBeVisible();
    await expect(card.getByText("PUBLISHED")).toBeVisible();
  }
}
