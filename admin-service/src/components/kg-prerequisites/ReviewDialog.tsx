import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Dialog } from "../Dialog";
import { useI18n } from "../../lib/i18n";
import { approveKgEdge, rejectKgEdge, retireKgEdge, type KgEdge } from "../../lib/kgPrerequisitesApi";
import { MIN_REVIEW_NOTE, fmt, refusalMessage, reviewNoteProblem, type RefusalMessages } from "../../lib/kgPrerequisiteForm";
import { KgDirection } from "./KgEdgeParts";

export type ReviewAction = "approve" | "reject" | "retire";

export const ReviewDialog = ({
  action,
  edge,
  onClose,
  onDone,
}: {
  action: ReviewAction;
  edge: KgEdge;
  onClose: () => void;
  onDone: (message: string) => void;
}) => {
  const { t } = useI18n();
  const r = t.kgPrereq.review;
  const [note, setNote] = useState("");
  const [attempted, setAttempted] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const noteRequired = action !== "approve";
  const tooShort = reviewNoteProblem(note, noteRequired) !== null;
  const danger = action !== "approve";

  const titles: Record<string, string> = {};
  if (edge.prerequisite_title) titles[edge.prerequisite_id] = edge.prerequisite_title;
  if (edge.dependent_title) titles[edge.dependent_id] = edge.dependent_title;

  const run = useMutation({
    mutationFn: () =>
      action === "approve"
        ? approveKgEdge(edge.id, note)
        : action === "reject"
          ? rejectKgEdge(edge.id, note)
          : retireKgEdge(edge.id, note),
    onMutate: () => setServerError(null),
    onSuccess: () => onDone(action === "approve" ? r.approved : action === "reject" ? r.rejected : r.retired),
    onError: (err) => setServerError(refusalMessage(err, t.kgPrereq.refusals as RefusalMessages, (id) => titles[id] ?? id)),
  });

  const title = action === "approve" ? r.approveTitle : action === "reject" ? r.rejectTitle : r.retireTitle;
  const body = action === "approve" ? r.approveBody : action === "reject" ? r.rejectBody : r.retireBody;
  const submitLabel = action === "approve" ? r.approveSubmit : action === "reject" ? r.rejectSubmit : r.retireSubmit;

  return (
    <Dialog onClose={() => !run.isPending && onClose()} maxWidth={560}>
      <h3>{title}</h3>
      <form
        className="form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          setAttempted(true);
          if (tooShort || run.isPending) return;
          run.mutate();
        }}
      >
        <KgDirection
          prerequisite={{ id: edge.prerequisite_id, title: edge.prerequisite_title, level: edge.prerequisite_level }}
          dependent={{ id: edge.dependent_id, title: edge.dependent_title, level: edge.dependent_level }}
        />
        <p className="confirm-message" style={{ margin: 0 }}>{body}</p>
        {serverError && <div className="form-error" role="alert">{serverError}</div>}
        <label>
          {noteRequired ? fmt(r.noteRequired, { min: MIN_REVIEW_NOTE }) : r.noteOptional}
          <textarea
            rows={3}
            value={note}
            aria-invalid={attempted && tooShort}
            aria-describedby="kg-note-count"
            onChange={(e) => setNote(e.target.value)}
          />
          {noteRequired && (
            <span id="kg-note-count" className="form-hint" style={{ margin: 0 }}>
              {fmt(r.noteCounter, { n: note.trim().length, min: MIN_REVIEW_NOTE })}
            </span>
          )}
          {attempted && tooShort && (
            <span className="form-error" role="alert">{fmt(r.noteTooShort, { min: MIN_REVIEW_NOTE })}</span>
          )}
        </label>
        <div className="table-actions">
          <button type="button" className="ghost-button" onClick={onClose} disabled={run.isPending}>{r.cancel}</button>
          <button type="submit" className={danger ? "primary-button danger" : "primary-button"} disabled={run.isPending}>
            {run.isPending ? r.working : submitLabel}
          </button>
        </div>
      </form>
    </Dialog>
  );
};
