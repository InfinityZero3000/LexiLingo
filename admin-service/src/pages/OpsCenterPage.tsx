import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellOff, CheckCircle2, RotateCcw } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { SectionHeader } from "../components/SectionHeader";
import { StatCard } from "../components/StatCard";
import { StatusPill } from "../components/StatusPill";
import { DataTable, Column } from "../components/DataTable";
import { EmptyState } from "../components/EmptyState";
import { TableSkeleton } from "../components/Skeleton";
import { useAuth } from "../components/AuthProvider";
import { useConfirm } from "../components/ConfirmDialog";
import { BentoTooltip } from "../components/dashboard/BentoChartPrimitives";
import { ProductiveGradingPanel } from "../components/ops/ProductiveGradingPanel";
import {
  getBackupOverview,
  getCeleryOverview,
  getContentAgentOverview,
  getErrorGroups,
  getIntegrationHealth,
  getProductEventOverview,
  getQuotaUsage,
  getVideoPool,
  saveVideoPool,
  PoolChannel,
  getReminderOverview,
  getSchemaDrift,
  resetQuota,
  setErrorGroupState,
  ErrorGroup,
  ErrorKind,
  ErrorState,
  IntegrationResult,
  QuotaUsage,
  SchemaDriftIssue,
  ScheduledTask,
} from "../lib/opsApi";
import { useI18n } from "../lib/i18n";

type Tone = "success" | "warning" | "info" | "danger" | "neutral";

const INTEGRATION_TONE: Record<string, Tone> = { ok: "success", dead: "danger", unreachable: "danger", not_configured: "neutral" };
const QUOTA_TONE: Record<string, Tone> = { normal: "success", warning: "warning", critical: "danger", blocked: "danger" };
const STATUS_COLORS: Record<string, string> = {
  sent: "var(--success)",
  dry_run: "#FF8A3D",
  skipped: "#FDBA74",
  failed: "var(--danger)",
};

const TASK_TONE: Record<string, Tone> = { ok: "success", stale: "warning", failed: "danger", never: "neutral" };
const BACKUP_TONE: Record<string, Tone> = { ok: "success", stale: "warning", failed: "danger", never: "neutral", unavailable: "neutral" };

