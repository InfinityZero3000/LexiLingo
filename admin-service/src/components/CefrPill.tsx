import React from "react";

export const CefrPill = ({ level, fallback = "—" }: { level?: string | null; fallback?: string }) => {
  const code = level?.trim();
  const family = /^([ABC])[12]$/.exec(code?.toUpperCase() ?? "")?.[1].toLowerCase();
  return <span className={family ? `status-pill cefr-${family}` : "status-pill neutral"}>{code || fallback}</span>;
};
