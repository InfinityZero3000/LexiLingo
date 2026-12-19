import { BulkBar, useRowSelection } from "../components/BulkActions";
import { RangeField } from "../components/RangeField";
import { describeDeletionError, fillText } from "../lib/deletion";
import { useConfirm } from "../components/ConfirmDialog";
import { Dialog } from "../components/Dialog";
import React, { useEffect, useMemo, useState } from "react";
import { DataTable } from "../components/DataTable";
import { SectionHeader } from "../components/SectionHeader";
import { EmptyState } from "../components/EmptyState";
import { StatCard } from "../components/StatCard";
import { StatusPill } from "../components/StatusPill";
import {
  listShopItems,
  createShopItem,
  updateShopItem,
  deleteShopItem,
  listItemTypes,
  type ItemTypeSpec,
  type ShopItemType,
  shopIconUploader,
} from "../lib/adminApi";
import { ImageUrlField } from "../components/ImageUrlField";
import { formatAdminDate, matchesDateRange } from "../lib/dateFilter";
import { useI18n } from "../lib/i18n";
import { RowAction } from "../components/RowAction";
import { Eye, EyeOff, Pencil, Trash2 } from "lucide-react";

// Used until GET /gamification/item-types answers. The backend refuses any
// type outside its ITEM_TYPE_REGISTRY, so this list is a convenience only.
const FALLBACK_ITEM_TYPES = [
  "streak_freeze", "double_xp", "hint_pack", "heart_refill", "avatar",
  "time_freeze", "extra_time", "skip_token", "reveal_hint", "translate_hint",
  "mistake_shield", "extra_heart", "lucky_clover", "score_multiplier", "pair_swap",
];

/** "game:hangman" → "hangman", "lesson" → "lesson". */
const describePlace = (place: string) => place.replace(/^game:/, "").replace(/_/g, " ");

const defaultsFor = (spec: ItemTypeSpec): Record<string, unknown> =>
  Object.fromEntries(Object.entries(spec.params).map(([key, p]) => [key, p.default]));

// Quick-create templates mirroring backend-service/app/core/shop_catalog.py, so
// picking an item_type fills in a sensible, already-working default instead of
// the admin having to know each item's expected effects payload shape by heart.
const ITEM_TYPE_TEMPLATES: Record<string, { name: string; description: string; price_gems: number }> = {
  streak_freeze: { name: "Streak Freeze", description: "Add one streak freeze", price_gems: 25 },
  double_xp: { name: "Double XP (1 hour)", description: "Earn double XP on everything for 1 hour", price_gems: 25 },
  hint_pack: { name: "Hint Pack (5)", description: "Add 5 hints to your active lesson", price_gems: 12 },
  heart_refill: { name: "Heart Refill", description: "Restore your active lesson to 3 hearts", price_gems: 15 },
  avatar: { name: "New Avatar", description: "Exclusive profile avatar", price_gems: 50 },
  time_freeze: { name: "Time Freeze", description: "Pause the countdown timer for 10 seconds in any timed game", price_gems: 10 },
  extra_time: { name: "Extra Time", description: "Add 20 seconds straight to the clock in any timed game", price_gems: 15 },
  skip_token: { name: "Skip Token", description: "Skip the current word or question and keep its XP", price_gems: 12 },
  reveal_hint: { name: "Magnifying Glass", description: "Free reveal: the next letter, or eliminate 2 wrong options", price_gems: 8 },
  translate_hint: { name: "Quick Translate", description: "Reveal the Vietnamese translation of the current word", price_gems: 8 },
  mistake_shield: { name: "Shield", description: "Negate the next wrong answer or life loss", price_gems: 18 },
  extra_heart: { name: "Extra Heart", description: "Add one extra life in Hangman", price_gems: 15 },
  lucky_clover: { name: "Lucky Clover", description: "30% chance to keep the XP for your next wrong answer", price_gems: 20 },
  score_multiplier: { name: "Score Multiplier", description: "Double the XP of this game", price_gems: 22 },
  pair_swap: { name: "Pair Swap", description: "Complete one remaining pair in Matching Game", price_gems: 10 },
};

