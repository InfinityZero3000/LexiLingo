import { ArrowRight } from "lucide-react";
import { StatusPill } from "../StatusPill";
import { useI18n } from "../../lib/i18n";
import { fmt } from "../../lib/kgPrerequisiteForm";

export type KgNode = { id: string; title: string | null; level: string | null };

const levelTone = (level: string | null): "success" | "info" | "warning" | "neutral" => {
  const band = (level ?? "").charAt(0).toUpperCase();
  if (band === "A") return "success";
  if (band === "B") return "info";
  if (band === "C") return "warning";
  return "neutral";
};

export const LevelPill = ({ level }: { level: string | null }) => {
  const { t } = useI18n();
  return <StatusPill tone={levelTone(level)} label={level || t.kgPrereq.edge.unknownLevel} />;
};

const Node = ({ node, role, first }: { node: KgNode; role: string; first?: boolean }) => {
  const { t } = useI18n();
  return (
    <div className={first ? "kg-node kg-node--first" : "kg-node"}>
      <span className="kg-node-role">{role}</span>
      <span className="kg-node-title">{node.title || t.kgPrereq.edge.unknownTitle}</span>
      <span className="kg-node-id">{node.id}</span>
      <span>
        <LevelPill level={node.level} />
      </span>
    </div>
  );
};

/** A → B, always prerequisite first; the screen-reader sentence spells the direction out. */
export const KgDirection = ({ prerequisite, dependent }: { prerequisite: KgNode; dependent: KgNode }) => {
  const { t } = useI18n();
  const from = prerequisite.title || prerequisite.id;
  const to = dependent.title || dependent.id;
  return (
    <div className="kg-direction" role="group" aria-label={fmt(t.kgPrereq.edge.direction, { from, to })}>
      <Node node={prerequisite} role={t.kgPrereq.edge.prerequisite} first />
      <span className="kg-arrow" aria-hidden="true">
        <ArrowRight size={22} />
      </span>
      <Node node={dependent} role={t.kgPrereq.edge.dependent} />
    </div>
  );
};
