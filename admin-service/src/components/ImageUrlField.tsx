import { useEffect, useId, useRef, useState } from "react";
import { ImageIcon, Upload, X } from "lucide-react";
import { useI18n } from "../lib/i18n";

export const IMAGE_UPLOAD_TYPES = ["image/png", "image/jpeg", "image/webp"];
export const MAX_IMAGE_UPLOAD_BYTES = 2 * 1024 * 1024;

/** Uploads one file and resolves to the URL the backend stored it under. */
export type ImageUploader = (file: File) => Promise<string>;

/** A URL text box that can also be filled by uploading or dropping a local image. */
export const ImageUrlField = ({
  label,
  value,
  onChange,
  upload,
  placeholder = "https://...",
  required = false,
}: {
  label: string;
  value: string;
  onChange: (url: string) => void;
  upload: ImageUploader;
  placeholder?: string;
  required?: boolean;
}) => {
  const { t } = useI18n();
  const inputId = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  // Typing, clearing or unmounting bumps this, so a slower upload cannot overwrite it.
  const seq = useRef(0);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [previewFailed, setPreviewFailed] = useState(false);

  useEffect(() => setPreviewFailed(false), [value]);
  useEffect(() => () => void (seq.current += 1), []);

  const setManually = (url: string) => {
    seq.current += 1;
    setUploading(false);
    setError(null);
    onChange(url);
  };

  const handleFile = async (file?: File) => {
    if (!file) return;
    if (!IMAGE_UPLOAD_TYPES.includes(file.type)) return setError(t.imageField.badType);
    if (file.size > MAX_IMAGE_UPLOAD_BYTES) return setError(t.imageField.tooLarge);
    const mine = ++seq.current;
    setError(null);
    setUploading(true);
    try {
      const url = await upload(file);
      if (!url) throw new Error(t.imageField.failed);
      if (mine === seq.current) onChange(url);
    } catch (err: any) {
      if (mine === seq.current) setError(err?.message || t.imageField.failed);
    } finally {
      if (mine === seq.current) setUploading(false);
    }
  };

  return (
    <div
      className={`image-field${dragging ? " dragging" : ""}`}
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => { e.preventDefault(); setDragging(false); void handleFile(e.dataTransfer.files?.[0]); }}
    >
      <label htmlFor={inputId} className="image-field-label">{label}</label>
      <div className="image-field-row">
        <div className="image-field-thumb" aria-hidden={!value || previewFailed}>
          {value && !previewFailed ? (
            <img src={value} alt={t.imageField.preview} onError={() => setPreviewFailed(true)} />
          ) : (
            <ImageIcon size={20} />
          )}
        </div>
        <input
          id={inputId}
          value={value}
          placeholder={placeholder}
          required={required}
          onChange={(e) => setManually(e.target.value)}
        />
        <button
          type="button"
          className="ghost-button small"
          disabled={uploading}
          aria-busy={uploading}
          onClick={() => fileRef.current?.click()}
        >
          <Upload size={14} aria-hidden />
          {uploading ? t.imageField.uploading : t.imageField.upload}
        </button>
        {value && (
          <button
            type="button"
            className="ghost-button small icon-only"
            aria-label={t.imageField.clear}
            title={t.imageField.clear}
            onClick={() => setManually("")}
          >
            <X size={14} aria-hidden />
          </button>
        )}
        <input
          ref={fileRef}
          type="file"
          hidden
          data-testid="image-field-file"
          accept={IMAGE_UPLOAD_TYPES.join(",")}
          onChange={(e) => { void handleFile(e.target.files?.[0]); e.target.value = ""; }}
        />
      </div>
      {value && previewFailed && <p className="form-hint">{t.imageField.previewFailed}</p>}
      <p className="form-hint">{t.imageField.hint}</p>
      {error && <div className="form-error" role="alert">{error}</div>}
    </div>
  );
};
