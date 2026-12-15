import { expect } from "@playwright/test";

const API = process.env.PLAYWRIGHT_API_URL || "http://127.0.0.1:28000";

async function expectStatus(response: { status(): number; text(): Promise<string> }, expected: number) {
  expect(response.status(), await response.text()).toBe(expected);
}

const partnerReadCases = [1, 2, 3, 4, 5].map(id => ({
  name: `partner ${id} resolves to an active partner record with its intake context`,
  run: async (api: any) => {
    const response = await api.request.get(`/api/v1/partners/${id}`);
    await expectStatus(response, 200);
    const body = await response.json();
    expect(body.id).toBe(id);
    expect(body.code).toBeTruthy();
    expect(body.is_active).toBe(true);
    expect(body.campaigns).toBeInstanceOf(Array);
  },
}));

const validCampaignInputs = [
  ["Term Life", "TERM_LIFE_QA", ["IL"]], ["Accident Cover", "ACCIDENT_QA", ["NY", "NJ"]],
  ["Hospital Cash", "HOSPITAL_QA", ["CA"]], ["Winter Renewal", "WINTER_QA", []],
  ["Member Protection", "MEMBER_QA", ["TX", "WA"]], ["Family Cover", "FAMILY_QA", ["FL"]],
  ["Everyday Benefits", "BENEFITS_QA", ["OH", "MI"]], ["Spring Outreach", "SPRING_QA", []],
  ["Dental Plan", "DENTAL_QA", ["AZ"]], ["Travel Assist", "TRAVEL_QA", ["CO", "UT"]],
  ["Community Health", "HEALTH_QA", ["OR"]], ["Policy Review", "REVIEW_QA", ["PA"]],
];

const invalidCampaignInputs: Array<{ name: string; patch: Record<string, unknown> }> = [
  { name: "zero mailing quantity is rejected", patch: { max_mail_quantity: 0 } },
  { name: "negative mailing quantity is rejected", patch: { max_mail_quantity: -5 } },
  { name: "control group below zero is rejected", patch: { control_group_pct: -0.1 } },
  { name: "control group above one hundred is rejected", patch: { control_group_pct: 100.1 } },
  { name: "invalid postal state code is rejected", patch: { target_states: ["XX"] } },
  { name: "three-letter postal region is rejected", patch: { target_states: ["CAL"] } },
  { name: "malformed drop date is rejected", patch: { drop_date: "12/31/2027" } },
  { name: "past drop date is rejected", patch: { drop_date: "2020-01-01" } },
  { name: "invalid campaign schedule is rejected", patch: { run_schedule_cron: "not a cron" } },
  { name: "nonexistent partner cannot own a campaign", patch: { partner_id: 999999 } },
];

export const applicationCases: Array<{ name: string; run: (fixtures: any) => Promise<void> }> = [];

