import { randomUUID } from "node:crypto";
import { test, expect } from "../support/fixtures";
import { LoginPage } from "../pages/LoginPage";
import { demoTemplates, WidgetRegistryPage } from "../pages/WidgetRegistryPage";

type ValidationCase = { name: string; payload: Record<string, unknown>; expected: 200 | 422 };
const emptySchema: Record<string, unknown>[] = [];
const noDefaults: Record<string, unknown> = {};
const fields = ["first_name", "last_name", "address_1", "address_2", "city", "state", "zip", "dob", "last_mailed_date", "key_code"];
const pythonExpressions = [
  (field: string) => `upper(get(record, "${field}", ""))`,
  (field: string) => `lower(get(record, "${field}", ""))`,
  (field: string) => `trim(get(record, "${field}", ""))`,
  (field: string) => `to_string(get(record, "${field}", ""))`,
  (field: string) => `length(get(record, "${field}", ""))`,
  (field: string) => `coalesce(get(record, "${field}", ""), "UNKNOWN")`,
  (field: string) => `contains(get(record, "${field}", ""), "a")`,
  (field: string) => `starts_with(get(record, "${field}", ""), "A")`,
  (field: string) => `ends_with(get(record, "${field}", ""), "n")`,
  (field: string) => `get(record, "${field}", "") if get(record, "${field}", "") else "UNKNOWN"`,
  (field: string) => `get(record, "${field}", "") == "Austin"`,
  (field: string) => `get(record, "${field}", "") != "Seattle"`,
];

const pythonAccepted: ValidationCase[] = Array.from({ length: 24 }, (_, index) => {
  const field = fields[index % fields.length];
  const expression = pythonExpressions[index % pythonExpressions.length](field);
  return {
    name: `Python ${field} expression ${index + 1} safely transforms the sample candidate`,
    payload: { execution_mode: "PYTHON", source_code: `def transform(record, settings):\n    return {"${field}": ${expression}}`, settings_schema: emptySchema, default_settings: noDefaults },
    expected: 200,
  };
});

const pythonRejectedSources = [
  ["imports cannot open process or file access", "import os\ndef transform(record, settings):\n    return {}"],
  ["non-transform top-level function is rejected", "def enrich(record, settings):\n    return {}"],
  ["a third positional argument is rejected", "def transform(record, settings, context):\n    return {}"],
  ["a missing return statement is rejected", "def transform(record, settings):\n    pass"],
  ["multiple functions are rejected", "def transform(record, settings):\n    return {}\ndef helper():\n    return 1"],
  ["loops cannot iterate over production records", "def transform(record, settings):\n    for field in record:\n        pass\n    return {}"],
  ["assignment statements are outside the expression language", "def transform(record, settings):\n    city = record['city']\n    return {'city': city}"],
  ["attribute access cannot escape the record mapping", "def transform(record, settings):\n    return {'city': record.__class__}"],
  ["the Python open builtin is not available", "def transform(record, settings):\n    return {'city': open('/etc/passwd')}"],
  ["dynamic import helper is not available", "def transform(record, settings):\n    return {'city': __import__('os')}"],
  ["lambdas are not allowed in stored widget expressions", "def transform(record, settings):\n    return {'city': (lambda: 'Austin')()}"],
  ["list comprehensions are rejected", "def transform(record, settings):\n    return {'city': [x for x in record]}"],
  ["decorated widget functions are rejected", "@staticmethod\ndef transform(record, settings):\n    return {}"],
  ["annotated user functions are rejected", "def transform(record: dict, settings):\n    return {}"],
  ["keyword calls to helpers are rejected", "def transform(record, settings):\n    return {'city': upper(value='Austin')}"],
  ["unapproved helper names are rejected", "def transform(record, settings):\n    return {'city': normalize(record['city'])}"],
  ["unsupported output fields cannot leave the widget", "def transform(record, settings):\n    return {'social_security_number': '123'}"],
  ["nested object output is rejected", "def transform(record, settings):\n    return {'city': {'value': 'Austin'}}"],
  ["candidate key lookups fail safely when absent", "def transform(record, settings):\n    return {'city': record['unknown_field']}"],
  ["oversized string multiplication is limited", "def transform(record, settings):\n    return {'city': 'x' * 10000}"],
  ["non-finite numeric literals are rejected", "def transform(record, settings):\n    return {'key_code': 1e999}"],
  ["status must use the supported pipeline outcomes", "def transform(record, settings):\n    return {'status': 'BLOCKED'}"],
  ["wrong return type is rejected", "def transform(record, settings):\n    return ['not', 'a', 'mapping']"],
  ["multiple return paths cannot bypass validation", "def transform(record, settings):\n    if record:\n        return {}\n    return {}"],
].map(([reason, source], index) => ({
  name: `Python guard ${index + 1}: ${reason}`,
  payload: { execution_mode: "PYTHON", source_code: source, settings_schema: emptySchema, default_settings: noDefaults },
  expected: 422 as const,
}));