const formatAge = (seconds: number | null | undefined) => {
  if (seconds == null) return "—";
  if (seconds < 3600) return `${Math.max(Math.round(seconds / 60), 0)} min`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)} h`;
  return `${Math.round(seconds / 86400)} d`;
};
const formatMb = (bytes?: number) => (bytes == null ? "—" : `${(bytes / 1048576).toFixed(1)} MB`);

const messageOf = (err: unknown, fallback: string) => (err instanceof Error && err.message ? err.message : fallback);

const Section = ({ title, description, action, children }: {
  title: string; description?: string; action?: React.ReactNode; children: ReactNode;
}) => (
  <section className="panel stack" aria-label={title}>
    <div className="cluster cluster--between">
      <div>
        <h2>{title}</h2>
        {description && <p className="text-muted">{description}</p>}
      </div>
      {action}
    </div>
    {children}
  </section>
);

const ERROR_STATE_TONE: Record<ErrorState, Tone> = { open: "danger", resolved: "success", muted: "neutral" };
const ERROR_SERVICES = ["backend", "ai-service", "worker"];

const ActionIcon = ({ label, onClick, disabled, children }: { label: string; onClick: () => void; disabled?: boolean; children: React.ReactNode }) => (
  <button type="button" className="icon-button" title={label} aria-label={label} onClick={onClick} disabled={disabled}>
    {children}
  </button>
);

const CopyId = ({ value }: { value: string }) => {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const copy = () => {
    void navigator.clipboard?.writeText(value).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };
  return (
    <button type="button" className="ghost-button small mono" onClick={copy} title={t.ops.errCopy} aria-label={`${t.ops.errCopy} ${value}`}>
      {copied ? t.ops.errCopied : value.slice(0, 8)}
    </button>
  );
};

const ErrorsSection = () => {
  const { t } = useI18n();
  const { role } = useAuth();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const [hours, setHours] = useState(24);
  const [service, setService] = useState("");
  const [state, setState] = useState<ErrorState | "all">("open");
  const [kind, setKind] = useState<ErrorKind>("error");
  const [actionError, setActionError] = useState<string | null>(null);
  const canAct = role === "super_admin";

  const groups = useQuery({
    queryKey: ["ops-errors", hours, service, state, kind],
    queryFn: () => getErrorGroups({ hours, service: service || undefined, state, kind }),
    refetchInterval: 60_000,
  });

  const change = useMutation({
    mutationFn: ({ fingerprint, next }: { fingerprint: string; next: ErrorState }) => setErrorGroupState(fingerprint, next),
    onMutate: () => setActionError(null),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ops-errors"] }),
    onError: (err) => setActionError(messageOf(err, t.ops.errActionFailed)),
  });

  const ago = (iso: string) => {
    const minutes = Math.max(Math.round((Date.now() - new Date(iso).getTime()) / 60_000), 0);
    if (minutes < 1) return t.ops.errAgoNow;
    if (minutes < 60) return t.ops.errAgoMinutes.replace("{n}", String(minutes));
    if (minutes < 2880) return t.ops.errAgoHours.replace("{n}", String(Math.round(minutes / 60)));
    return t.ops.errAgoDays.replace("{n}", String(Math.round(minutes / 1440)));
  };

  const act = async (g: ErrorGroup, next: ErrorState, label: string) => {
    const ok = await confirm({
      title: label,
      message: t.ops.errActionMessage.replace("{action}", label).replace("{route}", `${g.method} ${g.route}`),
      confirmLabel: label,
    });
    if (ok) change.mutate({ fingerprint: g.fingerprint, next });
  };

  const columns: Column<ErrorGroup>[] = [
    { header: t.ops.errService, nowrap: true, render: (g) => <strong>{g.service}</strong> },
    { header: t.ops.errRequest, nowrap: true, render: (g) => <span className="mono text-small">{g.method} {g.route}</span> },
    {
      header: t.ops.errStatus,
      nowrap: true,
      render: (g) => (g.status_code == null ? "—" : <StatusPill tone={g.status_code >= 500 ? "danger" : "warning"} label={String(g.status_code)} />),
    },
    {
      header: t.ops.errType,
      nowrap: true,
      render: (g) => (
        <div className="stack" style={{ gap: 2 }}>
          <span className="mono text-small">{g.error_type ?? "—"}</span>
          {g.location && <span className="mono text-small text-muted">{g.location}</span>}
        </div>
      ),
    },
    {
      header: t.ops.errCount,
      nowrap: true,
      align: "right",
      sortValue: (g) => g.count_window,
      render: (g) => `${g.count_window.toLocaleString()} / ${g.total_count.toLocaleString()}`,
    },
    { header: t.ops.errLastSeen, nowrap: true, sortValue: (g) => g.last_seen, render: (g) => <span title={new Date(g.last_seen).toLocaleString()}>{ago(g.last_seen)}</span> },
    {
      header: t.ops.errState,
      nowrap: true,
      render: (g) => (
        <div className="cluster">
          <StatusPill tone={ERROR_STATE_TONE[g.state]} label={t.ops.errorsStates[g.state]} />
          {g.regressed && <StatusPill tone="danger" label={t.ops.errRegressed} />}
        </div>
      ),
    },
    {
      header: t.ops.errMessage,
      fill: true,
      render: (g) =>
        g.sample_message ? (
          <span className="text-small" title={g.sample_message}>
            {g.sample_message}
          </span>
        ) : "—",
    },
    { header: t.ops.errRequestId, nowrap: true, render: (g) => (g.sample_request_id ? <CopyId value={g.sample_request_id} /> : "—") },
    ...(canAct
      ? [{
          header: t.common.actions,
          nowrap: true,
          render: (g: ErrorGroup) => (
            <div className="table-actions">
              {g.state === "open" ? (
                <>
                  <ActionIcon label={t.ops.errActions.resolve} onClick={() => act(g, "resolved", t.ops.errActions.resolve)} disabled={change.isPending}><CheckCircle2 size={16} /></ActionIcon>
                  <ActionIcon label={t.ops.errActions.mute} onClick={() => act(g, "muted", t.ops.errActions.mute)} disabled={change.isPending}><BellOff size={16} /></ActionIcon>
                </>
              ) : (
                <ActionIcon label={t.ops.errActions.reopen} onClick={() => act(g, "open", t.ops.errActions.reopen)} disabled={change.isPending}><RotateCcw size={16} /></ActionIcon>
              )}
            </div>
          ),
        }]
      : []),
  ];

  return (
    <Section
      title={t.ops.errorsTitle}
      description={t.ops.errorsHint}
      action={
        <div className="cluster">
          <label className="filter-date">
            <span>{t.ops.errorsFilterHours}</span>
            <select className="filter-select" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
              {[1, 24, 168].map((h) => <option key={h} value={h}>{t.ops.errorsHours[String(h) as "1" | "24" | "168"]}</option>)}
            </select>
          </label>
          <label className="filter-date">
            <span>{t.ops.errorsFilterService}</span>
            <select className="filter-select" value={service} onChange={(e) => setService(e.target.value)}>
              <option value="">{t.ops.errorsServiceAll}</option>
              {ERROR_SERVICES.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
          </label>
          <label className="filter-date">
            <span>{t.ops.errorsFilterState}</span>
            <select className="filter-select" value={state} onChange={(e) => setState(e.target.value as ErrorState | "all")}>
              {(["open", "resolved", "muted", "all"] as const).map((x) => <option key={x} value={x}>{t.ops.errorsStates[x]}</option>)}
            </select>
          </label>
          <label className="filter-date">
            <span>{t.ops.errorsFilterKind}</span>
            <select className="filter-select" value={kind} onChange={(e) => setKind(e.target.value as ErrorKind)}>
              {(["error", "client"] as const).map((x) => <option key={x} value={x}>{t.ops.errorsKinds[x]}</option>)}
            </select>
          </label>
        </div>
      }
    >
      {actionError && <div className="form-error" role="alert">{actionError}</div>}
      {groups.error && <div className="form-error" role="alert">{messageOf(groups.error, t.ops.loadFailed)}</div>}
      {groups.isLoading ? <TableSkeleton rows={4} cols={6} /> : (groups.data?.groups.length ?? 0) === 0 ? (
        !groups.error && <EmptyState title={t.ops.errEmpty} description={t.ops.errEmptyHint} />
      ) : (
        <DataTable columns={columns} rows={groups.data!.groups} rowKey={(g) => g.fingerprint} />
      )}
    </Section>
  );
};

export const OpsCenterPage = () => {
  const { t } = useI18n();
  const { role } = useAuth();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const [days, setDays] = useState(14);

  // Probes make real outbound calls, so they run only on request.
  const integrations = useQuery({ queryKey: ["ops-integrations"], queryFn: getIntegrationHealth, enabled: false });
  const pool = useQuery({ queryKey: ["ops-video-pool"], queryFn: getVideoPool, refetchInterval: 60_000 });
  const [draft, setDraft] = useState<string | null>(null);
  const ids = draft?.split(/\s+/).filter(Boolean) ?? [];
  const valid = ids.length > 0 && ids.length <= 50 && new Set(ids).size === ids.length &&
    ids.every((id) => /^UC[\w-]{22}$/.test(id));
  const saveSources = useMutation({
    mutationFn: (values: string[]) => saveVideoPool(values),
    onSuccess: () => {
      setDraft(null);
      return queryClient.invalidateQueries({ queryKey: ["ops-video-pool"] });
    },
  });
  const channelColumns: Column<PoolChannel>[] = [
    { header: t.ops.poolSource, render: (c) => <a href={`https://www.youtube.com/channel/${c.id}`} target="_blank" rel="noreferrer">{c.name}</a> },
    { header: t.ops.poolCount, render: (c) => c.count },
    { header: t.ops.poolSync, render: (c) => c.synced_at ? new Date(c.synced_at).toLocaleString() : "—" },
  ];
  const quotas = useQuery({ queryKey: ["ops-quotas"], queryFn: getQuotaUsage });
  const reminders = useQuery({ queryKey: ["ops-reminders", days], queryFn: () => getReminderOverview(days) });
  const events = useQuery({ queryKey: ["ops-events", days], queryFn: () => getProductEventOverview(days) });
  const agent = useQuery({ queryKey: ["ops-content-agent"], queryFn: getContentAgentOverview });
  const celery = useQuery({ queryKey: ["ops-celery"], queryFn: getCeleryOverview, refetchInterval: 30_000 });
  const drift = useQuery({ queryKey: ["ops-schema-drift"], queryFn: getSchemaDrift });
  const backups = useQuery({ queryKey: ["ops-backups"], queryFn: getBackupOverview, refetchInterval: 60_000 });

  const [resetError, setResetError] = useState<string | null>(null);
  const reset = useMutation({
    mutationFn: (api: string) => resetQuota(api), // react-query would pass its own context as a 2nd argument
    onMutate: () => setResetError(null),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ops-quotas"] }),
    onError: (err) => setResetError(messageOf(err, t.ops.resetFailed)),
  });

  const askReset = async (api: string) => {
    const ok = await confirm({
      title: t.ops.resetTitle,
      message: t.ops.resetMessage.replace("{api}", api),
      confirmLabel: t.ops.reset,
      danger: true,
    });
    if (ok) reset.mutate(api);
  };

  const taskColumns: Column<ScheduledTask>[] = [
    { header: t.ops.taskName, render: (x) => <strong>{x.name}</strong> },
    { header: t.ops.schedule, render: (x) => <span className="text-small">{x.schedule}</span> },
    { header: t.ops.state, render: (x) => <StatusPill tone={TASK_TONE[x.status]} label={t.ops.taskStates[x.status]} /> },
    { header: t.ops.lastRun, render: (x) => (x.last_run_at ? new Date(x.last_run_at).toLocaleString() : "—") },
    { header: t.ops.detail, render: (x) => (x.error ? <span className="text-danger text-small">{x.error}</span> : x.runtime != null ? `${x.runtime}s` : "—") },
  ];

  const integrationColumns: Column<IntegrationResult>[] = [
    { header: t.ops.integration, render: (r) => <strong>{r.integration}</strong> },
    { header: t.ops.feature, render: (r) => r.feature },
    { header: t.ops.state, render: (r) => <StatusPill tone={INTEGRATION_TONE[r.state] ?? "neutral"} label={t.ops.integrationStates[r.state] ?? r.state} /> },
    { header: t.ops.detail, render: (r) => r.detail || <span className="mono text-small">{r.env_var}</span> },
  ];

  const quotaColumns: Column<QuotaUsage>[] = [
    { header: t.ops.api, render: (q) => <strong>{q.api}</strong> },
    {
      header: t.ops.usage,
      render: (q) => (
        <div className="quota">
          <div className="quota__bar" role="progressbar" aria-valuenow={Math.round(q.usage_percent)} aria-valuemin={0} aria-valuemax={100} aria-label={q.api}>
            <div className={`quota__fill quota__fill--${q.status}`} style={{ width: `${Math.min(q.usage_percent, 100)}%` }} />
          </div>
          <span className="text-small">{q.used.toLocaleString()} / {q.budget.toLocaleString()} ({q.usage_percent}%)</span>
        </div>
      ),
    },
    { header: t.ops.resetAfter, render: (q) => q.resets_in },
    { header: t.ops.state, render: (q) => <StatusPill tone={QUOTA_TONE[q.status] ?? "neutral"} label={t.ops.quotaStates[q.status] ?? q.status} /> },
    ...(role === "super_admin"
      ? [{
          header: t.common.actions,
          render: (q: QuotaUsage) => (
            <button className="ghost-button small danger" onClick={() => askReset(q.api)} disabled={reset.isPending}>
              {t.ops.reset}
            </button>
          ),
        }]
      : []),
  ];

  const driftColumns: Column<SchemaDriftIssue>[] = [
    { header: t.ops.schemaDriftKind, render: (x) => <StatusPill tone="danger" label={t.ops.schemaDriftKinds[x.kind] ?? x.kind} /> },
    { header: t.ops.schemaDriftTable, render: (x) => <span className="mono text-small">{x.table ?? "—"}</span> },
    { header: t.ops.detail, render: (x) => <span className="mono text-small">{x.detail}</span> },
  ];

  const r = reminders.data;
  const totals = r?.totals ?? {};

  return (
    <div className="stack">
      <SectionHeader
        title={t.ops.title}
        description={t.ops.description}
        action={
          <label className="filter-date">
            <span>{t.ops.window}</span>
            <select className="filter-select" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {[7, 14, 30].map((d) => <option key={d} value={d}>{d} {t.ops.days}</option>)}
            </select>
          </label>
        }
      />

      <ErrorsSection />

      <Section
        title={t.ops.integrationsTitle}
        description={t.ops.integrationsHint}
        action={
          <button className="primary-button" onClick={() => integrations.refetch()} disabled={integrations.isFetching}>
            {integrations.isFetching ? t.ops.checking : t.ops.checkNow}
          </button>
        }
      >
        {integrations.error && <div className="form-error" role="alert">{messageOf(integrations.error, t.ops.loadFailed)}</div>}
        {integrations.data ? (
          <>
            <StatusPill
              tone={integrations.data.healthy ? "success" : "danger"}
              label={integrations.data.healthy ? t.ops.allHealthy : t.ops.brokenCount.replace("{n}", String(integrations.data.broken))}
            />
            <DataTable columns={integrationColumns} rows={integrations.data.integrations} rowKey={(x) => x.integration} />
          </>
        ) : (
          !integrations.error && <p className="text-muted">{t.ops.notChecked}</p>
        )}
      </Section>

      <Section title={t.ops.quotasTitle} description={t.ops.quotasHint}>
        {resetError && <div className="form-error" role="alert">{resetError}</div>}
        {quotas.error && <div className="form-error" role="alert">{messageOf(quotas.error, t.ops.loadFailed)}</div>}
        {quotas.isLoading ? <TableSkeleton rows={4} cols={4} /> : (
          <DataTable columns={quotaColumns} rows={quotas.data?.apis ?? []} rowKey={(q) => q.api} />
        )}
      </Section>

      <Section title={t.ops.pool} description={t.ops.poolHint}>
        {pool.error && <div role="alert" className="form-error">{messageOf(pool.error, t.ops.loadFailed)}</div>}
        {pool.isLoading && <TableSkeleton rows={3} cols={3} />}
        {pool.data && <>
          <p>{t.ops.poolCount} <strong>{pool.data.videos}</strong> · {t.ops.poolCaption} <strong>{pool.data.captioned}</strong></p>
          <p>{t.ops.poolEvents} <strong>{pool.data.events.youtube_feed_loaded ?? 0} / {pool.data.events.youtube_feed_opened ?? 0} / {pool.data.events.youtube_feed_watched ?? 0}</strong></p>
          <DataTable columns={channelColumns} rows={pool.data.channels} rowKey={(row) => row.id} />
          {role === "super_admin" && (draft === null
            ? <button className="ghost-button" onClick={() => {
                saveSources.reset();
                setDraft(pool.data.channels.map(c => c.id).join("\n"));
              }}>{t.common.edit} · {t.ops.poolSource}</button>
            : <div className="stack">
                <label htmlFor="channel-ids">{t.ops.poolIds}</label>
                <textarea id="channel-ids" rows={7} className="mono" disabled={saveSources.isPending} value={draft} onChange={e => setDraft(e.target.value)} />
                {!valid && <div role="alert" className="form-error">{t.ops.poolInvalid}</div>}
                <div>
                  <button className="primary-button" disabled={!valid || saveSources.isPending} onClick={() => saveSources.mutate(ids)}>{t.common.save}</button>
                  <button className="ghost-button" disabled={saveSources.isPending} onClick={() => setDraft(null)}>{t.common.cancel}</button>
                </div>
              </div>)}
          {saveSources.error && <div role="alert" className="form-error">{messageOf(saveSources.error, t.ops.loadFailed)}</div>}
          {saveSources.data && <p role="status">{saveSources.data.queued ? t.ops.poolQueued : t.ops.poolDeferred}</p>}
        </>}
      </Section>

      <Section
        title={t.ops.remindersTitle}
        description={t.ops.remindersHint}
        action={
          r && (
            <div className="cluster">
              <StatusPill tone={r.enabled ? "success" : "neutral"} label={r.enabled ? t.ops.remindersOn : t.ops.remindersOff} />
              {r.enabled && r.dry_run && <StatusPill tone="warning" label={t.ops.dryRun} />}
            </div>
          )
        }
      >
        {reminders.error && <div className="form-error" role="alert">{messageOf(reminders.error, t.ops.loadFailed)}</div>}
        <div className="card-grid">
          {["sent", "dry_run", "skipped", "failed"].map((status) => (
            <StatCard key={status} label={t.ops.reminderStatus[status] ?? status} value={String(totals[status] ?? 0)} loading={reminders.isLoading} accent={status === "failed" ? "berry" : status === "sent" ? "teal" : "ink"} />
          ))}
        </div>
        {r && r.by_day.length > 0 ? (
          <div className="chart-container">
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={r.by_day} margin={{ top: 5, right: 20, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="4 4" vertical={false} stroke="var(--line)" />
                <XAxis dataKey="date" tick={{ fontSize: 12, fill: "var(--muted)" }} axisLine={false} tickLine={false} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "var(--muted)" }} axisLine={false} tickLine={false} />
                <Tooltip content={<BentoTooltip dark={false} />} cursor={{ fill: "rgba(148, 163, 184, 0.1)" }} />
                <Legend />
                {Object.keys(STATUS_COLORS).map((status) => (
                  <Bar
                    key={status}
                    dataKey={status}
                    stackId="a"
                    fill={STATUS_COLORS[status]}
                    radius={[6, 6, 6, 6]}
                    name={t.ops.reminderStatus[status] ?? status}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
        ) : (
          !reminders.isLoading && <EmptyState title={t.ops.noReminders} description={t.ops.noRemindersHint} />
        )}
      </Section>

      <Section title={t.ops.eventsTitle} description={`${(events.data?.total ?? 0).toLocaleString()} ${t.ops.eventsTotal}`}>
        {events.error && <div className="form-error" role="alert">{messageOf(events.error, t.ops.loadFailed)}</div>}
        {events.isLoading ? <TableSkeleton rows={5} cols={3} /> : (events.data?.events.length ?? 0) === 0 ? (
          <EmptyState title={t.ops.noEvents} />
        ) : (
          <DataTable
            columns={[
              { header: t.ops.eventName, render: (e) => <span className="mono">{e.event_name}</span> },
              { header: t.ops.count, align: "right", render: (e) => e.count.toLocaleString(), sortValue: (e) => e.count },
              { header: t.ops.lastSeen, render: (e) => (e.last_at ? new Date(e.last_at).toLocaleString() : "—") },
            ]}
            rows={events.data!.events}
            rowKey={(e) => e.event_name}
          />
        )}
      </Section>

      <Section title={t.ops.celeryTitle} description={t.ops.celeryHint}>
        {celery.error && <div className="form-error" role="alert">{messageOf(celery.error, t.ops.loadFailed)}</div>}
        {celery.data && (
          <>
            <div className="cluster">
              <StatusPill
                tone={celery.data.worker.online ? "success" : "danger"}
                label={`${t.ops.worker}: ${celery.data.worker.online ? t.ops.online : celery.data.worker.reachable ? t.ops.noWorker : t.ops.unknown}`}
              />
              <StatusPill tone={celery.data.beat_alive ? "success" : "danger"} label={`${t.ops.beat}: ${celery.data.beat_alive ? t.ops.online : t.ops.noBeat}`} />
              <StatusPill
                tone={celery.data.reminders_enabled ? "success" : "neutral"}
                label={`${t.ops.remindersFlag}: ${celery.data.reminders_enabled ? t.common.enabled : t.common.disabled}`}
              />
              {celery.data.queue_depth != null && <StatusPill tone={celery.data.queue_depth > 100 ? "warning" : "neutral"} label={`${t.ops.queueDepth}: ${celery.data.queue_depth}`} />}
            </div>
            <DataTable columns={taskColumns} rows={celery.data.tasks} rowKey={(x) => x.name} />
          </>
        )}
      </Section>

      <ProductiveGradingPanel />

      <Section title={t.ops.backupTitle} description={t.ops.backupHint}>
        {backups.error && <div className="form-error" role="alert">{messageOf(backups.error, t.ops.loadFailed)}</div>}
        {backups.data && (
          <>
            <div className="cluster">
              <StatusPill tone={BACKUP_TONE[backups.data.state]} label={`${t.ops.backupLatest}: ${t.ops.backupStates[backups.data.state]}`} />
              <StatusPill tone={BACKUP_TONE[backups.data.verify.state]} label={`${t.ops.backupVerify}: ${t.ops.backupStates[backups.data.verify.state]}`} />
              {backups.data.backup && (
                <StatusPill tone={backups.data.backup.offsite ? "success" : "warning"} label={backups.data.backup.offsite ? t.ops.offsiteYes : t.ops.offsiteNo} />
              )}
            </div>
            {backups.data.state === "unavailable" && <p className="text-muted">{t.ops.backupUnavailable}</p>}
            {backups.data.failure_marker_at && (
              <div className="form-error" role="alert">{t.ops.backupFailureMarker.replace("{at}", new Date(backups.data.failure_marker_at).toLocaleString())}</div>
            )}
            {backups.data.backup && (
              <table className="kv-table">
                <tbody>
                  <tr><td className="kv-label">{t.ops.backupAge}</td><td className="kv-value">{formatAge(backups.data.backup.age_seconds)}</td></tr>
                  <tr><td className="kv-label">PostgreSQL</td><td className="kv-value">{formatMb(backups.data.backup.postgres_bytes)}</td></tr>
                  <tr><td className="kv-label">MongoDB</td><td className="kv-value">{formatMb(backups.data.backup.mongo_bytes)}</td></tr>
                  <tr><td className="kv-label">{t.ops.backupSets}</td><td className="kv-value">{backups.data.backup.sets_kept ?? "—"}</td></tr>
                  {backups.data.backup.error && <tr><td className="kv-label">{t.ops.detail}</td><td className="kv-value text-danger">{backups.data.backup.error}</td></tr>}
                  {backups.data.verify.at && <tr><td className="kv-label">{t.ops.backupVerify}</td><td className="kv-value">{formatAge(backups.data.verify.age_seconds)}</td></tr>}
                </tbody>
              </table>
            )}
          </>
        )}
      </Section>

      <Section title={t.ops.schemaDriftTitle} description={t.ops.schemaDriftHint}>
        {drift.error && <div className="form-error" role="alert">{messageOf(drift.error, t.ops.loadFailed)}</div>}
        {drift.data && (
          <>
            <StatusPill
              tone={drift.data.ok ? "success" : "danger"}
              label={drift.data.ok ? t.ops.schemaDriftClean : t.ops.schemaDriftBroken.replace("{n}", String(drift.data.issue_count))}
            />
            {!drift.data.ok && <DataTable columns={driftColumns} rows={drift.data.issues} rowKey={(x) => `${x.kind}:${x.table}:${x.detail}`} />}
          </>
        )}
      </Section>

      <Section title={t.ops.agentTitle} description={t.ops.agentHint}>
        {agent.error && <div className="form-error" role="alert">{messageOf(agent.error, t.ops.loadFailed)}</div>}
        <div className="cluster">
          {Object.entries(agent.data?.by_status ?? {}).map(([status, count]) => (
            <StatusPill key={status} tone={status.includes("fail") ? "danger" : "neutral"} label={`${status}: ${count}`} />
          ))}
          {agent.data && Object.keys(agent.data.by_status).length === 0 && <span className="text-muted">{t.ops.noJobs}</span>}
        </div>
        {(agent.data?.recent_failures ?? []).map((f) => (
          <div key={f.id} className="form-error">
            <span className="mono text-small">{f.id.slice(0, 8)}</span> · {f.error}
          </div>
        ))}
      </Section>
    </div>
  );
};
