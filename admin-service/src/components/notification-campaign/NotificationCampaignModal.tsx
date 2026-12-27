import React, { useState } from "react";
import { Bell, Calendar, MessageSquare, Radio, Sparkles, X } from "lucide-react";
import { useI18n } from "../../lib/i18n";

import {
  createNotificationCampaignJob,
  type NotificationCampaignJob,
  type NotificationCampaignJobType,
} from "../../lib/notificationCampaignApi";

const LEAGUES = [
  "bronze", "silver", "gold", "platinum", "sapphire", "ruby", "amethyst", "master",
] as const;
const CEFR_LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"] as const;

type Props = {
  onClose: () => void;
  onJobCreated: (job: NotificationCampaignJob) => void;
};

type Tab = NotificationCampaignJobType;

const TAB_INFO: Record<Tab, { label: string; icon: React.ReactNode; description: string }> = {
  targeted_push: {
    label: "Targeted Push",
    icon: <Bell className="w-4 h-4" />,
    description: "Send an FCM push notification to a filtered user segment.",
  },
  in_app_broadcast: {
    label: "In-App Broadcast",
    icon: <MessageSquare className="w-4 h-4" />,
    description: "Create persisted in-app notifications visible in the notification feed.",
  },
  scheduled_push: {
    label: "Scheduled Push",
    icon: <Calendar className="w-4 h-4" />,
    description: "Schedule a push notification to be sent at a specific date and time.",
  },
};