const sqlAcceptedSources = [
  ["select only the record key", "SELECT record_id FROM records"],
  ["uppercase city with approved UPPER", "SELECT record_id, UPPER(city) AS city FROM records"],
  ["lowercase city with approved LOWER", "SELECT record_id, LOWER(city) AS city FROM records"],
  ["trim names with approved TRIM", "SELECT record_id, TRIM(first_name) AS first_name FROM records"],
  ["left-trim an address with LTRIM", "SELECT record_id, LTRIM(address_1) AS address_1 FROM records"],
  ["right-trim state values with RTRIM", "SELECT record_id, RTRIM(state) AS state FROM records"],
  ["measure city text with LENGTH", "SELECT record_id, LENGTH(city) AS key_code FROM records"],
  ["select a city prefix with SUBSTR", "SELECT record_id, SUBSTR(city, 1, 3) AS city FROM records"],
  ["replace a city token with REPLACE", "SELECT record_id, REPLACE(city, 'Austin', 'AUSTIN') AS city FROM records"],
  ["round a computed candidate attribute", "SELECT record_id, ROUND(LENGTH(city), 0) AS key_code FROM records"],
  ["calculate a bounded absolute expression", "SELECT record_id, ABS(LENGTH(city) - 5) AS key_code FROM records"],
  ["coalesce missing address line two", "SELECT record_id, COALESCE(address_2, '') AS address_2 FROM records"],
  ["ifnull missing address line two", "SELECT record_id, IFNULL(address_2, '') AS address_2 FROM records"],
  ["nullif empty city values", "SELECT record_id, NULLIF(city, '') AS city FROM records"],
  ["inspect a city column type", "SELECT record_id, TYPEOF(city) AS city FROM records"],
  ["choose minimum city value per input record", "SELECT record_id, MIN(city) AS city FROM records GROUP BY record_id"],
  ["choose maximum city value per input record", "SELECT record_id, MAX(city) AS city FROM records GROUP BY record_id"],
  ["count grouped source rows", "SELECT record_id, COUNT(*) AS key_code FROM records GROUP BY record_id"],
  ["average a grouped city length", "SELECT record_id, AVG(LENGTH(city)) AS key_code FROM records GROUP BY record_id"],
  ["sum a grouped city length", "SELECT record_id, SUM(LENGTH(city)) AS key_code FROM records GROUP BY record_id"],
  ["apply a conditional city mapping", "SELECT record_id, CASE WHEN city = 'Austin' THEN 'AUSTIN' ELSE city END AS city FROM records"],
  ["cast ZIP text to a numeric key", "SELECT record_id, CAST(zip AS INTEGER) AS key_code FROM records"],
  ["filter records using a city prefix", "SELECT record_id FROM records WHERE city LIKE 'A%'"],
  ["return unique input record ids", "SELECT DISTINCT record_id FROM records"],
].map(([reason, source]) => ({
  name: `SQL read-only query ${reason}`,
  payload: { execution_mode: "SQL", source_code: source, settings_schema: emptySchema, default_settings: noDefaults },
  expected: 200 as const,
}));

