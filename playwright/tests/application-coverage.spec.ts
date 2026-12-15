import { test, expect } from "../support/fixtures";
import { applicationCases, groupedBackendCases, uiCases } from "../support/applicationCases";

test("coverage matrix accounts for every backend test and role tab", async () => {
  const assignedCases = groupedBackendCases.reduce((count, [, cases]) => count + cases.length, 0);
  expect(assignedCases).toBe(applicationCases.length);
  expect(applicationCases).toHaveLength(89);
  expect(uiCases).toHaveLength(42);
});