export function NotificationCampaignModal({ onClose, onJobCreated }: Props) {
  const [activeTab, setActiveTab] = useState<Tab>("targeted_push");
  const { t: i18n } = useI18n();
  const nc = i18n.notificationCampaigns;
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Content
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [notifType, setNotifType] = useState("campaign");
  const [deepLink, setDeepLink] = useState("");
  const [useAiCopy, setUseAiCopy] = useState(false);

  // Audience
  const [audienceType, setAudienceType] = useState<"all" | "segment">("all");
  const [selectedLeagues, setSelectedLeagues] = useState<string[]>([]);
  const [selectedCefr, setSelectedCefr] = useState<string[]>([]);
  const [minStreak, setMinStreak] = useState("");
  const [inactiveDays, setInactiveDays] = useState("");

  // Scheduled push
  const [sendAt, setSendAt] = useState("");

  function toggleLeague(l: string) {
    setSelectedLeagues((prev) =>
      prev.includes(l) ? prev.filter((x) => x !== l) : [...prev, l]
    );
  }

  function toggleCefr(l: string) {
    setSelectedCefr((prev) =>
      prev.includes(l) ? prev.filter((x) => x !== l) : [...prev, l]
    );
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !body.trim()) {
      setError("Title and body are required.");
      return;
    }

    // An in-app broadcast needs no device token; requiring one drops users who have none.
    if (activeTab === "scheduled_push" && (!sendAt || Number.isNaN(new Date(sendAt).getTime()))) {
      setError(nc.scheduleRequired);
      return;
    }

    const audienceFilters: Record<string, unknown> = { has_fcm_token: activeTab !== "in_app_broadcast" };
    if (audienceType === "segment") {
      if (selectedLeagues.length) audienceFilters.leagues = selectedLeagues;
      if (selectedCefr.length) audienceFilters.cefr_levels = selectedCefr;
      if (minStreak) audienceFilters.min_streak = parseInt(minStreak, 10);
      if (inactiveDays) audienceFilters.inactive_days = parseInt(inactiveDays, 10);
    }

    const config: Record<string, unknown> = {
      audience: { type: audienceType, filters: audienceFilters },
      content: {
        title: title.trim(),
        body: body.trim(),
        notification_type: notifType,
        deep_link: deepLink.trim() || null,
        use_ai_copy: useAiCopy,
      },
    };

    if (activeTab === "scheduled_push" && sendAt) {
      config.send_at = new Date(sendAt).toISOString();
    }

    setSubmitting(true);
    setError(null);
    try {
      const job = await createNotificationCampaignJob({
        job_type: activeTab,
        config,
      });
      onJobCreated(job);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create job");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-xs z-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-3xl shadow-2xl border border-slate-200/80 w-full max-w-2xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-100">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-2xl bg-orange-50 text-orange-600 flex items-center justify-center">
              <Radio className="w-5 h-5" />
            </div>
            <h2 className="font-semibold text-slate-900">{nc.modalTitle}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="inline-flex items-center justify-center w-8 h-8 rounded-full text-slate-400 hover:text-slate-600 hover:bg-slate-100 border-0 bg-transparent transition-colors shrink-0 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex items-center bg-slate-100 p-1 rounded-full mx-6 mt-4 gap-1">
          {(Object.keys(TAB_INFO) as Tab[]).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setActiveTab(tab)}
              className={`flex-1 flex items-center justify-center gap-1.5 px-3 py-2 text-sm font-medium rounded-full border-0 transition-colors cursor-pointer whitespace-nowrap ${
                activeTab === tab
                  ? "bg-orange-600 text-white shadow-sm"
                  : "bg-transparent text-slate-600 hover:text-slate-900"
              }`}
            >
              {TAB_INFO[tab].icon}
              {TAB_INFO[tab].label}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="px-6 py-5 space-y-5">
          <p className="text-sm text-slate-500">{TAB_INFO[activeTab].description}</p>

          <div className="space-y-4 border border-slate-200 bg-slate-50/40 rounded-2xl p-4">
            <h3 className="text-sm font-semibold text-slate-700">{nc.contentSection}</h3>

            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">
                {nc.fieldTitle} <span className="text-red-500">*</span>
              </label>
              <input
                className="input-field"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={100}
                placeholder={nc.titlePlaceholder}
              />
              <p className="text-xs text-slate-400 mt-0.5">{title.length}/100</p>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">
                {nc.fieldBody} <span className="text-red-500">*</span>
              </label>
              <textarea
                className="input-field min-h-[80px] resize-none"
                value={body}
                onChange={(e) => setBody(e.target.value)}
                maxLength={300}
                placeholder={nc.bodyPlaceholder}
              />
              <p className="text-xs text-slate-400 mt-0.5">{body.length}/300</p>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">{nc.fieldType}</label>
                <input
                  className="input-field"
                  value={notifType}
                  onChange={(e) => setNotifType(e.target.value)}
                  placeholder="campaign"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">{nc.deepLink}</label>
                <input
                  className="input-field"
                  value={deepLink}
                  onChange={(e) => setDeepLink(e.target.value)}
                  placeholder="/vocabulary"
                />
              </div>
            </div>

            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={useAiCopy}
                onChange={(e) => setUseAiCopy(e.target.checked)}
                className="w-4 h-4 rounded text-orange-600"
              />
              <span className="text-sm text-slate-700 flex items-center gap-1">
                <Sparkles className="w-3.5 h-3.5 text-orange-600" />
                {nc.aiCopy}
              </span>
            </label>
          </div>

          <div className="space-y-3 border border-slate-200 bg-slate-50/40 rounded-2xl p-4">
            <h3 className="text-sm font-semibold text-slate-700">{nc.audience}</h3>

            <div className="flex gap-3">
              {(["all", "segment"] as const).map((t) => (
                <label key={t} className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="radio"
                    checked={audienceType === t}
                    onChange={() => setAudienceType(t)}
                    className="w-4 h-4 text-orange-600"
                  />
                  <span className="text-sm text-slate-700">
                    {t === "all" ? nc.audienceAll : nc.audienceSegment}
                  </span>
                </label>
              ))}
            </div>

            {audienceType === "segment" && (
              <div className="space-y-3 pt-2">
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1.5">League</label>
                  <div className="flex flex-wrap gap-1.5">
                    {LEAGUES.map((l) => (
                      <button
                        key={l}
                        type="button"
                        onClick={() => toggleLeague(l)}
                        className={`px-3 py-1 text-xs rounded-full border font-medium transition-colors cursor-pointer ${
                          selectedLeagues.includes(l)
                            ? "bg-orange-600 text-white border-orange-600"
                            : "bg-white border-slate-200 text-slate-600 hover:border-orange-400"
                        }`}
                      >
                        {l}
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1.5">CEFR Level</label>
                  <div className="flex gap-1.5 flex-wrap">
                    {CEFR_LEVELS.map((l) => (
                      <button
                        key={l}
                        type="button"
                        onClick={() => toggleCefr(l)}
                        className={`px-3 py-1 text-xs rounded-full border font-medium transition-colors cursor-pointer ${
                          selectedCefr.includes(l)
                            ? "bg-orange-600 text-white border-orange-600"
                            : "bg-white border-slate-200 text-slate-600 hover:border-orange-400"
                        }`}
                      >
                        {l}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">{nc.minStreak}</label>
                    <input
                      type="number"
                      className="input-field"
                      value={minStreak}
                      onChange={(e) => setMinStreak(e.target.value)}
                      min={0}
                      placeholder={nc.optional}
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">{nc.inactiveDays}</label>
                    <input
                      type="number"
                      className="input-field"
                      value={inactiveDays}
                      onChange={(e) => setInactiveDays(e.target.value)}
                      min={1}
                      placeholder={nc.optional}
                    />
                  </div>
                </div>
              </div>
            )}
          </div>

          {activeTab === "scheduled_push" && (
            <div className="space-y-1 border border-slate-200 bg-slate-50/40 rounded-2xl p-4">
              <h3 className="text-sm font-semibold text-slate-700">{nc.schedule}</h3>
              <label className="block text-xs font-medium text-slate-600 mb-1">{nc.sendAt}</label>
              <input
                type="datetime-local"
                className="input-field"
                value={sendAt}
                onChange={(e) => setSendAt(e.target.value)}
              />
              <p className="form-hint" role="note">{nc.manualSendNote}</p>
            </div>
          )}

          {error && (
            <p className="text-sm text-red-600 bg-red-50 rounded-2xl px-3.5 py-2.5">{error}</p>
          )}

          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="ghost-button rounded-full" style={{ borderRadius: 9999 }}>
              {i18n.common.cancel}
            </button>
            <button type="submit" disabled={submitting} className="primary-button rounded-full" style={{ borderRadius: 9999 }}>
              {submitting ? nc.creating : nc.createJob}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