const sqlRejectedSources = [
  ["UPDATE cannot mutate the source table", "UPDATE records SET city = 'Elsewhere'"],
  ["DELETE cannot remove source rows", "DELETE FROM records"],
  ["INSERT cannot add fabricated candidate rows", "INSERT INTO records (record_id) VALUES ('fake')"],
  ["DROP cannot destroy sandbox tables", "DROP TABLE records"],
  ["CREATE cannot add a second table", "CREATE TABLE exfiltration (value TEXT)"],
  ["ALTER cannot modify the records schema", "ALTER TABLE records ADD COLUMN extra TEXT"],
  ["ATTACH cannot open another database", "ATTACH DATABASE '/tmp/other.db' AS other"],
  ["DETACH is blocked", "DETACH DATABASE main"],
  ["PRAGMA cannot inspect engine settings", "PRAGMA database_list"],
  ["multiple SQL statements are rejected", "SELECT record_id FROM records; DROP TABLE records"],
  ["a query without record_id is rejected", "SELECT first_name FROM records"],
  ["a missing record table is rejected", "SELECT record_id FROM member_holdings"],
  ["database catalog reads are rejected", "SELECT name AS city FROM sqlite_master"],
  ["unapproved random function calls are blocked", "SELECT record_id, RANDOM() AS key_code FROM records"],
  ["wall-clock functions are blocked", "SELECT record_id, NOW() AS city FROM records"],
  ["extension loading is blocked", "SELECT record_id, LOAD_EXTENSION('payload') AS city FROM records"],
  ["external file readers are blocked", "SELECT record_id, READFILE('/etc/passwd') AS city FROM records"],
  ["unknown output columns are rejected", "SELECT record_id, first_name AS campaign_code FROM records"],
  ["invented ids are rejected", "SELECT 'invented-record' AS record_id FROM records"],
  ["duplicate record results are rejected", "WITH repeated AS (SELECT record_id FROM records UNION ALL SELECT record_id FROM records) SELECT record_id FROM repeated"],
  ["REPLACE statements cannot change candidate rows", "REPLACE INTO records (record_id) VALUES ('replacement')"],
  ["a query cannot use a table-valued directory reader", "SELECT record_id FROM json_each('[1,2,3]')"],
  ["queries must begin with SELECT or a read-only WITH", "VALUES ('not-select')"],
  ["SELECT cannot read a made-up outside schema", "SELECT record_id FROM external.records"],
].map(([reason, source]) => ({
  name: `SQL sandbox blocks ${reason}`,
  payload: { execution_mode: "SQL", source_code: source, settings_schema: emptySchema, default_settings: noDefaults },
  expected: 422 as const,
}));

