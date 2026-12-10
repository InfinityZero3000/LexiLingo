import { useEffect, useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useI18n } from "../../lib/i18n";
import { searchKgConcepts, type KgConceptOption } from "../../lib/kgPrerequisitesApi";
import { LevelPill } from "./KgEdgeParts";

const useDebounced = <T,>(value: T, ms: number): T => {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
};

export const ConceptPicker = ({
  label,
  value,
  onChange,
  invalid = false,
  describedBy,
}: {
  label: string;
  value: KgConceptOption | null;
  onChange: (value: KgConceptOption | null) => void;
  invalid?: boolean;
  describedBy?: string;
}) => {
  const { t } = useI18n();
  const f = t.kgPrereq.form;
  const uid = useId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const term = useDebounced(text, 250);

  const results = useQuery({
    queryKey: ["kg-prereq", "concepts", term],
    queryFn: () => searchKgConcepts(term),
    enabled: open && !value,
    staleTime: 30_000,
  });
  const options = results.data ?? [];
  const settling = text !== term || results.isFetching;

  const pick = (option: KgConceptOption) => {
    onChange(option);
    setText("");
    setOpen(false);
  };

  if (value) {
    return (
      <div>
        <span id={`${uid}-label`} className="kg-node-role">{label}</span>
        <div className="kg-picker-chip" aria-labelledby={`${uid}-label`} role="group">
          <div className="kg-picker-chip-main">
            <strong style={{ overflowWrap: "anywhere" }}>{value.title || value.id}</strong>
            <span className="kg-node-id">{value.id}</span>
          </div>
          <LevelPill level={value.level} />
          <button
            type="button"
            className="ghost-button small"
            aria-label={`${f.clear}: ${value.title || value.id}`}
            style={{ minWidth: 44, minHeight: 44 }}
            onClick={() => onChange(null)}
          >
            <X size={14} aria-hidden="true" />
          </button>
        </div>
      </div>
    );
  }

  const listId = `${uid}-list`;
  return (
    <div>
      <label htmlFor={`${uid}-input`} className="kg-node-role" style={{ display: "block", marginBottom: 6 }}>
        {label}
      </label>
      <input
        id={`${uid}-input`}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-invalid={invalid}
        aria-describedby={describedBy}
        aria-activedescendant={open && options[active] ? `${uid}-opt-${active}` : undefined}
        autoComplete="off"
        style={{ width: "100%", boxSizing: "border-box", minHeight: 44 }}
        placeholder={f.pickerPlaceholder}
        value={text}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setText(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setOpen(true);
            setActive((i) => Math.min(i + 1, Math.max(options.length - 1, 0)));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((i) => Math.max(i - 1, 0));
          } else if (e.key === "Enter" && open && options[active]) {
            e.preventDefault();
            pick(options[active]);
          } else if (e.key === "Escape" && open) {
            e.stopPropagation();
            setOpen(false);
          }
        }}
      />
      {open && (
        <ul id={listId} role="listbox" aria-label={label} className="kg-picker-list">
          {settling && !options.length && <li className="kg-picker-note" role="presentation">{f.searching}</li>}
          {results.isError && (
            <li className="kg-picker-note" role="presentation">{f.searchFailed}</li>
          )}
          {!settling && !results.isError && !options.length && (
            <li className="kg-picker-note" role="presentation">{f.noResults}</li>
          )}
          {options.map((option, index) => (
            <li key={option.id} role="presentation">
              <button
                type="button"
                id={`${uid}-opt-${index}`}
                role="option"
                aria-selected={index === active}
                className={index === active ? "kg-picker-option is-active" : "kg-picker-option"}
                onMouseEnter={() => setActive(index)}
                onClick={() => pick(option)}
              >
                <span style={{ minWidth: 0 }}>
                  <strong style={{ display: "block", overflowWrap: "anywhere" }}>{option.title || option.id}</strong>
                  <span className="kg-node-id">{option.id}</span>
                </span>
                <LevelPill level={option.level} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
