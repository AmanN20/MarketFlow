import type { APIRequestContext, APIResponse } from "@playwright/test";

export class MarketFlowApi {
  constructor(readonly request: APIRequestContext) {}

  validateWidget(payload: Record<string, unknown>): Promise<APIResponse> {
    return this.request.post("/api/v1/widget-registry/validate", { data: payload });
  }

  listPartners(): Promise<APIResponse> {
    return this.request.get("/api/v1/partners");
  }

  readPipeline(partnerId: number): Promise<APIResponse> {
    return this.request.get(`/api/v1/pipelines/${partnerId}`);
  }

  savePipelineDraft(partnerId: number, plan: Record<string, unknown>): Promise<APIResponse> {
    return this.request.post(`/api/v1/pipelines/${partnerId}/draft`, { data: plan });
  }

  customWidgets(): Promise<APIResponse> {
    return this.request.get("/api/v1/widget-registry");
  }

  createWidgetDraft(payload: Record<string, unknown>): Promise<APIResponse> {
    return this.request.post("/api/v1/widget-registry", { data: payload });
  }

  publishWidget(releaseId: number): Promise<APIResponse> {
    return this.request.post(`/api/v1/widget-registry/${releaseId}/publish`);
  }

  async attachWidgetToPipeline(partnerId: number, widget: { step: string; id: number; settings: Record<string, unknown> }) {
    const stateResponse = await this.readPipeline(partnerId);
    if (!stateResponse.ok()) throw new Error(`Pipeline read failed: ${await stateResponse.text()}`);
    const state = await stateResponse.json();
    const operations = state.stages.flatMap((stage: { operations: string[] }) => stage.operations);
    const insertionRank = operations.indexOf(widget.step);
    if (insertionRank < 0) throw new Error("Published custom widget is missing from its configured stage.");
    const steps = [...state.steps];
    if (!steps.includes(widget.step)) {
      const beforeStep = steps.findIndex((step: string) => operations.indexOf(step) > insertionRank);
      steps.splice(beforeStep < 0 ? steps.length : beforeStep, 0, widget.step);
    }
    const widgets = { ...state.widgets, [widget.step]: widget.id };
    const stage_settings = { ...state.stage_settings, [widget.step]: widget.settings };
    const saved = await this.savePipelineDraft(partnerId, {
      base_id: state.id,
      steps,
      member_action: state.member_action,
      skipped_steps: state.skipped_steps,
      stage_settings,
      widgets,
    });
    if (!saved.ok()) throw new Error(`Pipeline draft save failed (${saved.status()}): ${await saved.text()}`);
    return saved.json();
  }
}
