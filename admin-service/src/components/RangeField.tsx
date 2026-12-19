import { useEffect, useState } from "react";

type Props = {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (value: number) => void;
  /** Largest value the number box accepts when the slider should stop earlier (a typical range, not a rule). */
  hardMax?: number;
  step?: number;
  unit?: string;
  presets?: number[];
  disabled?: boolean;
};

const STEPS = 1000;
// 0 has no logarithm, so a range starting at 0 is shifted by one.
const shiftOf = (min: number) => (min <= 0 ? 1 - min : 0);
// A 1..1,000,000 range on a linear track leaves 1..1,000 in the first pixel; spread wide ranges on a log track.
const isWide = (min: number, max: number) => max > min && (max + shiftOf(min)) / (min + shiftOf(min)) >= 100;

const decimals = (step: number) => (Number.isInteger(step) ? 0 : String(step).split(".")[1]?.length ?? 0);

const short = (n: number) => (n >= 1_000_000 ? `${n / 1_000_000}M` : n >= 1000 ? `${n / 1000}k` : String(n));

/** Slider plus a number box that stay in sync, so a value can be dragged to or typed exactly. */
export const RangeField = ({ label, value, min, max, hardMax, step = 1, unit, onChange, presets = [], disabled }: Props) => {
  const ceiling = Math.max(hardMax ?? max, max);
  const places = decimals(step);
  const snap = (n: number) => Number((Math.round(n / step) * step).toFixed(places));
  const clamp = (n: number, top = ceiling) => Math.min(Math.max(snap(n), min), top);
  const shift = shiftOf(min);

  const toValue = (pos: number) =>
    snap(isWide(min, max) ? (min + shift) * Math.pow((max + shift) / (min + shift), pos / STEPS) - shift : min + ((max - min) * pos) / STEPS);
  const toPos = (n: number) => {
    if (max <= min) return 0;
    const v = Math.min(Math.max(n, min), max);
    return Math.round(
      isWide(min, max) ? (Math.log((v + shift) / (min + shift)) / Math.log((max + shift) / (min + shift))) * STEPS : ((v - min) / (max - min)) * STEPS,
    );
  };

  const [text, setText] = useState(String(value));
  // Don't rewrite what is being typed ("1." while heading for 1.5); only follow changes made elsewhere (slider, presets).
  useEffect(() => setText((t) => (Number(t.replace(",", ".")) === value ? t : String(value))), [value]);

  const commit = () => {
    const n = Number(text.replace(",", "."));
    const next = Number.isFinite(n) && text.trim() !== "" ? clamp(n) : clamp(value);
    setText(String(next));
    if (next !== value) onChange(next);
  };

  return (
    <div className="range-field">
      <div className="range-field__head">
        <span className="range-field__label">{label}</span>
        <span className="range-field__entry">
          <input
            className="range-field__number"
            type="text"
            inputMode={places ? "decimal" : "numeric"}
            aria-label={label}
            value={text}
            disabled={disabled}
            onChange={(e) => {
              const raw = e.target.value.replace(places ? /[^\d.,]/g : /[^\d]/g, "");
              setText(raw);
              const n = Number(raw.replace(",", "."));
              // Valid in-range input applies at once, so Enter or Save never loses a value that was typed but not blurred.
              if (raw.trim() !== "" && Number.isFinite(n) && n >= min && n <= ceiling) onChange(snap(n));
            }}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                commit();
              }
            }}
          />
          {unit && <span className="range-field__unit">{unit}</span>}
        </span>
      </div>
      <input
        className="range-field__track"
        type="range"
        min={0}
        max={STEPS}
        step={1}
        value={toPos(value)}
        disabled={disabled || max <= min}
        aria-label={`${label} (slider)`}
        aria-valuetext={`${value.toLocaleString()}${unit ? ` ${unit}` : ""}`}
        onChange={(e) => onChange(clamp(toValue(Number(e.target.value)), max))}
      />
      <div className="range-field__scale">
        <span>{short(min)}</span>
        <span>{short(max)}</span>
      </div>
      {presets.length > 0 && (
        <div className="range-field__presets">
          {[...new Set(presets.map((p) => clamp(p)))].map((p) => (
            <button key={p} type="button" className="chip" disabled={disabled} onClick={() => onChange(p)}>
              {short(p)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
