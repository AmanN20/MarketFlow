import { test } from "../support/fixtures";
import { groupedBackendCases } from "../support/applicationCases";

const [suiteName, scenarios] = groupedBackendCases[1];
test.describe(suiteName, () => {
  for (const scenario of scenarios) test(scenario.name, async ({ adminApi, operationsApi, analystApi, viewerApi, campaignCreatorApi, request }) =>
    scenario.run({ adminApi, operationsApi, analystApi, viewerApi, campaignCreatorApi, request }));
});
