import React from "react";
import { StatusPill } from "./StatusPill";
import { useI18n } from "../lib/i18n";
import { fillText } from "../lib/deletion";

type LessonLike = Record<string, unknown> & {
  generation_mode?: unknown;
  verification?: unknown;
  model?: unknown;
  prompt_version?: unknown;
};

export const GenerationEvidence = ({ lesson }: { lesson: LessonLike }) => {
  const c = useI18n().t.contentEvidence;
  const mode = lesson.generation_mode;
  const verification = (lesson.verification ?? null) as { status?: string } | null;
  const status = verification?.status;
  const modeLabel = mode === "llm" ? c.modeLlm : mode === "template" ? c.modeTemplate : c.modeUnknown;
  const verified = status === "verified" || status === "partial";
  return (
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 8 }}>
      <span className="table-meta">{c.generationMode}:</span>
      <StatusPill tone={mode === "llm" ? "info" : "warning"} label={modeLabel} />
      <StatusPill
        tone={verified ? "success" : "warning"}
        label={verified ? fillText(c.verificationStatus, { status: status ?? "" }) : c.verificationNone}
      />
      {typeof lesson.model === "string" && <span className="table-meta">{c.model}: {lesson.model}</span>}
    </div>
  );
};
