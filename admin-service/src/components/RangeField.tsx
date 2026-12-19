import { useEffect, useState } from "react";

type Props = {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (value: number) => void;
  presets?: number[];
  disabled?: boolean;
};

const STEPS = 1000;
// A 1..1,000,000 range on a linear track leaves 1..1,000 in the first pixel; spread wide ranges on a log track.
const isWide = (min: number, max: number) => min >= 1 && max / min >= 100;

const toValue = (pos: number, min: number, max: number) =>
  isWide(min, max) ? Math.round(min * Math.pow(max / min, pos / STEPS)) : Math.round(min + ((max - min) * pos) / STEPS);

const toPos = (value: number, min: number, max: number) => {
  if (max <= min) return 0;
  const v = Math.min(Math.max(value, min), max);
  return Math.round(isWide(min, max) ? (Math.log(v / min) / Math.log(max / min)) * STEPS : ((v - min) / (max - min)) * STEPS);
};

const short = (n: number) => (n >= 1_000_000 ? `${n / 1_000_000}M` : n >= 1000 ? `${n / 1000}k` : String(n));

/** Slider plus a number box that stay in sync, so a value can be dragged to or typed exactly. */
export const RangeField = ({ label, value, min, max, onChange, presets = [], disabled }: Props) => {
  const clamp = (n: number) => Math.min(Math.max(Math.round(n), min), max);
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);

  const commit = () => {
    const n = Number(text);
    const next = Number.isFinite(n) && text.trim() !== "" ? clamp(n) : clamp(value);
    setText(String(next));
    if (next !== value) onChange(next);
  };

  return (
    <div className="range-field">
      <div className="range-field__head">
        <span className="range-field__label" id={`rf-${label}`}>{label}</span>
        <input
          className="range-field__number"
          type="text"
          inputMode="numeric"
          aria-label={label}
          value={text}
          disabled={disabled}
          onChange={(e) => setText(e.target.value.replace(/[^\d]/g, ""))}
          onBlur={commit}
          onKeyDown={(e) => { if (e.key === "Enter") commit(); }}
        />
      </div>
      <input
        className="range-field__track"
        type="range"
        min={0}
        max={STEPS}
        step={1}
        value={toPos(value, min, max)}
        disabled={disabled || max <= min}
        aria-labelledby={`rf-${label}`}
        aria-valuetext={value.toLocaleString()}
        onChange={(e) => onChange(clamp(toValue(Number(e.target.value), min, max)))}
      />
      <div className="range-field__scale">
        <span>{short(min)}</span>
        <span>{short(max)}</span>
      </div>
      {presets.length > 0 && (
        <div className="range-field__presets">
          {[...new Set(presets.map(clamp))].map((p) => (
            <button key={p} type="button" className="chip" disabled={disabled} onClick={() => onChange(p)}>
              {short(p)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
