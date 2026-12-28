import { describe, expect, it } from "vitest";
import { canCancelNotificationCampaignJob, isNotificationCampaignJobActive, isNotificationCampaignJobMoving } from "./notificationCampaignApi";
import { canCancelRankingAgentJob, isRankingAgentJobActive } from "./rankingAgentApi";

describe("which jobs can be cancelled", () => {
  it("lets a preview waiting for review be cancelled, though it is not polled", () => {
    expect(canCancelNotificationCampaignJob("preview_ready")).toBe(true);
    expect(isNotificationCampaignJobActive("preview_ready")).toBe(false);
    expect(canCancelRankingAgentJob("preview_ready")).toBe(true);
    expect(isRankingAgentJobActive("preview_ready")).toBe(false);
  });

  it("lets a scheduled send be cancelled until it starts", () => {
    expect(canCancelNotificationCampaignJob("scheduled")).toBe(true);
    expect(isNotificationCampaignJobMoving("scheduled")).toBe(true);
    expect(isNotificationCampaignJobMoving("completed")).toBe(false);
  });

  it("keeps the rules for running and finished jobs", () => {
    expect(canCancelNotificationCampaignJob("generating")).toBe(true);
    expect(canCancelNotificationCampaignJob("sending")).toBe(false);
    expect(canCancelNotificationCampaignJob("completed")).toBe(false);
    expect(canCancelRankingAgentJob("calculating")).toBe(true);
    expect(canCancelRankingAgentJob("applying")).toBe(false);
    expect(canCancelRankingAgentJob("failed")).toBe(false);
  });
});