const jsonAcceptedSources: Array<{ name: string; source: string; schema?: Record<string, unknown>[]; defaults?: Record<string, unknown> }> = [];
for (const field of fields.slice(0, 7)) {
  jsonAcceptedSources.push({ name: `sets a permitted ${field} value`, source: JSON.stringify([{ action: "set", field, value: `Demo ${field}` }]) });
}
for (const [action, field] of [["uppercase", "city"], ["uppercase", "state"], ["lowercase", "city"], ["lowercase", "state"], ["trim", "first_name"], ["trim", "last_name"]]) {
  jsonAcceptedSources.push({ name: `${action} works on ${field}`, source: JSON.stringify([{ action, field }]) });
}
jsonAcceptedSources.push(
  { name: "blank rejects an absent second address line without a value", source: JSON.stringify([{ action: "reject_if", field: "address_2", operator: "blank", reason_code: "NO_ADDRESS_2" }]) },
  { name: "not_blank accepts a required first name rule", source: JSON.stringify([{ action: "reject_if", field: "first_name", operator: "not_blank", reason_code: "MISSING_NAME" }]) },
  { name: "equals compares the sample city case insensitively", source: JSON.stringify([{ action: "reject_if", field: "city", operator: "equals", value: "Austin" }]) },
  { name: "not_equals permits a different target city", source: JSON.stringify([{ action: "reject_if", field: "city", operator: "not_equals", value: "Seattle" }]) },
  { name: "in checks a sample city against a list", source: JSON.stringify([{ action: "reject_if", field: "city", operator: "in", value: ["Austin", "Dallas"] }]) },
  { name: "not_in checks an excluded city list", source: JSON.stringify([{ action: "reject_if", field: "city", operator: "not_in", value: ["Seattle", "Miami"] }]) },
  { name: "contains checks a substring in the city", source: JSON.stringify([{ action: "reject_if", field: "city", operator: "contains", value: "us" }]) },
  { name: "greater_than compares the ZIP as a number", source: JSON.stringify([{ action: "reject_if", field: "zip", operator: "greater_than", value: 70000 }]) },
  { name: "less_than compares the ZIP as a number", source: JSON.stringify([{ action: "reject_if", field: "zip", operator: "less_than", value: 80000 }]) },
  { name: "setting references use a declared string input", source: JSON.stringify([{ action: "set", field: "city", setting: "replacement_city" }]), schema: [{ key: "replacement_city", label: "Replacement city", field_type: "string" }], defaults: { replacement_city: "Austin" } },
  { name: "setting references use a declared select input", source: JSON.stringify([{ action: "set", field: "state", setting: "target_state" }]), schema: [{ key: "target_state", label: "Target state", field_type: "select", options: ["TX", "CA"] }], defaults: { target_state: "TX" } },
);
const jsonAccepted: ValidationCase[] = jsonAcceptedSources.map(({ name, source, schema = emptySchema, defaults = noDefaults }) => ({
  name: `JSON rule ${name}`,
  payload: { execution_mode: "JSON", source_code: source, settings_schema: schema, default_settings: defaults },
  expected: 200,
}));

const jsonRejectedSources = [
  ["invalid JSON syntax", "[{action: uppercase}]", emptySchema, noDefaults],
  ["a single object instead of a rule array", '{"action":"uppercase","field":"city"}', emptySchema, noDefaults],
  ["unknown action", '[{"action":"delete","field":"city"}]', emptySchema, noDefaults],
  ["unknown output field", '[{"action":"uppercase","field":"campaign_code"}]', emptySchema, noDefaults],
  ["missing target field", '[{"action":"trim"}]', emptySchema, noDefaults],
  ["unknown comparison operator", '[{"action":"reject_if","field":"city","operator":"regex","value":"A.*"}]', emptySchema, noDefaults],
  ["equals without a comparison value", '[{"action":"reject_if","field":"city","operator":"equals"}]', emptySchema, noDefaults],
  ["in with a numeric instead of list/string value", '[{"action":"reject_if","field":"city","operator":"in","value":7}]', emptySchema, noDefaults],
  ["not_in with an object comparison", '[{"action":"reject_if","field":"city","operator":"not_in","value":{"city":"Austin"}}]', emptySchema, noDefaults],
  ["numeric comparison with a nonnumeric literal", '[{"action":"reject_if","field":"zip","operator":"greater_than","value":"many"}]', emptySchema, noDefaults],
  ["lowercase reason code", '[{"action":"reject_if","field":"zip","operator":"blank","reason_code":"missing_zip"}]', emptySchema, noDefaults],
  ["undefined settings reference", '[{"action":"set","field":"city","setting":"unknown_city"}]', emptySchema, noDefaults],
  ["set action without a value or setting", '[{"action":"set","field":"city"}]', emptySchema, noDefaults],
  ["unsupported action property", '[{"action":"trim","field":"city","value":"x"}]', emptySchema, noDefaults],
  ["nested object output value", '[{"action":"set","field":"city","value":{"city":"Austin"}}]', emptySchema, noDefaults],
  ["record identity cannot be overwritten", '[{"action":"set","field":"record_id","value":"fake"}]', emptySchema, noDefaults],
  ["missing field for reject rule", '[{"action":"reject_if","operator":"blank"}]', emptySchema, noDefaults],
  ["reject rule without required comparison", '[{"action":"reject_if","field":"city","operator":"contains"}]', emptySchema, noDefaults],
  ["setting key outside settings schema", '[{"action":"reject_if","field":"city","operator":"equals","setting":"target"}]', [{ key: "other", label: "Other", field_type: "string" }], { other: "Austin" }],
  ["select setting default outside its option list", '[{"action":"set","field":"state","setting":"target"}]', [{ key: "target", label: "Target", field_type: "select", options: ["CA", "NY"] }], { target: "TX" }],
  ["duplicate setting schema keys", "[]", [{ key: "target", label: "First", field_type: "string" }, { key: "target", label: "Second", field_type: "string" }], {}],
  ["too many rules", JSON.stringify(Array.from({ length: 101 }, () => ({ action: "trim", field: "city" }))), emptySchema, noDefaults],
  ["JSON source must be a rule array", '"trim city"', emptySchema, noDefaults],
].map(([reason, source, schema, defaults], index) => ({
  name: `JSON safety rule ${index + 1}: rejects ${reason}`,
  payload: { execution_mode: "JSON", source_code: source, settings_schema: schema, default_settings: defaults },
  expected: 422 as const,
}));

