export type UserRole = "ADMIN" | "DATA_OPS" | "ANALYST" | "READ_ONLY" | "CAMPAIGN_CREATOR";

export interface AuthUser {
  id: number;
  email: string;
  full_name: string;
  role: UserRole;
  partner_id: number | null;
  partner_ids?: number[];
}

export interface PartnerOption {
  id: number;
  code: string;
  name: string;
}

export interface RolePortalConfig {
  role: UserRole;
  slug: string;
  title: string;
  subtitle: string;
  accentColor: string;
  badgeBg: string;
  demoEmail: string;
  permissions: string[];
}

export const ROLE_PORTALS: RolePortalConfig[] = [
  {
    role: "ADMIN",
    slug: "admin",
    title: "Platform Administration",
    subtitle: "User governance, partner onboarding, rule configuration & Maker-Checker approvals",
    accentColor: "#DC9B9B",
    badgeBg: "#F6F4E8",
    demoEmail: "admin@marketflow.local",
    permissions: [
      "Manage user accounts, RBAC roles, and partner access scopes",
      "Onboard partners, configure layouts, and manage reference datasets",
      "Configure validation rules, match keys, and error-rate tolerances",
      "Review and approve sensitive requests submitted by other users (self-approval blocked)",
    ],
  },
  {
    role: "DATA_OPS",
    slug: "operations",
    title: "Data Operations",
    subtitle: "File intake, layout mapping, pipeline execution & tolerance breach investigation",
    accentColor: "#C0E1D2",
    badgeBg: "#E5EEE4",
    demoEmail: "ops@marketflow.local",
    permissions: [
      "Upload partner CSV/Excel files and apply existing partner layouts",
      "Submit new layout configurations and suppression lists for Admin approval",
      "Start, monitor, and retry failed pipeline processing steps",
      "Investigate tolerance breaches and download authorized mail/reject files",
      "Approve or reject run decision requests submitted by another user",
    ],
  },
  {
    role: "ANALYST",
    slug: "analyst",
    title: "Campaign & Data Analyst",
    subtitle: "Quality reporting, error-rate trend monitoring & DBM selection configuration",
    accentColor: "#C0E1D2",
    badgeBg: "#E5EEE4",
    demoEmail: "analyst@marketflow.local",
    permissions: [
      "View run waterfall reports and partner data-quality dashboards",
      "Monitor error-rate trends, deduplication, and suppression statistics",
      "Configure campaign selection criteria and analyze propensity scoring",
      "Export authorized analytical reports (upload and run control restricted)",
    ],
  },
  {
    role: "READ_ONLY",
    slug: "readonly",
    title: "Read-Only Audit & View",
    subtitle: "Restricted view-only access to dashboards, run status & masked audit records",
    accentColor: "#E5EEE4",
    badgeBg: "#F6F4E8",
    demoEmail: "viewer@marketflow.local",
    permissions: [
      "View authorized operational dashboards and pipeline run statuses",
      "Inspect waterfall counts and aggregate suppression statistics",
      "View permitted audit log entries for compliance verification",
      "PII masked by default; no upload, edit, configuration, or approval rights",
    ],
  },
  {
    role: "CAMPAIGN_CREATOR",
    slug: "campaigns",
    title: "Campaign Management",
    subtitle: "Create and maintain marketing offers used by partner file runs",
    accentColor: "#C0E1D2",
    badgeBg: "#E5EEE4",
    demoEmail: "campaign@marketflow.local",
    permissions: [
      "Create and update campaign offers",
      "Configure product, quantity, control-group, and drop-date settings",
      "Create and update campaign offers used by received files",
      "Review campaign configuration history",
    ],
  },
];
