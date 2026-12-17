import { useEffect, useMemo, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle, Plus, RefreshCw, RotateCcw, XCircle } from "lucide-react";
import { EmptyState } from "../components/EmptyState";
import { SectionHeader } from "../components/SectionHeader";
import { Skeleton } from "../components/Skeleton";
import { StatCard } from "../components/StatCard";
import { StatusPill } from "../components/StatusPill";
import { KgDirection } from "../components/kg-prerequisites/KgEdgeParts";
import { ProposeDialog } from "../components/kg-prerequisites/ProposeDialog";
import { ReviewDialog, type ReviewAction } from "../components/kg-prerequisites/ReviewDialog";
import { useI18n } from "../lib/i18n";
import { usePermissions } from "../lib/usePermissions";
import {
  getKgCoverage,
  listKgEdges,
  listKgFileEdges,
  type KgCoverageRow,
  type KgEdge,
  type KgEdgeStatus,
} from "../lib/kgPrerequisitesApi";
import { fmt, type ProposalDraft } from "../lib/kgPrerequisiteForm";

type Tab = "proposed" | "approved" | "closed" | "shipped";
const TABS: Tab[] = ["proposed", "approved", "closed", "shipped"];
const PAGE_SIZE = 100;

const statusTone = (status: KgEdge["status"]): "success" | "warning" | "info" | "danger" | "neutral" =>
  status === "approved" ? "success" : status === "proposed" ? "warning" : status === "rejected" ? "danger" : status === "file" ? "info" : "neutral";

const matches = (edge: KgEdge, q: string) => {
  const needle = q.trim().toLowerCase();
  if (!needle) return true;
  return [edge.prerequisite_id, edge.dependent_id, edge.prerequisite_title, edge.dependent_title]
    .some((v) => (v ?? "").toLowerCase().includes(needle));
};

const byRecent = (a: KgEdge, b: KgEdge) => (b.reviewed_at ?? b.created_at ?? "").localeCompare(a.reviewed_at ?? a.created_at ?? "");

const day = (value: string | null) => (value ? new Date(value).toLocaleDateString() : "");

const useDebounced = <T,>(value: T, ms: number): T => {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
};

const EdgeSkeleton = () => (
  <div className="kg-edge-list" aria-busy="true" aria-label="loading">
    {[0, 1, 2].map((i) => (
      <div key={i} className="kg-edge">
        <Skeleton width="30%" height={16} />
        <Skeleton height={84} />
        <Skeleton width="80%" height={14} />
      </div>
    ))}
  </div>
);

const EdgeCard = ({
  edge,
  canReview,
  onAction,
}: {
  edge: KgEdge;
  canReview: boolean;
  onAction: (action: ReviewAction, edge: KgEdge) => void;
}) => {
  const { t } = useI18n();
  const e = t.kgPrereq.edge;
  const actions: Array<{ action: ReviewAction; label: string; icon: React.ReactNode; danger?: boolean; primary?: boolean }> = [];
  if (canReview && edge.status === "proposed") {
    actions.push(
      { action: "approve", label: t.kgPrereq.actions.approve, icon: <CheckCircle size={16} aria-hidden="true" />, primary: true },
      { action: "reject", label: t.kgPrereq.actions.reject, icon: <XCircle size={16} aria-hidden="true" />, danger: true },
    );
  }
  if (canReview && edge.status === "approved") {
    actions.push({ action: "retire", label: t.kgPrereq.actions.retire, icon: <RotateCcw size={16} aria-hidden="true" />, danger: true });
  }
  const names = fmt(e.direction, {
    from: edge.prerequisite_title || edge.prerequisite_id,
    to: edge.dependent_title || edge.dependent_id,
  });

  return (
    <article className="kg-edge" aria-label={names}>
      <div className="kg-edge-head">
        <StatusPill tone={statusTone(edge.status)} label={t.kgPrereq.status[edge.status]} />
        <span className="table-sub">{day(edge.reviewed_at) || day(edge.created_at)}</span>
      </div>
      <KgDirection
        prerequisite={{ id: edge.prerequisite_id, title: edge.prerequisite_title, level: edge.prerequisite_level }}
        dependent={{ id: edge.dependent_id, title: edge.dependent_title, level: edge.dependent_level }}
      />
      {edge.status !== "file" && (
        <div>
          <div className="kg-node-role">{e.rationale}</div>
          <p className="kg-rationale">{edge.rationale || e.noRationale}</p>
        </div>
      )}
      {edge.review_note && (
        <div>
          <div className="kg-node-role">{e.reviewNote}</div>
          <p className="kg-rationale">{edge.review_note}</p>
        </div>
      )}
      <div className="kg-meta">
        {edge.proposed_by_name && <span>{fmt(e.proposedBy, { name: edge.proposed_by_name })}</span>}
        {edge.reviewed_by_name && <span>{fmt(e.reviewedBy, { name: edge.reviewed_by_name })}</span>}
      </div>
      {actions.length > 0 && (
        <div className="kg-actions">
          {actions.map((a) => (
            <button
              key={a.action}
              type="button"
              className={a.primary ? "primary-button" : a.danger ? "ghost-button danger" : "ghost-button"}
              aria-label={`${a.label}: ${names}`}
              onClick={() => onAction(a.action, edge)}
            >
              {a.icon} {a.label}
            </button>
          ))}
        </div>
      )}
    </article>
  );
};