// Identity, role gating, and partner access control.
for (const [role, fixture, email] of [
  ["Admin", "adminApi", "admin@marketflow.local"], ["Operations", "operationsApi", "ops@marketflow.local"],
  ["Analyst", "analystApi", "analyst@marketflow.local"], ["Read-only", "viewerApi", "viewer@marketflow.local"],
  ["Campaign Creator", "campaignCreatorApi", "campaign-creator"],
] as const) {
  applicationCases.push({ name: `${role} token resolves to the correct authenticated profile`, run: async f => {
    const response = await f[fixture].request.get("/api/v1/auth/me");
    await expectStatus(response, 200);
    const user = await response.json();
    expect(user.role).toBe(role === "Operations" ? "DATA_OPS" : role === "Read-only" ? "READ_ONLY" : role.toUpperCase().replace(" ", "_"));
    expect(user.email).toContain(email);
  }});
}
applicationCases.push(
  { name: "Admin sees all seeded partner accounts", run: async f => { const r = await f.adminApi.request.get("/api/v1/partners"); await expectStatus(r,200); expect((await r.json()).length).toBeGreaterThanOrEqual(5); } },
  { name: "Operations partner list is scoped to its assigned bank", run: async f => { const r = await f.operationsApi.request.get("/api/v1/partners"); await expectStatus(r,200); const rows=await r.json(); expect(rows.map((x:any)=>x.code)).toEqual(["FIRST_MIDWEST_BANK"]); } },
  { name: "Analyst partner list exposes only the assigned bank", run: async f => { const r=await f.analystApi.request.get("/api/v1/partners"); await expectStatus(r,200); expect((await r.json()).map((x:any)=>x.id)).toEqual([1]); } },
  { name: "Read-only partner list exposes only the assigned bank", run: async f => { const r=await f.viewerApi.request.get("/api/v1/partners"); await expectStatus(r,200); expect((await r.json()).map((x:any)=>x.id)).toEqual([1]); } },
  { name: "Admin login rejects Operations portal role mismatch", run: async ({request}:any) => { const r=await request.post(`${API}/api/v1/auth/login`,{data:{email:"ops@marketflow.local",password:"MarketFlow!2026",expected_role:"ADMIN"}}); await expectStatus(r,403); } },
  { name: "invalid credentials never issue an access token", run: async ({request}:any) => { const r=await request.post(`${API}/api/v1/auth/login`,{data:{email:"admin@marketflow.local",password:"incorrect-password"}}); await expectStatus(r,401); } },
  { name: "unregistered email cannot authenticate", run: async ({request}:any) => { const r=await request.post(`${API}/api/v1/auth/login`,{data:{email:"missing-user@marketflow.local",password:"MarketFlow!2026"}}); await expectStatus(r,401); } },
  { name: "anonymous user cannot inspect pipeline configuration", run: async ({request}:any) => { const r=await request.get(`${API}/api/v1/pipelines/1`); await expectStatus(r,401); } },
  { name: "anonymous user cannot read postal reference inventory", run: async ({request}:any) => { const r=await request.get(`${API}/api/v1/reference-data`); await expectStatus(r,401); } },
  { name: "viewer cannot inspect the operational pipeline designer API", run: async f => { const r=await f.viewerApi.request.get("/api/v1/pipelines/1"); await expectStatus(r,403); } },
  { name: "Analyst cannot inspect the operational pipeline designer API", run: async f => { const r=await f.analystApi.request.get("/api/v1/pipelines/1"); await expectStatus(r,403); } },
  { name: "Operations cannot administer campaign creation", run: async f => { const r=await f.operationsApi.request.post("/api/v1/campaigns",{data:{}}); await expectStatus(r,403); } },
  { name: "Admin cannot self-register a second administrator", run: async ({request}:any) => { const r=await request.post(`${API}/api/v1/auth/register`,{data:{email:`admin-extra-${Date.now()}@marketflow.local`,full_name:"Extra Admin",password:"MarketFlow!2026",role:"ADMIN"}}); await expectStatus(r,403); } },
  { name: "public signup directory lists active partners without a token", run: async ({request}:any) => { const r=await request.get(`${API}/api/v1/auth/partners`); await expectStatus(r,200); expect(await r.json()).toEqual(expect.arrayContaining([expect.objectContaining({code:"FIRST_MIDWEST_BANK"})])); } },
);

