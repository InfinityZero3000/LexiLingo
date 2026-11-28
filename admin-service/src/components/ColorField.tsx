import { useI18n } from "../lib/i18n";

/** What the backend accepts and the apps can draw: "#RRGGBB" or "#AARRGGBB". */
export const HEX_COLOR_PATTERN = "#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})";
const SIX_DIGITS = /^#[0-9A-Fa-f]{6}$/;

/** A colour picker, its hex text and a row of preset swatches, kept in step. */
export const ColorField = ({
  value,
  onChange,
  presets,
  fallback,
}: {
  value: string;
  onChange: (hex: string) => void;
  presets: readonly string[];
  fallback: string;
}) => {
  const { t } = useI18n();
  return (
    <>
      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
        <input
          type="color"
          aria-label={t.colorField.picker}
          value={SIX_DIGITS.test(value) ? value : fallback}
          onChange={(e) => onChange(e.target.value)}
          style={{ width: 40, height: 36, padding: 2, cursor: "pointer" }}
        />
        <input
          type="text"
          value={value}
          pattern={HEX_COLOR_PATTERN}
          title={t.colorField.formatHint}
          onChange={(e) => onChange(e.target.value)}
          placeholder={fallback}
          style={{ flex: 1 }}
        />
      </div>
      <div role="group" aria-label={t.colorField.presets} style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 6 }}>
        {presets.map((hex) => {
          const selected = value.toUpperCase() === hex.toUpperCase();
          return (
            <button
              key={hex}
              type="button"
              title={hex}
              aria-label={hex}
              aria-pressed={selected}
              onClick={() => onChange(hex)}
              style={{
                width: 26,
                height: 26,
                borderRadius: "50%",
                background: hex,
                border: selected ? "2.5px solid var(--text)" : "1px solid var(--line)",
                cursor: "pointer",
                padding: 0,
              }}
            />
          );
        })}
      </div>
    </>
  );
};
