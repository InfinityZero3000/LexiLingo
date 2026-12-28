import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EmptyState } from "../components/EmptyState";
import { Pagination } from "../components/Pagination";
import { SectionHeader } from "../components/SectionHeader";
import { StatusPill } from "../components/StatusPill";
import {
  listAiReports,
  REPORT_FILTERS,
  REPORT_REASONS,
  setAiReportStatus,
  type ReportFilter,
  type ReportReason,
  type ReportStatus,
} from "../lib/aiReportsApi";
import { useI18n } from "../lib/i18n";
import { usePermissions } from "../lib/usePermissions";

const PAGE_SIZE = 20;
const TONE = { open: "warning", resolved: "success", dismissed: "neutral" } as const;

export const AiReportsPage = () => {
  const { t } = useI18n();
  const r = t.aiReports;
  const { can } = usePermissions();
  const client = useQueryClient();
  const [status, setStatus] = useState<ReportFilter>("open");
  const [reason, setReason] = useState<ReportReason | "">("");
  const [page, setPage] = useState(1);

  const query = useQuery({
    queryKey: ["ai-reports", status, reason, page],
    queryFn: () => listAiReports({ status, reason, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const change = useMutation({
    mutationFn: ({ id, next }: { id: string; next: ReportStatus }) => setAiReportStatus(id, next),
    onSuccess: () => client.invalidateQueries({ queryKey: ["ai-reports"] }),
  });

  const items = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  // Closing the last report of the last page leaves that page empty.
  if (query.data && !query.isPlaceholderData && page > pages) setPage(pages);

  const act = (id: string, next: ReportStatus, label: string, className: string) => (
    <button key={next} type="button" className={className} disabled={change.isPending} onClick={() => change.mutate({ id, next })}>
      {label}
    </button>
  );

  return (
    <div className="stack">
      <SectionHeader title={r.title} description={r.description} />
      <div className="panel form-row">
        <label>
          {r.status}
          <select value={status} onChange={(e) => { setStatus(e.target.value as ReportFilter); setPage(1); }}>
            {REPORT_FILTERS.map((s) => (
              <option key={s} value={s}>
                {r.statuses[s]}{s === "open" && query.data ? ` (${query.data.open})` : ""}
              </option>
            ))}
          </select>
        </label>
        <label>
          {r.reason}
          <select value={reason} onChange={(e) => { setReason(e.target.value as ReportReason | ""); setPage(1); }}>
            <option value="">{r.anyReason}</option>
            {REPORT_REASONS.map((x) => <option key={x} value={x}>{r.reasons[x]}</option>)}
          </select>
        </label>
      </div>

      {(query.isError || change.isError) && (
        <div className="error-banner" role="alert">{query.isError ? r.loadFailed : r.changeFailed}</div>
      )}
      {query.isPending && <div className="loading">{r.loading}</div>}
      {query.data && items.length === 0 && <EmptyState title={r.empty} description={r.emptyHint} />}

      {items.map((item) => (
        <article key={item.id} className="panel stack" data-testid={`report-${item.id}`}>
          <div className="cluster">
            <StatusPill tone={TONE[item.status]} label={r.statuses[item.status]} />
            <strong>{r.reasons[item.reason]}</strong>
            <span className="table-sub">
              {r.sources[item.source]} · {new Date(item.created_at).toLocaleString()}
            </span>
          </div>
          {item.note && <p>{r.note}: {item.note}</p>}
          {item.question && (
            <div>
              <div className="table-sub">{r.question}</div>
              <p style={{ whiteSpace: "pre-wrap" }}>{item.question}</p>
            </div>
          )}
          <div>
            <div className="table-sub">{r.answer}</div>
            <p style={{ whiteSpace: "pre-wrap" }}>{item.answer}</p>
          </div>
          {can("ai_reports:update") && (
            <div className="form-row">
              {item.status === "open"
                ? [act(item.id, "resolved", r.resolve, "primary-button"), act(item.id, "dismissed", r.dismiss, "ghost-button")]
                : act(item.id, "open", r.reopen, "ghost-button")}
            </div>
          )}
        </article>
      ))}

      <Pagination page={page} pages={pages} total={total} onChange={setPage} />
    </div>
  );
};