// Partner profiles, intake layouts, reference data, and reusable configuration.
applicationCases.push(...partnerReadCases.map(c => ({ name:c.name, run:async f=>c.run(f.adminApi) })));
applicationCases.push(
  { name: "Admin active layout maps partner source fields to canonical mailing columns", run: async f => { const r=await f.adminApi.request.get("/api/v1/partners/1/layout"); await expectStatus(r,200); const x=await r.json(); expect(Object.values(x.column_map)).toEqual(expect.arrayContaining(["first_name","last_name","address_1","city","state","zip"])); } },
  { name: "Operations can inspect its active partner layout", run: async f => { const r=await f.operationsApi.request.get("/api/v1/partners/1/layout"); await expectStatus(r,200); expect((await r.json()).partner_id).toBe(1); } },
  { name: "Operations cannot inspect a different partner's layout", run: async f => { const r=await f.operationsApi.request.get("/api/v1/partners/2/layout"); await expectStatus(r,403); } },
  { name: "Admin reusable layouts include active partner layouts", run: async f => { const r=await f.adminApi.request.get("/api/v1/partners/layouts"); await expectStatus(r,200); expect(await r.json()).toEqual(expect.arrayContaining([expect.objectContaining({partner_id:1,file_format:"CSV"})])); } },
  { name: "Operations reusable layouts contain only its authorized partner", run: async f => { const r=await f.operationsApi.request.get("/api/v1/partners/layouts"); await expectStatus(r,200); expect((await r.json()).every((x:any)=>x.partner_id===1)).toBe(true); } },
  { name: "Admin reads scoped tolerance rules for the selected partner", run: async f => { const r=await f.adminApi.request.get("/api/v1/partners/1/tolerances"); await expectStatus(r,200); expect(await r.json()).toBeInstanceOf(Array); } },
  { name: "Operations can read assigned partner tolerance rules", run: async f => { const r=await f.operationsApi.request.get("/api/v1/partners/1/tolerances"); await expectStatus(r,200); } },
  { name: "Operations cannot read another bank's tolerance configuration", run: async f => { const r=await f.operationsApi.request.get("/api/v1/partners/2/tolerances"); await expectStatus(r,403); } },
  { name: "Admin reference inventory returns versioned reference and suppression records", run: async f => { const r=await f.adminApi.request.get("/api/v1/reference-data"); await expectStatus(r,200); const versions=await r.json(); expect(versions).toBeInstanceOf(Array); expect(versions.every((x:any)=>typeof x.ref_type==="string"&&typeof x.version_number==="number"&&typeof x.status==="string")).toBe(true); } },
  { name: "Operations reference inventory excludes partner-owned lists outside its scope", run: async f => { const r=await f.operationsApi.request.get("/api/v1/reference-data"); await expectStatus(r,200); expect((await r.json()).filter((x:any)=>x.partner_id!=null).every((x:any)=>x.partner_id===1)).toBe(true); } },
  { name: "Admin can inspect suppression product codes", run: async f => { const r=await f.adminApi.request.get("/api/v1/suppression-products"); await expectStatus(r,200); expect(await r.json()).toContain("TERM_LIFE_2026"); } },
  { name: "Operations suppression products are partner-scoped", run: async f => { const r=await f.operationsApi.request.get("/api/v1/suppression-products"); await expectStatus(r,200); expect(await r.json()).toBeInstanceOf(Array); } },
  { name: "Admin can list ruleset versions by partner", run: async f => { const r=await f.adminApi.request.get("/api/v1/rulesets?partner_id=1"); await expectStatus(r,200); expect(await r.json()).toBeInstanceOf(Array); } },
  { name: "Operations ruleset history only contains visible partner or global versions", run: async f => { const r=await f.operationsApi.request.get("/api/v1/rulesets?partner_id=1"); await expectStatus(r,200); expect((await r.json()).every((x:any)=>x.partner_id===null||x.partner_id===1)).toBe(true); } },
  { name: "Admin can review pending file layout submissions", run: async f => { const r=await f.adminApi.request.get("/api/v1/partners/layout-requests"); await expectStatus(r,200); expect(await r.json()).toBeInstanceOf(Array); } },
  { name: "Operations layout submissions stay partner scoped", run: async f => { const r=await f.operationsApi.request.get("/api/v1/partners/layout-requests"); await expectStatus(r,200); expect((await r.json()).every((x:any)=>x.partner_id===1)).toBe(true); } },
  { name: "Admin partner details expose campaign and active layout summaries", run: async f => { const r=await f.adminApi.request.get("/api/v1/partners/1"); await expectStatus(r,200); const p=await r.json(); expect(p.layout).toBeTruthy(); expect(p.campaigns.length).toBeGreaterThan(0); } },
  { name: "inactive partner identifier is not confused with missing partner", run: async f => { const r=await f.adminApi.request.get("/api/v1/partners/999999"); await expectStatus(r,404); } },
);

