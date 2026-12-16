import { randomUUID } from "node:crypto";
import { test, expect } from "../support/fixtures";
import { WorkspacePage } from "../pages/WorkspacePage";

const apiBaseURL = process.env.PLAYWRIGHT_API_URL || "http://127.0.0.1:28000";
const password = "MarketFlow!2026";

async function requireOk(response: { ok(): boolean; status(): number; text(): Promise<string> }, action: string) {
  expect(response.ok(), `${action} returned ${response.status()}: ${await response.text()}`).toBe(true);
}

async function loginAs(playwright: any, email: string) {
  const context = await playwright.request.newContext({ baseURL: apiBaseURL });
  const response = await context.post("/api/v1/auth/login", { data: { email, password } });
  await requireOk(response, `Login for ${email}`);
  const { access_token: token } = await response.json() as { access_token: string };
  await context.dispose();
  return playwright.request.newContext({ baseURL: apiBaseURL, extraHTTPHeaders: { Authorization: `Bearer ${token}` } });
}

test("Admin onboards a partner, configures rules and suppressions, publishes a pipeline, and runs a file", async ({ adminApi, campaignCreatorApi, playwright, page }) => {
  const suffix = randomUUID().replaceAll("-", "").slice(0, 10).toUpperCase();
  const partnerName = `Playwright ${suffix} Bank`;
  const partnerCode = `PW_${suffix}`;
  const productCode = `PW_LIFE_${suffix}`;
  const receivedDate = new Date(Date.now() + 2 * 86400000).toISOString().slice(0, 10);
  const filenameDate = receivedDate.replaceAll("-", "");
  const intakeFilename = `${partnerName.toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_|_$/g, "")}_PROSPECTS_${filenameDate}.csv`;
  const intakePolicy = {
    filename_pattern: `${partnerName.toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_|_$/g, "")}_PROSPECTS_YYYYMMDD.csv`,
    delimiter: ",", encoding: "utf-8-sig", expected_columns: 6, max_size_mb: 5,
  };

  // Partner onboarding and its published CSV layout.
  const createdPartner = await adminApi.request.post("/api/v1/partners", { data: {
    code: partnerCode, name: partnerName,
    contacts_json: { primary_email: `ops+${suffix.toLowerCase()}@example.test` },
    delivery_schedule_cron: "0 6 * * 1",
  } });
  expect(createdPartner.status(), await createdPartner.text()).toBe(201);
  const partner = await createdPartner.json() as { id: number; code: string };
  const layoutResponse = await adminApi.request.put(`/api/v1/partners/${partner.id}/layout`, { data: {
    file_format: "CSV",
    intake: intakePolicy,
    column_map_json: { first_name: "first_name", last_name: "last_name", address_1: "address_1", city: "city", state: "state", zip: "zip" },
  } });
  await requireOk(layoutResponse, "Publish the partner CSV layout");
  const layout = await layoutResponse.json() as { layout_id: number };

  // Create a campaign using the Campaign Creator role, matching the product/state scope.
  const dropDate = new Date(Date.now() + 45 * 86400000).toISOString().slice(0, 10);
  const campaignResponse = await campaignCreatorApi.request.post("/api/v1/campaigns", { data: {
    partner_id: partner.id, name: `PW Term Life ${suffix}`, product_code: productCode,
    max_mail_quantity: 100, control_group_pct: 0, drop_date: dropDate, target_states: ["IL"],
  } });
  expect(campaignResponse.status(), await campaignResponse.text()).toBe(201);
  const campaign = await campaignResponse.json() as { id: number; product_code: string };

  // Publish independent ruleset sections, including validation, hygiene, match, scoring and tolerances.
  const sections = [
    { section_key: "VALIDATION", validation_rules: { required_fields: ["first_name", "last_name", "address_1", "city", "state", "zip"] } },
    { section_key: "HYGIENE", hygiene_rules: { street_abbreviations: { STREET: "ST", AVENUE: "AVE" } } },
    { section_key: "MATCHING", match_key_config: { fields: ["last_name", "address_1", "zip5"], level: "INDIVIDUAL" } },
    { section_key: "SCORING", scoring_config: { base_score: 0, preferred_states: ["IL"] } },
    { section_key: "TOLERANCE", tolerance_rules: [
      { step_name: "VALIDATION", metric_name: "reject_rate", warn_threshold_pct: 5, stop_threshold_pct: 20 },
      { step_name: "SUPPRESSION", metric_name: "reject_rate", warn_threshold_pct: 10, stop_threshold_pct: 30 },
    ] },
  ];
  const rulesetIds: Record<string, number> = {};
  for (const section of sections) {
    const created = await adminApi.request.post("/api/v1/rulesets", { data: { partner_id: partner.id, ...section } });
    expect(created.status(), await created.text()).toBe(201);
    const ruleset = await created.json() as { id: number; section_key: string };
    const published = await adminApi.request.post(`/api/v1/rulesets/${ruleset.id}/publish`);
    await requireOk(published, `Publish ${ruleset.section_key} ruleset`);
    rulesetIds[ruleset.section_key] = ruleset.id;
  }

  // Create a partner-scoped Operations user for maker-checker suppression submissions.
  const makerEmail = `pw-ops-${suffix.toLowerCase()}@marketflow.local`;
  const makerResponse = await adminApi.request.post("/api/v1/users", { data: {
    email: makerEmail, full_name: `Playwright Operations ${suffix}`, password,
    role: "DATA_OPS", partner_ids: [partner.id], is_active: true,
  } });
  expect(makerResponse.status(), await makerResponse.text()).toBe(201);
  const makerApi = await loginAs(playwright, makerEmail);

  // Add required global safeguard files and a partner client opt-out list, then approve each with the opposite role.
  const approveSuppression = async (upload: any, label: string) => {
    const requestId = upload.approval_request_id as number;
    expect(requestId, `${label} should enter maker-checker approval`).toBeTruthy();
    const decision = await adminApi.request.post(`/api/v1/suppression-requests/${requestId}/decide`, { data: { decision: "APPROVE", comment: `Approved by E2E ${suffix}` } });
    await requireOk(decision, `Approve ${label}`);
  };
  const uploadGlobal = async (kind: "DECEASED" | "DO_NOT_MAIL", csv: string) => {
    const response = await makerApi.post(`/api/v1/reference-data/${kind}/upload`, { multipart: {
      file: { name: `${kind.toLowerCase()}-${suffix}.csv`, mimeType: "text/csv", buffer: Buffer.from(csv) },
    } });
    expect(response.status(), await response.text()).toBe(201);
    await approveSuppression(await response.json(), kind);
  };
  await uploadGlobal("DECEASED", "first_name,last_name,address_std,zip5,date_of_death\nJordan,Fixture,999 NOT A MATCH ST,99999,2024-01-01\n");
  await uploadGlobal("DO_NOT_MAIL", "first_name,last_name,address_std,zip5\nMorgan,Fixture,998 NOT A MATCH ST,99998\n");
  const clientCsv = "first_name,last_name,address_std,zip5\nNobody,Optout,997 NOT A MATCH ST,99997\n";
  const clientUploadResponse = await makerApi.post("/api/v1/reference-data/CLIENT_SUPPRESSION/upload", { multipart: {
    partner_id: String(partner.id), dataset_name: `PW CLIENT ${suffix}`,
    file: { name: `client-opt-outs-${suffix}.csv`, mimeType: "text/csv", buffer: Buffer.from(clientCsv) },
  } });
  expect(clientUploadResponse.status(), await clientUploadResponse.text()).toBe(201);
  const clientUpload = await clientUploadResponse.json() as { id: number; approval_request_id: number; record_count: number };
  expect(clientUpload.record_count).toBe(1);
  await approveSuppression(clientUpload, "partner client opt-out list");

  // Publish the required widgets and pipeline configuration; optional postal/member stages are intentionally omitted
  // because this scenario validates onboarding, approvals, suppression, and the end-to-end run path.
  const pipelineStateResponse = await adminApi.readPipeline(partner.id);
  await requireOk(pipelineStateResponse, "Read new partner pipeline defaults");
  const pipelineState = await pipelineStateResponse.json() as { id: number | null; steps: string[] };
  const steps = ["INTAKE", "FILE_STANDARDISATION", "VALIDATION", "HYGIENE", "SUPPRESSION", "STATE_FILTER", "CLIENT_SUPPRESSION", "SELECTION", "SPOKEN_KEY", "FULFILMENT_QC", "OUTPUT"];
  const stage_settings = {
    INTAKE: { layout_id: layout.layout_id },
    FILE_STANDARDISATION: { ruleset_id: rulesetIds.VALIDATION },
    VALIDATION: { ruleset_id: rulesetIds.VALIDATION, threshold_ruleset_id: rulesetIds.TOLERANCE },
    HYGIENE: { ruleset_id: rulesetIds.HYGIENE },
    SUPPRESSION: { list_ids: [] },
    STATE_FILTER: { states: ["IL"], mode: "include", campaign_id: campaign.id },
    CLIENT_SUPPRESSION: { list_ids: [clientUpload.id] },
    SELECTION: { ruleset_id: rulesetIds.SCORING },
    SPOKEN_KEY: { prefix: "PW" },
    FULFILMENT_QC: { required_fields: ["first_name", "last_name", "address_1", "city", "state", "zip", "key_code", "spoken_key"] },
    OUTPUT: {},
  };
  const pipelinePayload = { base_id: pipelineState.id, steps, member_action: "classify", skipped_steps: [], stage_settings, widgets: {} };
  const validation = await adminApi.request.post(`/api/v1/pipelines/${partner.id}/validate`, { data: pipelinePayload });
  await requireOk(validation, "Validate pipeline plan");
  expect((await validation.json()).valid).toBe(true);
  const publishedPipeline = await adminApi.request.post(`/api/v1/pipelines/${partner.id}/publish`, { data: pipelinePayload });
  await requireOk(publishedPipeline, "Publish pipeline plan");
  const published = await publishedPipeline.json() as { published_id: number; configuration: { layouts: Array<{ id: number }> } };
  expect(published.published_id).toBeTruthy();

  // Upload a small valid prospect file, await the real Celery worker, and confirm the run's stage metrics.
  const prospects = [
    ["Taylor", "Morgan", "120 OAK ST", "SPRINGFIELD", "IL", "62701"],
    ["Jamie", "Reed", "44 LAKE AVE", "PEORIA", "IL", "61602"],
    ["Casey", "Brooks", "18 MAPLE RD", "CHAMPAIGN", "IL", "61820"],
  ];
  const csv = ["first_name,last_name,address_1,city,state,zip", ...prospects.map(row => row.join(",")), ""].join("\n");
  const runResponse = await adminApi.request.post("/api/v1/runs/upload", { multipart: {
    partner_id: String(partner.id), campaign_id: String(campaign.id), product_code: productCode,
    received_date: receivedDate, layout_id: String(layout.layout_id),
    pipeline_version_id: String(published.published_id), suppression_list_ids: "[]",
    file: { name: intakeFilename, mimeType: "text/csv", buffer: Buffer.from(csv) },
  } });
  expect(runResponse.status(), await runResponse.text()).toBe(202);
  const queuedRun = await runResponse.json() as { run_id: string; status: string };
  expect(queuedRun.status).toBe("QUEUED");

  let run: { status: string; failure_reason?: string } | undefined;
  await expect.poll(async () => {
    const response = await adminApi.request.get(`/api/v1/runs?partner_id=${partner.id}&limit=20`);
    await requireOk(response, "Poll pipeline run");
    const rows = await response.json() as Array<{ run_id: string; status: string; failure_reason?: string }>;
    run = rows.find(row => row.run_id === queuedRun.run_id);
    return run?.status;
  }, { timeout: 90_000, intervals: [500, 1000, 2000] }).toBe("COMPLETED");
  expect(run?.failure_reason).toBeFalsy();
  const metricsResponse = await adminApi.request.get(`/api/v1/runs/${queuedRun.run_id}/metrics`);
  await requireOk(metricsResponse, "Read completed run metrics");
  const metrics = await metricsResponse.json() as { metrics: Array<{ step_name: string }> };
  expect(metrics.metrics.map(metric => metric.step_name)).toEqual(expect.arrayContaining(["INTAKE", "FILE_STANDARDISATION", "VALIDATION", "SUPPRESSION", "STATE_FILTER", "CLIENT_SUPPRESSION", "OUTPUT"]));

  // Verify the completed run is visible in the same browser workspace used by operators.
  const workspace = new WorkspacePage(page);
  await workspace.signIn("admin", "admin@marketflow.local", /ADMIN/);
  await workspace.openSection("Pipelines", "Runs & downloads");
  await expect(page.getByRole("heading", { name: "Pipeline Run Metrics" })).toBeVisible();
  const partnerSelect = page.getByLabel("Partner");
  await expect(partnerSelect).toContainText(partnerCode);
  await partnerSelect.selectOption(String(partner.id));
  await expect(page.getByLabel("Product")).toContainText(productCode);
  await page.getByLabel("Product").selectOption(productCode);
  const runSelect = page.getByLabel("Run");
  await expect(runSelect).toContainText(intakeFilename, { timeout: 15_000 });
  await runSelect.selectOption(queuedRun.run_id);
  await expect(page.getByText(`Run #`, { exact: false })).toBeVisible();
  await expect(page.getByText("All pipeline stations completed.")).toBeVisible();

  await makerApi.dispose();
});
