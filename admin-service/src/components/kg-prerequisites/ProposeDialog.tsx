import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { ArrowDownUp } from "lucide-react";
import { Dialog } from "../Dialog";
import { useConfirm } from "../ConfirmDialog";
import { useI18n } from "../../lib/i18n";
import { proposeKgEdge, searchKgConcepts, type KgConceptOption } from "../../lib/kgPrerequisitesApi";
import {
  MIN_RATIONALE,
  fmt,
  levelInversion,
  refusalMessage,
  swapDirection,
  validateProposal,
  type ProposalDraft,
  type RefusalMessages,
} from "../../lib/kgPrerequisiteForm";
import { ConceptPicker } from "./ConceptPicker";

export const ProposeDialog = ({
  initial,
  onClose,
  onDone,
}: {
  initial?: Partial<ProposalDraft>;
  onClose: () => void;
  onDone: (message: string) => void;
}) => {
  const { t } = useI18n();
  const confirm = useConfirm();
  const f = t.kgPrereq.form;
  const [draft, setDraft] = useState<ProposalDraft>({
    prerequisite: initial?.prerequisite ?? null,
    dependent: initial?.dependent ?? null,
    rationale: initial?.rationale ?? "",
  });
  const [attempted, setAttempted] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);

  // A concept handed over by the coverage panel has no level yet; the search knows it.
  useEffect(() => {
    const seed = initial?.dependent;
    if (!seed || seed.level) return;
    let live = true;
    searchKgConcepts(seed.id)
      .then((found) => {
        const match = found.find((c) => c.id === seed.id);
        if (live && match) setDraft((d) => (d.dependent?.id === seed.id ? { ...d, dependent: match } : d));
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [initial?.dependent]);

  const problems = validateProposal(draft);
  const length = draft.rationale.trim().length;
  const titles: Record<string, string> = {};
  [draft.prerequisite, draft.dependent].forEach((c) => {
    if (c?.title) titles[c.id] = c.title;
  });

  const send = useMutation({
    mutationFn: () =>
      proposeKgEdge({
        prerequisite_id: draft.prerequisite!.id,
        dependent_id: draft.dependent!.id,
        rationale: draft.rationale,
      }),
    onMutate: () => setServerError(null),
    onSuccess: () => onDone(f.proposed),
    onError: (err) =>
      setServerError(refusalMessage(err, t.kgPrereq.refusals as RefusalMessages, (id) => titles[id] ?? id)),
  });

  const dirty =
    draft.rationale.trim() !== (initial?.rationale ?? "").trim() ||
    draft.prerequisite?.id !== initial?.prerequisite?.id ||
    draft.dependent?.id !== initial?.dependent?.id;

  const close = async () => {
    if (send.isPending) return;
    if (dirty && !(await confirm({ title: f.discardTitle, message: f.discardMessage, confirmLabel: f.discardConfirm, danger: true }))) return;
    onClose();
  };

  const problemText = (code: (typeof problems)[number]) => fmt(f.problems[code], { min: MIN_RATIONALE });
  const show = (codes: string[]) => attempted && problems.filter((p) => codes.includes(p)).map(problemText);
  const set = (patch: Partial<ProposalDraft>) => setDraft((d) => ({ ...d, ...patch }));

  const submit = () => {
    setAttempted(true);
    if (problems.length || send.isPending) return;
    send.mutate();
  };

  const prereqErrors = show(["prerequisiteRequired"]) || [];
  const depErrors = show(["dependentRequired", "sameConcept"]) || [];
  const ratErrors = show(["rationaleTooShort"]) || [];

  return (
    <Dialog onClose={close} maxWidth={640}>
      <h3>{f.title}</h3>
      <form
        className="form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <p className="form-hint" style={{ margin: 0 }}>{f.hint}</p>
        {serverError && <div className="form-error" role="alert">{serverError}</div>}

        <div>
          <ConceptPicker
            label={f.prerequisiteLabel}
            value={draft.prerequisite}
            onChange={(prerequisite) => set({ prerequisite })}
            invalid={prereqErrors.length > 0}
            describedBy={prereqErrors.length ? "kg-prereq-err" : undefined}
          />
          {prereqErrors.map((m) => (
            <div key={m} id="kg-prereq-err" className="form-error" role="alert" style={{ marginTop: 6 }}>{m}</div>
          ))}
        </div>

        <div className="kg-swap-row">
          <button
            type="button"
            className="ghost-button"
            style={{ minHeight: 44 }}
            onClick={() => setDraft((d) => swapDirection(d))}
            disabled={send.isPending}
          >
            <ArrowDownUp size={16} aria-hidden="true" /> {f.swap}
          </button>
        </div>

        <div>
          <ConceptPicker
            label={f.dependentLabel}
            value={draft.dependent}
            onChange={(dependent) => set({ dependent })}
            invalid={depErrors.length > 0}
            describedBy={depErrors.length ? "kg-dep-err" : undefined}
          />
          {depErrors.map((m) => (
            <div key={m} id="kg-dep-err" className="form-error" role="alert" style={{ marginTop: 6 }}>{m}</div>
          ))}
        </div>

        {levelInversion(draft.prerequisite, draft.dependent) && (
          <div className="kg-warning" role="status">
            {fmt(f.levelWarning, { a: draft.prerequisite?.level ?? "", b: draft.dependent?.level ?? "" })}
          </div>
        )}

        <label>
          {f.rationaleLabel}
          <textarea
            rows={4}
            value={draft.rationale}
            placeholder={f.rationalePlaceholder}
            aria-invalid={ratErrors.length > 0}
            aria-describedby="kg-rat-count"
            onChange={(e) => set({ rationale: e.target.value })}
          />
          <span id="kg-rat-count" className="form-hint" style={{ margin: 0, color: length >= MIN_RATIONALE ? "var(--success)" : undefined }}>
            {fmt(f.counter, { n: length, min: MIN_RATIONALE })}
          </span>
          {ratErrors.map((m) => (
            <span key={m} className="form-error" role="alert">{m}</span>
          ))}
        </label>

        <div className="table-actions">
          <button type="button" className="ghost-button" onClick={close} disabled={send.isPending}>{f.cancel}</button>
          <button type="submit" className="primary-button" disabled={send.isPending}>
            {send.isPending ? f.submitting : f.submit}
          </button>
        </div>
      </form>
    </Dialog>
  );
};