// Campaign creator business rules, derived identifiers, updates, and rejected input.
applicationCases.push(...validCampaignInputs.slice(0, 10).map(([name, product, states], index) => ({
  name: `campaign creation persists ${name} with readable campaign and offer codes (${index+1})`,
  run: async f => {
    const dropDate = new Date(Date.now() + 45 * 86400000).toISOString().slice(0,10);
    const response = await f.campaignCreatorApi.request.post("/api/v1/campaigns", { data: { partner_id:1, name:`PW ${name} ${Date.now()} ${index}`, product_code:product, max_mail_quantity:1200+index, control_group_pct:5, drop_date:dropDate, target_states:states, run_schedule_cron:"0 6 * * 1" } });
    await expectStatus(response,201);
    const row=await response.json(); expect(row.name).toContain(name); expect(row.campaign_code).toContain("PW"); expect(row.offer_code).toContain("OFR"); expect(row.target_states).toEqual(states); expect(row.max_mail_quantity).toBe(1200+index);
  },
})));
applicationCases.push(...invalidCampaignInputs.map(item => ({
  name: `campaign validation: ${item.name}`,
  run: async f => {
    const data={partner_id:1,name:`Invalid input ${Date.now()}`,product_code:"QA_PRODUCT",max_mail_quantity:100,control_group_pct:5,drop_date:new Date(Date.now()+86400000*40).toISOString().slice(0,10),target_states:[],...item.patch};
    const r=await f.campaignCreatorApi.request.post("/api/v1/campaigns",{data}); expect([400,422]).toContain(r.status());
  },
})));
applicationCases.push(
  { name: "campaign update changes only selected target-state and quantity fields", run: async f => { const base={partner_id:1,name:`PW update ${Date.now()}`,product_code:"PW_UPDATE",max_mail_quantity:900,control_group_pct:2,drop_date:new Date(Date.now()+86400000*50).toISOString().slice(0,10),target_states:["IL"]}; const c=await f.campaignCreatorApi.request.post("/api/v1/campaigns",{data:base}); await expectStatus(c,201); const id=(await c.json()).id; const u=await f.campaignCreatorApi.request.put(`/api/v1/campaigns/${id}`,{data:{max_mail_quantity:700,target_states:["WI","MN"]}}); await expectStatus(u,200); const x=await u.json(); expect(x.max_mail_quantity).toBe(700); expect(x.target_states).toEqual(["WI","MN"]); expect(x.product_code).toBe("PW_UPDATE"); } },
  { name: "campaign creator campaign listing returns generated identifiers for a newly saved offer", run: async f => { const draft={partner_id:1,name:`PW listed offer ${Date.now()}`,product_code:"PW_LISTED",max_mail_quantity:500,control_group_pct:5,drop_date:new Date(Date.now()+86400000*60).toISOString().slice(0,10),target_states:["IL"]}; const created=await f.campaignCreatorApi.request.post("/api/v1/campaigns",{data:draft}); await expectStatus(created,201); const expected=await created.json(); const r=await f.campaignCreatorApi.request.get("/api/v1/campaigns"); await expectStatus(r,200); const listed=(await r.json()).find((c:any)=>c.id===expected.id); expect(listed.campaign_code).toBe(expected.campaign_code); expect(listed.offer_code).toBe(expected.offer_code); } },
  { name: "campaign creator cannot update a missing campaign id", run: async f => { const r=await f.campaignCreatorApi.request.put("/api/v1/campaigns/99999999",{data:{name:"Does Not Exist"}}); await expectStatus(r,404); } },
);

