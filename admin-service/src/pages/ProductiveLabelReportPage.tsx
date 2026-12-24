import { ProductiveLabelReportPanel } from "../components/ProductiveLabelReportPanel";
import { SectionHeader } from "../components/SectionHeader";
import { useI18n } from "../lib/i18n";

export const ProductiveLabelReportPage = () => {
  const { t } = useI18n();
  return (
    <div className="stack">
      <SectionHeader title={t.productiveLabels.reportPage.title} description={t.productiveLabels.reportPage.description} />
      <div className="form-error" role="note">{t.productiveLabels.reportPage.blindWarning}</div>
      <ProductiveLabelReportPanel />
    </div>
  );
};