type ShopItemForm = {
  name: string;
  description: string;
  item_type: string;
  price_gems: number;
  is_available: boolean;
  stock_quantity: number | undefined;
  icon_url: string;
  /** Edited field by field when the registry knows the type. */
  effects: Record<string, unknown>;
  /** Raw JSON, only for a legacy type the registry does not list. */
  effectsText: string;
};

const EMPTY_FORM: ShopItemForm = {
  name: "",
  description: "",
  item_type: "streak_freeze",
  price_gems: 50,
  is_available: true,
  stock_quantity: undefined,
  icon_url: "",
  effects: { quantity: 1 },
  effectsText: "{}",
};

export const ShopPage = () => {
  const { t, locale } = useI18n();
  const confirm = useConfirm();
  const [items, setItems] = useState<ShopItemType[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  // Form
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [effectsError, setEffectsError] = useState<string | null>(null);
  const [form, setForm] = useState<ShopItemForm>(EMPTY_FORM);
  const [itemTypes, setItemTypes] = useState<ItemTypeSpec[]>([]);
  const specFor = (type: string) => itemTypes.find((spec) => spec.item_type === type);
  const spec = specFor(form.item_type);
  const typeOptions = itemTypes.length
    ? itemTypes.map((it) => it.item_type)
    : FALLBACK_ITEM_TYPES;

  useEffect(() => {
    listItemTypes()
      .then((res) => setItemTypes(res.data || []))
      .catch(() => {});
  }, []);

  const selectType = (itemType: string) => {
    const next = specFor(itemType);
    setForm((prev) => ({
      ...prev,
      item_type: itemType,
      effects: next ? defaultsFor(next) : prev.effects,
    }));
  };

  const resetForm = () => {
    setForm(EMPTY_FORM);
    setEffectsError(null);
    setEditingId(null);
  };

  const applyTemplate = (itemType: string) => {
    const template = ITEM_TYPE_TEMPLATES[itemType];
    if (!template) return;
    const typeSpec = specFor(itemType);
    setForm((prev) => ({
      ...prev,
      item_type: itemType,
      name: template.name,
      description: template.description,
      price_gems: template.price_gems,
      effects: typeSpec ? defaultsFor(typeSpec) : prev.effects,
    }));
    setEffectsError(null);
  };

  const loadItems = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listShopItems(true);
      setItems(res.data || []);
    } catch (err: any) {
      setError(err?.message || t.shop.loadFailed);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void loadItems(); }, []);

  const handleEdit = (item: ShopItemType) => {
    setEditingId(item.id);
    setForm({
      name: item.name,
      description: item.description,
      item_type: item.item_type,
      price_gems: item.price_gems,
      is_available: item.is_available,
      stock_quantity: item.stock_quantity ?? undefined,
      icon_url: item.icon_url ?? "",
      effects: { ...(item.effects ?? {}) },
      effectsText: JSON.stringify(item.effects ?? {}, null, 2),
    });
    setEffectsError(null);
    setShowForm(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();

    let effects: Record<string, unknown> | undefined = form.effects;
    if (!spec) {
      try {
        effects = form.effectsText.trim() ? JSON.parse(form.effectsText) : {};
      } catch {
        setEffectsError(t.shop.effectsInvalidJson);
        return;
      }
    }
    setEffectsError(null);

    setSaving(true);
    setError(null);
    try {
      if (editingId) {
        await updateShopItem(editingId, {
          name: form.name,
          description: form.description,
          price_gems: form.price_gems,
          is_available: form.is_available,
          // null clears; an omitted key would keep the old value.
          stock_quantity: form.stock_quantity ?? null,
          icon_url: form.icon_url || null,
          effects,
        });
      } else {
        await createShopItem({
          name: form.name,
          description: form.description,
          item_type: form.item_type,
          price_gems: form.price_gems,
          is_available: form.is_available,
          stock_quantity: form.stock_quantity,
          icon_url: form.icon_url || undefined,
          effects,
        });
      }
      resetForm();
      setShowForm(false);
      await loadItems();
    } catch (err: any) {
      setError(err?.message || t.common.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const filteredItems = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return items.filter((item) => {
      if (typeFilter && item.item_type !== typeFilter) return false;
      if (statusFilter === "available" && !item.is_available) return false;
      if (statusFilter === "hidden" && item.is_available) return false;
      if (!matchesDateRange(item.created_at, dateFrom, dateTo)) return false;
      if (!needle) return true;
      return (
        item.name.toLowerCase().includes(needle) ||
        (item.description || "").toLowerCase().includes(needle) ||
        item.item_type.toLowerCase().includes(needle)
      );
    });
  }, [items, search, typeFilter, statusFilter, dateFrom, dateTo]);

  const hasFilters = Boolean(search || typeFilter || statusFilter || dateFrom || dateTo);

  const selection = useRowSelection(filteredItems, (row) => row.id, (row) => row.name);

  const handleDelete = async (row: ShopItemType) => {
    const message = fillText(t.deletion.one, { name: row.name });
    if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
    try {
      await deleteShopItem(row.id);
      await loadItems();
    } catch (err) {
      setError(describeDeletionError(err, t));
    }
  };

  const handleToggle = async (item: ShopItemType) => {
    try {
      await updateShopItem(item.id, { is_available: !item.is_available });
      await loadItems();
    } catch (err: any) {
      setError(err?.message || t.shop.updateFailed);
    }
  };

  const activeCount = items.filter((item) => item.is_available).length;
  const hiddenCount = items.length - activeCount;
  const avgPrice = items.length
    ? Math.round(items.reduce((sum, item) => sum + (item.price_gems || 0), 0) / items.length)
    : 0;

  return (
    <div className="stack">
      <SectionHeader
        title={t.shop.title}
        description={`${items.length} ${t.shop.description}`}
        action={
          <button
            className="primary-button small"
            style={{ borderRadius: 9999 }}
            onClick={() => { resetForm(); setShowForm(true); }}
          >
            {t.shop.createItem}
          </button>
        }
      />

      {error && <div className="form-error">{error}</div>}
      <BulkBar
        selection={selection}
        onDone={loadItems}
        actions={[
          { label: t.shop.hide, consequence: t.deletion.hideNote, run: (row) => updateShopItem(row.id, { is_available: false }) },
          { label: t.common.delete, consequence: t.deletion.permanent, danger: true, run: (row) => deleteShopItem(row.id) },
        ]}
      />

      <div className="card-grid">
        <StatCard label={t.shop.title} value={items.length.toLocaleString()} variant="blue" />
        <StatCard label={t.shop.onSale} value={activeCount.toLocaleString()} accent="teal" />
        <StatCard label={t.shop.hidden} value={hiddenCount.toLocaleString()} accent="ink" />
        <StatCard label={t.shop.price} value={`${avgPrice} Gems`} accent="ink" />
      </div>

      <div className="panel filter-panel">
        <div className="filter-bar">
          <input
            className="search-input"
            style={{ maxWidth: 280 }}
            placeholder={t.shop.searchPlaceholder}
            aria-label={t.shop.searchPlaceholder}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="filter-select"
            aria-label={t.shop.type}
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
          >
            <option value="">{t.shop.allTypes}</option>
            {typeOptions.map((it) => (
              <option key={it} value={it}>{it}</option>
            ))}
          </select>
          <select
            className="filter-select"
            aria-label={t.common.status}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">{t.shop.allStatus}</option>
            <option value="available">{t.shop.onSale}</option>
            <option value="hidden">{t.shop.hidden}</option>
          </select>
          <label className="filter-date">
            <span>{t.common.dateFrom}</span>
            <input
              type="date"
              aria-label={t.common.dateFrom}
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
            />
          </label>
          <label className="filter-date">
            <span>{t.common.dateTo}</span>
            <input
              type="date"
              aria-label={t.common.dateTo}
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
            />
          </label>
          {hasFilters && (
            <button
              type="button"
              className="ghost-button small"
              style={{ borderRadius: 999 }}
              onClick={() => {
                setSearch("");
                setTypeFilter("");
                setStatusFilter("");
                setDateFrom("");
                setDateTo("");
              }}
            >
              {t.common.clearFilters}
            </button>
          )}
        </div>
      </div>

      <div className="panel" style={{ borderRadius: 20 }}>
        {loading ? (
          <div className="loading">{t.common.loading}</div>
        ) : filteredItems.length === 0 ? (
          <EmptyState title={t.shop.noItems} description={t.shop.noItemsDesc} />
        ) : (
          <DataTable
            columns={[
              selection.column,
              {
                header: t.shop.item,
                sortValue: (row) => row.name,
                render: (row) => (
                  <div>
                    <div className="table-title">{row.name}</div>
                    <div className="table-sub">{row.description}</div>
                  </div>
                ),
              },
              {
                header: t.shop.type,
                sortValue: (row) => row.item_type,
                render: (row) => (
                  <span
                    className="table-meta"
                    style={{
                      background: "var(--panel-soft-2, #f1f5f9)",
                      borderRadius: 9999,
                      padding: "3px 10px",
                      display: "inline-block",
                    }}
                  >
                    {row.item_type}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.shop.price,
                sortValue: (row) => row.price_gems,
                render: (row) => (
                  <span
                    className="table-meta"
                    style={{
                      background: "rgba(255, 77, 0, 0.1)",
                      color: "var(--accent, #FF4D00)",
                      borderRadius: 9999,
                      padding: "3px 10px",
                      fontWeight: 600,
                      display: "inline-block",
                    }}
                  >
                    {row.price_gems} Gems
                  </span>
                ),
                align: "center",
              },
              {
                header: t.shop.stock,
                sortValue: (row) => row.stock_quantity ?? Number.MAX_SAFE_INTEGER,
                render: (row) => (
                  <span
                    className="table-meta"
                    style={{
                      background: "var(--panel-soft-2, #f1f5f9)",
                      borderRadius: 9999,
                      padding: "3px 10px",
                      display: "inline-block",
                    }}
                  >
                    {row.stock_quantity === null || row.stock_quantity === undefined ? "∞" : row.stock_quantity}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.common.status,
                sortValue: (row) => (row.is_available ? 1 : 0),
                render: (row) => (
                  <StatusPill
                    tone={row.is_available ? "success" : "danger"}
                    label={row.is_available ? t.shop.onSale : t.shop.hidden}
                  />
                ),
                align: "center",
              },
              {
                header: t.common.addedAt,
                sortValue: (row) => row.created_at ?? "",
                render: (row) => (
                  <span className="table-meta col-nowrap">
                    {formatAdminDate(row.created_at, locale)}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.common.actions,
                render: (row) => (
                  <div className="table-actions">
                    <RowAction label={row.is_available ? t.shop.hide : t.shop.show} icon={row.is_available ? EyeOff : Eye} onClick={() => handleToggle(row)} />
                    <RowAction label={t.common.edit} icon={Pencil} onClick={() => handleEdit(row)} />
                    <RowAction label={t.common.delete} icon={Trash2} danger onClick={() => handleDelete(row)} />
                  </div>
                ),
                align: "right",
              },
            ]}
            rows={filteredItems}
          />
        )}
      </div>

      {/* Create/Edit Modal */}
      {showForm && (
        <Dialog onClose={() => setShowForm(false)} maxWidth={720}>
          <h3>{editingId ? t.shop.editItem : t.shop.createNew}</h3>
          <form className="form" onSubmit={handleSave}>
            <div className="form-row">
              <label style={{ flex: 1 }}>
                {t.shop.itemTypeRequired}
                <select
                  value={form.item_type}
                  disabled={!!editingId}
                  onChange={(e) => selectType(e.target.value)}
                >
                  {[...typeOptions, ...(typeOptions.includes(form.item_type) ? [] : [form.item_type])].map(
                    (it) => <option key={it} value={it}>{it}</option>,
                  )}
                </select>
              </label>
              {!editingId && (
                <button
                  type="button"
                  className="ghost-button"
                  style={{ alignSelf: "flex-end" }}
                  onClick={() => applyTemplate(form.item_type)}
                >
                  {t.shop.useTemplate}
                </button>
              )}
            </div>
            {spec && (
              <div className="table-sub">
                {t.shop.usableIn}: {spec.usable_in.map(describePlace).join(", ")}
              </div>
            )}
            <label>
              {t.shop.nameRequired}
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
            </label>
            <label>
              {t.shop.descriptionRequired}
              <textarea rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} required />
            </label>
            <div className="form-row">
              <RangeField label={t.shop.priceRequired} value={form.price_gems} min={0} max={10000} hardMax={1_000_000} presets={[0, 50, 100, 500, 1000]} onChange={(n) => setForm({ ...form, price_gems: n })} />
              <label>
                {t.shop.stockQuantity}
                <input
                  type="number"
                  min={0}
                  placeholder={t.shop.unlimitedPlaceholder}
                  value={form.stock_quantity ?? ""}
                  onChange={(e) => setForm({ ...form, stock_quantity: e.target.value ? Number(e.target.value) : undefined })}
                />
              </label>
            </div>
            <ImageUrlField
              label={t.shop.iconUrl}
              value={form.icon_url}
              placeholder={t.shop.iconUrlPlaceholder}
              onChange={(url) => setForm((f) => ({ ...f, icon_url: url }))}
              upload={shopIconUploader}
            />
            {spec ? (
              <fieldset className="form">
                <legend>{t.shop.effectSettings}</legend>
                {Object.keys(spec.params).length === 0 && (
                  <div className="table-sub">{t.shop.noEffectSettings}</div>
                )}
                {Object.entries(spec.params).map(([key, param]) => {
                  const value = form.effects[key] ?? param.default;
                  const setValue = (next: unknown) =>
                    setForm({ ...form, effects: { ...form.effects, [key]: next } });
                  return (
                    <label key={key}>
                      {key}
                      {param.choices ? (
                        <select value={String(value)} onChange={(e) => setValue(e.target.value)}>
                          {param.choices.map((c) => <option key={c} value={c}>{c}</option>)}
                        </select>
                      ) : param.kind === "str" ? (
                        <input value={String(value ?? "")} onChange={(e) => setValue(e.target.value)} />
                      ) : param.min !== null && param.max !== null ? (
                        <RangeField
                          label={key}
                          value={Number(value)}
                          min={param.min}
                          max={param.max}
                          step={param.kind === "int" ? 1 : 0.05}
                          onChange={setValue}
                        />
                      ) : (
                        <input
                          type="number"
                          min={param.min ?? undefined}
                          max={param.max ?? undefined}
                          step={param.kind === "int" ? 1 : 0.05}
                          value={Number(value)}
                          onChange={(e) => setValue(Number(e.target.value))}
                        />
                      )}
                      {param.min !== null && param.max !== null && (
                        <span className="table-sub">
                          {t.shop.allowedRange}: {param.min}–{param.max}
                        </span>
                      )}
                    </label>
                  );
                })}
              </fieldset>
            ) : (
              <>
                <label>
                  {t.shop.effectsLabel}
                  <textarea
                    rows={3}
                    style={{ fontFamily: "monospace" }}
                    value={form.effectsText}
                    onChange={(e) => { setForm({ ...form, effectsText: e.target.value }); setEffectsError(null); }}
                  />
                </label>
                {effectsError ? (
                  <div className="form-error">{effectsError}</div>
                ) : (
                  <div className="table-sub">{t.shop.effectsHint}</div>
                )}
              </>
            )}
            <label className="checkbox">
              <input
                type="checkbox"
                checked={form.is_available}
                onChange={(e) => setForm({ ...form, is_available: e.target.checked })}
              />
              <span>{t.shop.onSale}</span>
            </label>
            <div className="table-actions">
              <button className="ghost-button" type="button" style={{ borderRadius: 9999 }} onClick={() => setShowForm(false)}>
                {t.common.cancel}
              </button>
              <button className="primary-button" type="submit" style={{ borderRadius: 9999 }} disabled={saving}>
                {saving ? t.common.saving : editingId ? t.common.update : t.common.create}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  );
};