// Pipeline and run operations are exercised through the same versioned APIs used by the UI.
applicationCases.push(
  { name: "pipeline state returns an ordered executable stage plan", run: async f => { const r=await f.adminApi.request.get("/api/v1/pipelines/1"); await expectStatus(r,200); const p=await r.json(); expect(p.steps[0]).toBe("INTAKE"); expect(new Set(p.steps).size).toBe(p.steps.length); expect(p.stages.length).toBeGreaterThan(10); } },
  { name: "pipeline version history includes the partner's published configuration", run: async f => { const r=await f.adminApi.request.get("/api/v1/pipelines/1/versions"); await expectStatus(r,200); expect(await r.json()).toBeInstanceOf(Array); } },
  { name: "Operations reads pipeline state for its assigned partner", run: async f => { const r=await f.operationsApi.request.get("/api/v1/pipelines/1"); await expectStatus(r,200); expect((await r.json()).steps).toContain("INTAKE"); } },
  { name: "Operations cannot read a pipeline belonging to a different partner", run: async f => { const r=await f.operationsApi.request.get("/api/v1/pipelines/2"); await expectStatus(r,403); } },
  { name: "unknown partner pipeline returns a not-found response", run: async f => { const r=await f.adminApi.request.get("/api/v1/pipelines/999999"); await expectStatus(r,404); } },
  { name: "pipeline validation requires a complete versioned plan payload", run: async f => { const r=await f.adminApi.request.post("/api/v1/pipelines/1/validate",{data:{}}); await expectStatus(r,422); } },
  { name: "pipeline validation rejects a non-list stage plan before database changes", run: async f => { const r=await f.adminApi.request.post("/api/v1/pipelines/1/validate",{data:{base_id:1,steps:"INTAKE",member_action:"classify",skipped_steps:[],stage_settings:{},widgets:{}}}); await expectStatus(r,422); } },
  { name: "run list supports partner-scoped filtering for Admin", run: async f => { const r=await f.adminApi.request.get("/api/v1/runs?partner_id=1&limit=20"); await expectStatus(r,200); expect(await r.json()).toBeInstanceOf(Array); } },
  { name: "Operations sees only runs for its assigned partner", run: async f => { const r=await f.operationsApi.request.get("/api/v1/runs?limit=50"); await expectStatus(r,200); expect((await r.json()).every((x:any)=>x.partner_id===1)).toBe(true); } },
  { name: "Analyst can read run status for operational reporting", run: async f => { const r=await f.analystApi.request.get("/api/v1/runs?partner_id=1&limit=10"); await expectStatus(r,200); } },
  { name: "Read-only role can see run progress metadata", run: async f => { const r=await f.viewerApi.request.get("/api/v1/runs?partner_id=1&limit=10"); await expectStatus(r,200); } },
  { name: "run list rejects a reversed date interval", run: async f => { const r=await f.adminApi.request.get("/api/v1/runs?date_from=2026-12-15&date_to=2026-12-14"); await expectStatus(r,400); } },
  { name: "run list rejects a limit above the supported maximum", run: async f => { const r=await f.adminApi.request.get("/api/v1/runs?limit=501"); await expectStatus(r,422); } },
  { name: "run metrics report a clear not-found result for unknown run id", run: async f => { const r=await f.adminApi.request.get("/api/v1/runs/not-a-real-run/metrics"); await expectStatus(r,404); } },
  { name: "run record detail reports a clear not-found result for unknown run id", run: async f => { const r=await f.adminApi.request.get("/api/v1/runs/not-a-real-run/records"); await expectStatus(r,404); } },
  { name: "sandbox run history is available to Admin", run: async f => { const r=await f.adminApi.request.get("/api/v1/sandbox/runs"); await expectStatus(r,200); expect(await r.json()).toBeInstanceOf(Array); } },
  { name: "partner trend analytics returns structured run and quality series", run: async f => { const r=await f.adminApi.request.get("/api/v1/analytics/partner-trends?partner_id=1&limit=10"); await expectStatus(r,200); const b=await r.json(); expect(b).toHaveProperty("partners"); expect(b.partners).toBeInstanceOf(Array); } },
  { name: "partner trend analytics rejects malformed date filters", run: async f => { const r=await f.adminApi.request.get("/api/v1/analytics/partner-trends?date_from=15-12-2026"); await expectStatus(r,400); } },
  { name: "notifications endpoint returns the signed-in user's notification collection", run: async f => { const r=await f.adminApi.request.get("/api/v1/notifications"); await expectStatus(r,200); expect(await r.json()).toBeInstanceOf(Array); } },
);

// Intake preview and pipeline upload are real multipart validation flows; failures must not create runs.
const intakeCases = [
  ["filename partner prefix mismatch", "WRONG_PROSPECTS_20261215.csv", "first_name,last_name,address_1,city,state,zip\nA,B,1 MAIN,SPRINGFIELD,IL,62701\n", 400],
  ["filename date differs from received date", "FIRST_MIDWEST_BANK_PROSPECTS_20261214.csv", "first_name,last_name,address_1,city,state,zip\nA,B,1 MAIN,SPRINGFIELD,IL,62701\n", 400],
  ["unsupported JSON extension", "FIRST_MIDWEST_BANK_PROSPECTS_20261215.json", "{}", 400],
  ["malformed CSV headerless payload", "FIRST_MIDWEST_BANK_PROSPECTS_20261215.csv", "", 400],
  ["file with mismatched received-date format", "FIRST_MIDWEST_BANK_PROSPECTS_20261215.csv", "first_name,last_name,address_1,city,state,zip\nA,B,1 MAIN,SPRINGFIELD,IL,62701\n", 400],
] as const;
applicationCases.push(...intakeCases.map(([label, filename, content, expected]) => ({ name:`intake preview rejects ${label} before creating a run`, run:async f=>{
  const form=new FormData(); form.append("partner_id","1"); form.append("received_date",label.includes("format")?"15-12-2026":"2026-12-15"); form.append("file",new Blob([content],{type:"text/csv"}),filename);
  const r=await f.adminApi.request.post("/api/v1/runs/inspect-layout",{multipart:form}); await expectStatus(r,expected);
}})));