const validationCases = [pythonAccepted, pythonRejectedSources, sqlAcceptedSources, sqlRejectedSources, jsonAccepted, jsonRejectedSources].flat();
if (validationCases.length !== 143) throw new Error(`Expected 143 backend validation cases, got ${validationCases.length}`);

test.describe("Widget registry backend validation: 143 targeted rules", () => {
  for (const validationCase of validationCases) {
    test(validationCase.name, async ({ adminApi }) => {
      const response = await adminApi.validateWidget(validationCase.payload);
      expect(response.status(), await response.text()).toBe(validationCase.expected);
      if (validationCase.expected === 200) {
        expect((await response.json()).valid).toBe(true);
      } else {
        expect((await response.json()).detail).toBeTruthy();
      }
    });
  }
});

test.describe("Widget registry browser workflows: five real UI cases", () => {
  for (const [index, template] of demoTemplates.entries()) {
    test(`Admin loads ${template.label}, validates, publishes, and exposes it to its partner pipeline`, async ({ page, adminApi }) => {
      const login = new LoginPage(page);
      await login.signInAs("admin");
      const registry = new WidgetRegistryPage(page);
      await registry.open("admin");

      const suffix = randomUUID().slice(0, 8);
      const key = `pw_${template.id}_${suffix}`;
      const name = `PW ${template.label} ${suffix}`;
      await registry.loadTemplate(template.id, key, name);
      await expect(page.getByLabel("Execution mode")).toHaveValue(template.mode);
      await registry.validateAndSaveDraft();
      await registry.publishCard(name);

      const partnersResponse = await adminApi.listPartners();
      expect(partnersResponse.ok(), await partnersResponse.text()).toBe(true);
      const partners = await partnersResponse.json();
      const partner = partners.find((item: { code: string }) => item.code === "FIRST_MIDWEST_BANK");
      expect(partner).toBeTruthy();
      const widgetsResponse = await adminApi.customWidgets();
      expect(widgetsResponse.ok(), await widgetsResponse.text()).toBe(true);
      const widgets = await widgetsResponse.json();
      const widget = widgets.find((item: { widget_key: string; status: string }) => item.widget_key === key && item.status === "PUBLISHED");
      expect(widget).toBeTruthy();

      const pipelineResponse = await adminApi.readPipeline(partner.id);
      expect(pipelineResponse.ok(), await pipelineResponse.text()).toBe(true);
      const pipeline = await pipelineResponse.json();
      expect(pipeline.library.some((item: { widget_key: string; status: string }) => item.widget_key === key && item.status === "PUBLISHED")).toBe(true);

      if (index === 2) {
        const saved = await adminApi.attachWidgetToPipeline(partner.id, widget);
        expect(saved.widgets[widget.step]).toBe(widget.id);
        const persisted = await adminApi.readPipeline(partner.id);
        const persistedPipeline = await persisted.json();
        expect(persistedPipeline.steps).toContain(widget.step);
        expect(persistedPipeline.widgets[widget.step]).toBe(widget.id);
      }
    });
  }

});
