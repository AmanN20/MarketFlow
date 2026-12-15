import { test, expect } from "../support/fixtures";
import { uiCases } from "../support/applicationCases";
import { WorkspacePage } from "../pages/WorkspacePage";

test.describe("Campaign Creator workspace", () => {
  for (const scenario of uiCases.filter(item => item.role === "Campaign Creator")) test(`${scenario.label} is available to Campaign Creator`, async ({ page, campaignCreatorApi }) => {
    const workspace = new WorkspacePage(page);
    await workspace.signIn(scenario.portal, scenario.email, scenario.roleLabel);
    await expect(page.getByRole("heading", { name: "Campaigns", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Create campaign" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Campaign history" })).toBeVisible();
  });
});
