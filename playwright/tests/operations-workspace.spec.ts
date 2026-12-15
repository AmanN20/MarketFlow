import { test, expect } from "../support/fixtures";
import { uiCases } from "../support/applicationCases";
import { WorkspacePage } from "../pages/WorkspacePage";

test.describe("Operations workspace tabs", () => {
  for (const scenario of uiCases.filter(item => item.role === "Operations")) test(`${scenario.label} is available to Operations`, async ({ page }) => {
    const workspace = new WorkspacePage(page);
    await workspace.signIn(scenario.portal, scenario.email, scenario.roleLabel);
    await workspace.openSection(scenario.group!, scenario.label, scenario.navName);
    await expect(page.locator(".admin-panel")).toBeVisible();
    await expect(page.locator(".admin-panel")).not.toBeEmpty();
  });
});