const CoveragePanel = ({
  rows,
  loading,
  error,
  canPropose,
  onRetry,
  onPick,
}: {
  rows: KgCoverageRow[] | undefined;
  loading: boolean;
  error: boolean;
  canPropose: boolean;
  onRetry: () => void;
  onPick: (row: KgCoverageRow) => void;
}) => {
  const { t } = useI18n();
  const c = t.kgPrereq.coverage;
  return (
    <section className="panel-inner" aria-labelledby="kg-coverage-title">
      <h3 id="kg-coverage-title">{c.title}</h3>
      <p className="table-sub" style={{ marginBottom: 12 }}>{c.description}</p>
      {loading ? (
        <div className="kg-coverage-grid" aria-busy="true">
          {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} height={64} borderRadius={12} />)}
        </div>
      ) : error ? (
        <div className="form-error" role="alert" style={{ display: "flex", gap: 12, alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
          <span>{c.loadFailed}</span>
          <button type="button" className="ghost-button small" onClick={onRetry}><RefreshCw size={14} aria-hidden="true" /> {t.kgPrereq.retry}</button>
        </div>
      ) : !rows?.length ? (
        <div className="table-sub">{c.empty}</div>
      ) : (
        <div className="kg-coverage-grid">
          {rows.map((row) => {
            const empty = row.prerequisites_file + row.prerequisites_approved === 0;
            return (
              <button
                key={row.id}
                type="button"
                className={empty ? "kg-coverage-item is-empty" : "kg-coverage-item"}
                disabled={!canPropose}
                aria-label={fmt(c.action, { title: row.title || row.id })}
                onClick={() => onPick(row)}
              >
                <strong style={{ overflowWrap: "anywhere" }}>{row.title || row.id}</strong>
                <span className="table-sub">
                  {empty
                    ? c.none
                    : `${fmt(c.file, { n: row.prerequisites_file })} · ${fmt(c.approved, { n: row.prerequisites_approved })}`}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
};

export const KgPrerequisitesPage = () => {
  const { t } = useI18n();
  const { can } = usePermissions();
  const queryClient = useQueryClient();
  const canPropose = can("knowledge_graph:create");
  const canReview = can("knowledge_graph:update");
  const [tab, setTab] = useState<Tab>("proposed");
  const [search, setSearch] = useState("");
  const q = useDebounced(search, 300);
  const [flash, setFlash] = useState<string | null>(null);
  const [proposing, setProposing] = useState<Partial<ProposalDraft> | null>(null);
  const [reviewing, setReviewing] = useState<{ action: ReviewAction; edge: KgEdge } | null>(null);

  const counts = useQuery({ queryKey: ["kg-prereq", "counts"], queryFn: () => listKgEdges({ pageSize: 1 }) });
  const coverage = useQuery({ queryKey: ["kg-prereq", "coverage"], queryFn: getKgCoverage });
  const fileEdges = useQuery({ queryKey: ["kg-prereq", "file"], queryFn: listKgFileEdges, staleTime: 5 * 60_000 });

  const list = useQuery({
    queryKey: ["kg-prereq", "list", tab, q],
    enabled: tab !== "shipped",
    placeholderData: keepPreviousData,
    queryFn: async (): Promise<{ items: KgEdge[]; total: number }> => {
      if (tab === "closed") {
        const [rejected, retired] = await Promise.all(
          (["rejected", "retired"] as KgEdgeStatus[]).map((status) => listKgEdges({ status, q, pageSize: PAGE_SIZE })),
        );
        return { items: [...rejected.items, ...retired.items].sort(byRecent), total: rejected.total + retired.total };
      }
      const page = await listKgEdges({ status: tab as KgEdgeStatus, q, pageSize: PAGE_SIZE });
      return { items: page.items, total: page.total };
    },
  });

  const shipped = useMemo(() => (fileEdges.data ?? []).filter((edge) => matches(edge, q)), [fileEdges.data, q]);
  const active = tab === "shipped"
    ? { items: shipped, total: shipped.length, loading: fileEdges.isLoading, error: fileEdges.isError, retry: () => fileEdges.refetch() }
    : { items: list.data?.items ?? [], total: list.data?.total ?? 0, loading: list.isLoading, error: list.isError && !list.data, retry: () => list.refetch() };

  const refreshAll = () => queryClient.invalidateQueries({ queryKey: ["kg-prereq"] });
  const finished = (message: string) => {
    setProposing(null);
    setReviewing(null);
    setFlash(message);
    void refreshAll();
  };

  const c = counts.data?.counts;
  const coverageRows = coverage.data;
  const covered = coverageRows?.filter((r) => r.prerequisites_file + r.prerequisites_approved > 0).length ?? 0;
  const tabCount: Record<Tab, number | null> = {
    proposed: c?.proposed ?? null,
    approved: c?.approved ?? null,
    closed: c ? c.rejected + c.retired : null,
    shipped: fileEdges.data?.length ?? null,
  };
  const emptyCopy = q.trim() ? t.kgPrereq.empty.search : t.kgPrereq.empty[tab];

  return (
    <div className="stack">
      <SectionHeader
        title={t.kgPrereq.title}
        description={t.kgPrereq.description}
        action={
          <>
            {canPropose && (
              <button className="primary-button small" style={{ borderRadius: 999 }} onClick={() => setProposing({})}>
                <Plus size={14} aria-hidden="true" /> {t.kgPrereq.propose}
              </button>
            )}
            <button className="ghost-button small" style={{ borderRadius: 999 }} onClick={() => void refreshAll()}>
              <RefreshCw size={14} aria-hidden="true" /> {t.kgPrereq.refresh}
            </button>
          </>
        }
      />

      {flash && (
        <div className="kg-flash" role="status">
          <span>{flash}</span>
          <button type="button" className="ghost-button small" onClick={() => setFlash(null)}>{t.common.close}</button>
        </div>
      )}

      <div className="card-grid">
        <StatCard label={t.kgPrereq.stats.proposed} value={String(c?.proposed ?? "—")} variant="blue" loading={counts.isLoading} />
        <StatCard label={t.kgPrereq.stats.approved} value={String(c?.approved ?? "—")} accent="teal" loading={counts.isLoading} />
        <StatCard label={t.kgPrereq.stats.rejected} value={String(c?.rejected ?? "—")} accent="berry" loading={counts.isLoading} />
        <StatCard
          label={t.kgPrereq.stats.coverage}
          value={coverageRows ? `${covered}/${coverageRows.length}` : "—"}
          note={coverageRows ? fmt(t.kgPrereq.stats.coverageNote, { covered, total: coverageRows.length }) : undefined}
          variant="dark"
          loading={coverage.isLoading}
        />
      </div>

      <div className="panel">
        <div className="stack">
          <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", justifyContent: "space-between" }}>
            <div className="tab-row" role="tablist">
              {TABS.map((key) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  aria-selected={tab === key}
                  className={tab === key ? "tab active" : "tab"}
                  style={{ minHeight: 44 }}
                  onClick={() => setTab(key)}
                >
                  {t.kgPrereq.tabs[key]}
                  {tabCount[key] !== null ? ` (${tabCount[key]})` : ""}
                </button>
              ))}
            </div>
            <input
              type="search"
              aria-label={t.kgPrereq.searchPlaceholder}
              placeholder={t.kgPrereq.searchPlaceholder}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ flex: "1 1 220px", maxWidth: 360, minHeight: 44, boxSizing: "border-box" }}
            />
          </div>

          <div role="tabpanel" aria-busy={active.loading}>
            {active.loading ? (
              <EdgeSkeleton />
            ) : active.error ? (
              <div className="form-error" role="alert" style={{ display: "flex", gap: 12, alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
                <span>{t.kgPrereq.loadFailed}</span>
                <button type="button" className="ghost-button small" onClick={active.retry}>
                  <RefreshCw size={14} aria-hidden="true" /> {t.kgPrereq.retry}
                </button>
              </div>
            ) : !active.items.length ? (
              <EmptyState title={emptyCopy.title} description={emptyCopy.description} />
            ) : (
              <>
                <div className="kg-edge-list">
                  {active.items.map((edge) => (
                    <EdgeCard key={`${edge.status}-${edge.id}`} edge={edge} canReview={canReview} onAction={(action, target) => setReviewing({ action, edge: target })} />
                  ))}
                </div>
                {active.total > active.items.length && (
                  <p className="table-sub" style={{ marginTop: 12 }}>
                    {fmt(t.kgPrereq.showingFirst, { shown: active.items.length, total: active.total })}
                  </p>
                )}
              </>
            )}
          </div>
        </div>
      </div>

      <CoveragePanel
        rows={coverageRows}
        loading={coverage.isLoading}
        error={coverage.isError}
        canPropose={canPropose}
        onRetry={() => void coverage.refetch()}
        onPick={(row) => setProposing({ dependent: { id: row.id, title: row.title, level: null } })}
      />

      {proposing && <ProposeDialog initial={proposing} onClose={() => setProposing(null)} onDone={finished} />}
      {reviewing && <ReviewDialog action={reviewing.action} edge={reviewing.edge} onClose={() => setReviewing(null)} onDone={finished} />}
    </div>
  );
};
