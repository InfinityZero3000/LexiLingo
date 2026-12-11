import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useI18n } from "../lib/i18n";

/**
 * Re-fetches the page's data without reloading the app. Pages built on react-query
 * refetch in place (filters, scroll and open forms survive); a page that loads in its
 * own effects has nothing to refetch, so `onRemount` re-mounts just that page.
 */
export const RefreshButton = ({ onRemount }: { onRemount: () => void }) => {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);

  const refresh = async () => {
    if (busy) return;
    setBusy(true);
    const started = Date.now();
    try {
      if (queryClient.getQueryCache().findAll({ type: "active" }).length > 0) {
        await queryClient.refetchQueries({ type: "active" });
      } else {
        onRemount();
      }
    } finally {
      // Short fetches would otherwise flash the spinner too fast to read as feedback.
      setTimeout(() => setBusy(false), Math.max(0, 500 - (Date.now() - started)));
    }
  };

  return (
    <button
      type="button"
      className={`theme-toggle refresh-button${busy ? " is-busy" : ""}`}
      onClick={() => void refresh()}
      aria-label={t.appShell.refreshData}
      aria-busy={busy}
      title={t.appShell.refreshData}
    >
      <RefreshCw size={16} />
    </button>
  );
};
