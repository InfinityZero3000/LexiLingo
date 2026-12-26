import { apiFetch } from "./api";
import { ENV } from "./env";

type Envelope<T> = { success: boolean; message?: string; data: T };

const base = (userId: string) => `${ENV.backendUrl}/admin/users/${encodeURIComponent(userId)}`;
const json = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });
const unwrap = async <T>(request: Promise<Envelope<T>>) => (await request).data;

/* ─── Wallet and XP ─── */

export type WalletTx = {
  id: string;
  type: string;
  amount: number;
  balance_after: number;
  source: string | null;
  description: string | null;
  created_at: string | null;
};

export type UserWallet = {
  balance: number;
  total_earned: number;
  total_spent: number;
  total: number;
  transactions: WalletTx[];
};

export const getUserWallet = (userId: string, limit: number, offset: number) =>
  unwrap(apiFetch<Envelope<UserWallet>>(`${base(userId)}/wallet?limit=${limit}&offset=${offset}`));

export const adjustUserWallet = (userId: string, body: { delta: number; reason: string }, requestKey: string) =>
  unwrap(
    apiFetch<Envelope<{ balance: number; delta: number }>>(`${base(userId)}/wallet/adjust`, {
      ...json(body),
      headers: { "X-Idempotency-Key": requestKey },
    }),
  );

export type XpTx = {
  id: string;
  amount: number;
  base_amount: number;
  multiplier: number;
  source: string;
  source_detail: string | null;
  created_at: string | null;
};

export type UserXp = { total_xp: number; total: number; transactions: XpTx[] };

export const getUserXp = (userId: string, limit: number, offset: number) =>
  unwrap(apiFetch<Envelope<UserXp>>(`${base(userId)}/xp-transactions?limit=${limit}&offset=${offset}`));

export type InventoryItem = {
  id: string;
  name: string;
  item_type: string;
  quantity: number;
  is_active: boolean;
  expires_at: string | null;
  purchased_at: string | null;
};

export const getUserInventory = (userId: string) =>
  unwrap(apiFetch<Envelope<{ items: InventoryItem[] }>>(`${base(userId)}/inventory`));

/* ─── Premium ─── */

export type UserEntitlement = {
  entitlement_id: string;
  exists: boolean;
  is_active: boolean;
  status: string;
  source: string | null;
  product_id: string | null;
  expires_at: string | null;
  synced_at: string | null;
  force_enabled: boolean;
};

export const getUserEntitlement = (userId: string) =>
  unwrap(apiFetch<Envelope<UserEntitlement>>(`${base(userId)}/entitlements`));

export const grantPremium = (userId: string, body: { days: number; reason: string }) =>
  unwrap(apiFetch<Envelope<UserEntitlement>>(`${base(userId)}/entitlements/grant`, json(body)));

export const revokePremium = (userId: string, body: { reason: string }) =>
  unwrap(apiFetch<Envelope<UserEntitlement>>(`${base(userId)}/entitlements/revoke`, json(body)));

/* ─── Shadow grading of Writing and Speaking ─── */

export type UserGradingSkill = {
  skill: string;
  graded: number;
  abstained: number;
  mean_score: number | null;
  pass_rate: number | null;
  last_graded_at: string | null;
};

export type UserGradingItem = {
  skill: string;
  graded_at: string | null;
  outcome: string;
  score: number | null;
  passed: boolean | null;
};

export type UserProductiveGrading = { retention_days: number; skills: UserGradingSkill[]; recent: UserGradingItem[] };

export const getUserProductiveGrading = (userId: string) =>
  unwrap(apiFetch<Envelope<UserProductiveGrading>>(`${base(userId)}/productive-grading`));

/* ─── Level exam ─── */

export type LevelExamSitting = {
  id: string;
  status: "in_progress" | "submitted" | "expired" | "excused";
  engine: string;
  from_level: string;
  result_level: string | null;
  levels: string[];
  started_at: string;
  submitted_at: string | null;
  excusable: boolean;
};

export type UserLevelExam = { retry_at: string | null; sittings: LevelExamSitting[] };

/** The server refuses a shorter reason (422). */
export const EXCUSE_MIN_REASON = 20;

export const getUserLevelExam = (userId: string) =>
  unwrap(apiFetch<Envelope<UserLevelExam>>(`${base(userId)}/level-exam`));

export const excuseLevelExamSitting = (userId: string, attemptId: string, reason: string) =>
  unwrap(
    apiFetch<Envelope<UserLevelExam>>(
      `${base(userId)}/level-exam/${encodeURIComponent(attemptId)}/excuse`,
      json({ reason }),
    ),
  );