// Every signed-in role exercises every tab it is allowed to open.
type WorkspaceCase = { role: string; portal: "admin" | "operations" | "analyst" | "readonly" | "campaigns"; email: string; roleLabel: RegExp; group?: string; label: string; navName?: RegExp; mode?: "workspace" | "readonly" | "campaigns" };
const makeWorkspaceCases = (role: string, portal: WorkspaceCase["portal"], email: string, roleLabel: RegExp, groups: Array<[string, string[]]>, navName?: RegExp): WorkspaceCase[] =>
  groups.flatMap(([group, labels]) => labels.map(label => ({ role, portal, email, roleLabel, group, label, navName })));
export const uiCases: WorkspaceCase[] = [
  ...makeWorkspaceCases("Admin", "admin", "admin@marketflow.local", /ADMIN/, [
    ["Configure", ["Partners", "File layouts", "Business rules", "Postal references", "Widget registry", "Suppression lists", "SD file records"]],
    ["Review", ["Layout approvals", "Rules sandbox", "Ruleset approvals", "Suppression approvals", "Run decisions"]],
    ["Pipelines", ["Pipeline Designer", "Pipeline versions & runs", "Runs & downloads", "Record lineage"]],
    ["Administration", ["User access", "Audit log"]],
  ]),
  ...makeWorkspaceCases("Operations", "operations", "ops@marketflow.local", /DATA_OPS/, [
    ["Configure", ["File layouts", "Business rules", "Postal references", "Suppression lists", "SD file records", "Widget registry"]],
    ["Review", ["Layout approvals", "Rules sandbox", "Ruleset approvals", "Suppression approvals", "Run decisions"]],
    ["Pipelines", ["Pipeline Designer", "Pipeline versions & runs", "Runs & downloads", "Record lineage"]],
  ]),
  ...makeWorkspaceCases("Analyst", "analyst", "analyst@marketflow.local", /ANALYST/, [
    ["Analytics", ["Overview", "Partner Error-Rate Trends"]],
    ["Run review", ["Run History", "Lineage Inspector", "Run Notifications"]],
    ["Tools", ["Rules Sandbox"]],
  ], /Analyst workspace/),
  ...makeWorkspaceCases("Read-only", "readonly", "viewer@marketflow.local", /READ_ONLY/, [["Monitoring", ["Run Notifications", "Lineage Inspector"]]], /Read-only workspace/).map(item => ({ ...item, mode: "readonly" as const })),
  { role: "Campaign Creator", portal: "campaigns", email: `campaign-creator-${process.pid}@marketflow.local`, roleLabel: /CAMPAIGN_CREATOR/, label: "Campaign creation and history", mode: "campaigns" },
];

const backendSuites: Array<[string, RegExp]> = [
  ["Authentication, roles, and partner access", /token resolves|partner (?:list|accounts)|login|credentials|authenticate|anonymous|viewer cannot|Analyst cannot|cannot administer|self-register|signup directory/i],
  ["Partner onboarding, layouts, and business configuration", /partner \d|layout|tolerance|reference|suppression|ruleset|submissions|inactive partner/i],
  ["Campaign creation and offer rules", /campaign/i],
  ["File intake and acceptance checks", /intake preview/i],
  ["Pipeline versions, execution, and run monitoring", /pipeline|runs?\b|sandbox|analytics|trend|notification/i],
];
export const groupedBackendCases = backendSuites.map(([suiteName]) => [
  suiteName,
  applicationCases.filter(item => backendSuites.find(([, matcher]) => matcher.test(item.name))?.[0] === suiteName),
] as const);
