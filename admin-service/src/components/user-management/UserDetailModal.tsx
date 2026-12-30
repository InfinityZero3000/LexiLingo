/**
 * User Detail Modal
 * View and edit user information
 */
import { Dialog } from "../Dialog";
import { useConfirm } from "../ConfirmDialog";
import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { requestDone, requestKeyFor } from '../../lib/requestKeys';
import { BookOpen, Gem, ShoppingBag, UserRound } from 'lucide-react';
import {
  getUserDetail,
  updateUser,
  getUserActivity,
  getRoleLabel,
  ROLE_LABELS,
  type RoleSlug,
  type UserUpdateData as ApiUserUpdateData,
  giftToUser,
  type GiftRequest,
} from '../../lib/userManagementApi';
import { listCoursesAdmin, listShopItems } from '../../lib/adminApi';
import { usePermissions } from '../../lib/usePermissions';
import { getGemLimits } from '../../lib/gemLimitsApi';
import { getUserWallet } from '../../lib/userSupportApi';
import { getRoles } from '../../lib/rbacApi';
import { assignRole } from '../../lib/roleGrant';
import { UserWalletPanel } from './UserWalletPanel';
import { UserProductiveGradingPanel } from './UserProductiveGradingPanel';
import { UserPremiumPanel } from './UserPremiumPanel';
import { UserLevelExamPanel } from './UserLevelExamPanel';
import { useI18n } from '../../lib/i18n';
import { useAuth } from '../AuthProvider';
import { RangeField } from '../RangeField';

type UserUpdateData = ApiUserUpdateData;
type UserDetailView = Awaited<ReturnType<typeof getUserDetail>>;

interface UserDetailModalProps {
  userId: string;
  onClose: () => void;
}

export default function UserDetailModal({ userId, onClose }: UserDetailModalProps) {
  const { t, locale } = useI18n();
  const dateLocale = locale === 'vi' ? 'vi-VN' : 'en-US';
  const confirm = useConfirm();
  const { can } = usePermissions();
  const { role } = useAuth();
  const queryClient = useQueryClient();
  const [isEditing, setIsEditing] = useState(false);
  const [activeTab, setActiveTab] = useState<'info' | 'activity' | 'gift' | 'wallet' | 'premium' | 'grading' | 'levelExam'>('info');
  
  // Form state
  const [formData, setFormData] = useState<UserUpdateData>({});
  
  // Gifting Form states
  const [giftType, setGiftType] = useState<'gems' | 'course' | 'avatar' | 'shop_item'>('gems');
  const [selectedCourseId, setSelectedCourseId] = useState<string>('');
  const [selectedShopItemId, setSelectedShopItemId] = useState<string>('');
  const [amount, setAmount] = useState<number>(100);
  const [reason, setReason] = useState('');
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const GiftTypeIcon = {
    gems: Gem,
    course: BookOpen,
    avatar: UserRound,
    shop_item: ShoppingBag,
  }[giftType];

  // Queries
  const { data: user, isLoading, error, refetch } = useQuery<UserDetailView>({
    queryKey: ['user-detail', userId],
    queryFn: () => getUserDetail(userId) as Promise<UserDetailView>,
  });
  
  const { data: activities } = useQuery({
    queryKey: ['user-activity', userId],
    queryFn: () => getUserActivity(userId, 30),
    enabled: activeTab === 'activity',
  });

  // Gifting Queries
  const { data: coursesData, isLoading: isLoadingCourses } = useQuery({
    queryKey: ['admin-courses-list'],
    queryFn: () => listCoursesAdmin({ page_size: 100 }),
    enabled: activeTab === 'gift',
  });

  const { data: shopItemsData, isLoading: isLoadingShopItems } = useQuery({
    queryKey: ['admin-shop-items-list'],
    queryFn: () => listShopItems(true),
    enabled: activeTab === 'gift',
  });
  
  // Mutations
  const updateMutation = useMutation({
    mutationFn: (data: UserUpdateData) => updateUser(userId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['user-detail', userId] });
      queryClient.invalidateQueries({ queryKey: ['users'] });
      setIsEditing(false);
    },
  });
  
  const roleChangeMutation = useMutation({
    mutationFn: (slug: RoleSlug) => assignRole(userId, { slug }, confirm, t.roleGrant),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['user-detail', userId] });
      queryClient.invalidateQueries({ queryKey: ['users'] });
    },
  });
  
  // Custom roles join the built-in ones. If the list cannot be read, the built-ins still work.
  const { data: roles } = useQuery({ queryKey: ['rbac-roles'], queryFn: getRoles, retry: false, enabled: role === 'super_admin' });
  const roleOptions: [RoleSlug, string][] = [
    ...Object.entries(ROLE_LABELS),
    ...(Array.isArray(roles) ? roles : [])
      .filter((r) => r.is_active && !(r.slug in ROLE_LABELS))
      .map((r): [string, string] => [r.slug, r.name]),
  ];

  // Handlers
  const handleEdit = () => {
    if (user) {
      setFormData({
        display_name: user.display_name || '',
      });
      setIsEditing(true);
    }
  };
  
  const handleSave = () => {
    updateMutation.mutate(formData);
  };
  
  const handleRoleChange = async (slug: RoleSlug, label: string) => {
    const isSuper = slug === "super_admin";
    const ok = await confirm({
      message: t.userDetail.changeRoleConfirm.replace("{role}", label),
      confirmLabel: t.userDetail.changeRoleAction,
      danger: isSuper,
      // Granting Super Admin is the highest-risk change here: make the admin type it out.
      requireText: isSuper ? getRoleLabel(slug) : undefined,
    });
    if (ok) roleChangeMutation.mutate(slug);
  };

  const { data: gemLimits } = useQuery({
    queryKey: ['gem-limits'],
    queryFn: getGemLimits,
    enabled: activeTab === 'gift',
  });

  // Current balance, so the admin sees it while gifting instead of switching to the Wallet tab.
  const { data: giftWallet } = useQuery({
    queryKey: ['support-wallet', userId, 'gift-balance'],
    queryFn: () => getUserWallet(userId, 1, 0),
    enabled: activeTab === 'gift',
  });

  const giftMutation = useMutation({
    mutationFn: (payload: GiftRequest) => giftToUser(userId, payload, requestKeyFor(`gift:${userId}`, payload)),
    onSuccess: (res, payload) => {
      if (res.success) {
        requestDone(`gift:${userId}`, payload);
        setSuccessMessage(t.userDetail.giftSent.replace('{desc}', res.data?.gift_description || ''));
        setErrorMessage(null);
        queryClient.invalidateQueries({ queryKey: ['user-detail', userId] });
        queryClient.invalidateQueries({ queryKey: ['users'] });
        queryClient.invalidateQueries({ queryKey: ['gem-limits'] });
        queryClient.invalidateQueries({ queryKey: ['gem-grants'] });
        setReason('');
        setAmount(giftType === 'gems' ? 100 : 1);
        setSelectedCourseId('');
        setSelectedShopItemId('');
      } else {
        setErrorMessage(res.message || t.userDetail.giftFailed);
        setSuccessMessage(null);
      }
    },
    onError: (err: any) => {
      setErrorMessage(err?.message || t.userDetail.giftUnknownError);
      setSuccessMessage(null);
    }
  });

  const handleSendGift = (e: React.FormEvent) => {
    e.preventDefault();
    setSuccessMessage(null);
    setErrorMessage(null);

    if (reason.trim().length < 5) {
      setErrorMessage(t.userDetail.errGiftReason);
      return;
    }
    const payload: GiftRequest = {
      gift_type: giftType,
      reason: reason.trim(),
    };

    if (giftType === 'gems') {
      if (!amount || amount <= 0) {
        setErrorMessage(t.userDetail.errGemsPositive);
        return;
      }
      payload.amount = amount;
    } else if (giftType === 'course') {
      if (!selectedCourseId) {
        setErrorMessage(t.userDetail.errPickCourse);
        return;
      }
      payload.course_id = selectedCourseId;
    } else if (giftType === 'avatar') {
      if (!selectedShopItemId) {
        setErrorMessage(t.userDetail.errPickAvatar);
        return;
      }
      payload.shop_item_id = selectedShopItemId;
    } else if (giftType === 'shop_item') {
      if (!selectedShopItemId) {
        setErrorMessage(t.userDetail.errPickItem);
        return;
      }
      payload.shop_item_id = selectedShopItemId;
      payload.amount = amount;
    }

    giftMutation.mutate(payload);
  };

  const coursesList = coursesData?.data?.courses || [];
  const shopItemsList = shopItemsData?.data || [];
  const avatarsList = shopItemsList.filter(item => item.item_type === 'avatar');
  const consumablesList = shopItemsList.filter(item => item.item_type !== 'avatar');

  const amountMax = giftType === 'gems'
    ? Math.max(1, Math.min(gemLimits?.usage?.max_per_action ?? 1_000_000, gemLimits?.usage?.remaining_today ?? 1_000_000))
    : Math.max(1, gemLimits?.usage?.item_gift_max_qty ?? 100);
  const pickedName = (list: { id: string; name?: string; title?: string }[], id: string) => {
    const hit = list.find((x) => x.id === id);
    return hit?.name ?? hit?.title ?? '…';
  };
  const previewDesc =
    giftType === 'gems' ? `${amount} Gems`
    : giftType === 'course' ? t.authSession.giftCourse.replace("{name}", pickedName(coursesList, selectedCourseId))
    : giftType === 'avatar' ? `1x ${pickedName(avatarsList, selectedShopItemId)}`
    : `${amount}x ${pickedName(consumablesList, selectedShopItemId)}`;

  const switchTab = (tab: typeof activeTab) => {
    setActiveTab(tab);
    setSuccessMessage(null);
    setErrorMessage(null);
  };

  if (isLoading) {
    return (
      <Dialog onClose={onClose} maxWidth={400} style={{ textAlign: 'center' }}>
        <div className="spinner ud-spinner" />
        <p className="ud-note">{t.userDetail.loading}</p>
      </Dialog>
    );
  }

  if (error || !user) {
    return (
      <Dialog onClose={onClose} maxWidth={400} style={{ textAlign: 'center' }}>
        <p className="ud-error-text">
          {error instanceof Error ? error.message : t.userDetail.loadFailed}
        </p>
        <div className="ud-actions-center">
          <button className="ghost-button" onClick={() => refetch()}>{t.userDetail.retry}</button>
          <button className="ghost-button" onClick={onClose}>{t.common.close}</button>
        </div>
      </Dialog>
    );
  }

  const tabs = [
    { id: 'info', label: t.userDetail.tabInfo },
    { id: 'activity', label: t.userDetail.tabActivity },
    ...(can('gifts:grant') ? [{ id: 'gift' as const, label: t.userDetail.tabGift }] : []),
    { id: 'wallet', label: t.support.tabWallet },
    { id: 'premium', label: t.support.tabPremium },
    { id: 'grading', label: t.grading.user.tab },
    { id: 'levelExam', label: t.levelExamSupport.tab },
  ] as const;

  const roleStatusTone = user.role_level === 2 ? 'danger' : user.role_level === 1 ? 'warning' : 'info';
  const notSet = t.userDetail.notSet;

  return (
    <Dialog onClose={onClose} maxWidth={820}>
      <div className="ud-header">
        <div className="ud-identity">
          <div
            className="ud-avatar"
            aria-hidden="true"
            style={{ background: 'var(--accent, #FF4D00)', color: '#ffffff', borderRadius: '9999px' }}
          >
            {(user.display_name || user.email)[0].toUpperCase()}
          </div>
          <div>
            <h3 className="ud-name">{user.display_name || user.email.split('@')[0]}</h3>
            <span className="table-sub">{user.email}</span>
          </div>
        </div>
        <button
          onClick={onClose}
          className="icon-button ud-close"
          aria-label={t.common.close}
          style={{ borderRadius: '9999px' }}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
        </button>
      </div>

      <div
        className="tab-row ud-tabs"
        role="tablist"
        style={{
          background: 'var(--panel-soft-2, #f1f5f9)',
          padding: 4,
          borderRadius: '9999px',
          gap: 4,
        }}
      >
        {tabs.map((tab) => {
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              role="tab"
              aria-selected={isActive}
              onClick={() => switchTab(tab.id)}
              className={`tab ${isActive ? 'active' : ''}`}
              style={{
                borderRadius: '9999px',
                ...(isActive
                  ? { background: 'var(--accent, #FF4D00)', color: '#ffffff' }
                  : {}),
              }}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      <div className="ud-body">
        {activeTab === 'info' && (
          <div className="stack">
            <div className="card-grid ud-stats">
              <div
                className="panel-inner ud-stat"
                style={{ borderRadius: 16, background: 'var(--panel-soft-2, #f8fafc)' }}
              >
                <div className="stat-label">Total XP</div>
                <div className="ud-stat-value ud-stat-value--xp" style={{ color: 'var(--accent, #FF4D00)' }}>
                  {user.total_xp.toLocaleString()}
                </div>
              </div>
              <div
                className="panel-inner ud-stat"
                style={{ borderRadius: 16, background: 'var(--panel-soft-2, #f8fafc)' }}
              >
                <div className="stat-label">{t.userDetail.statStreak}</div>
                <div className="ud-stat-value ud-stat-value--streak" style={{ color: 'var(--accent-2, #FF7A00)' }}>
                  {user.streak_days ?? '—'}
                </div>
              </div>
              <div
                className="panel-inner ud-stat"
                style={{ borderRadius: 16, background: 'var(--panel-soft-2, #f8fafc)' }}
              >
                <div className="stat-label">{t.userDetail.statCourses}</div>
                <div className="ud-stat-value ud-stat-value--courses" style={{ color: 'var(--accent, #FF4D00)' }}>
                  {user.courses_completed}/{user.courses_enrolled}
                </div>
              </div>
              <div
                className="panel-inner ud-stat"
                style={{ borderRadius: 16, background: 'var(--panel-soft-2, #f8fafc)' }}
              >
                <div className="stat-label">{t.userDetail.statLessons}</div>
                <div className="ud-stat-value ud-stat-value--lessons">{user.lessons_completed}</div>
              </div>
            </div>

            <div className="panel-inner" style={{ borderRadius: 18 }}>
              <div className="ud-section-head">
                <h4 className="ud-section-title">{t.userDetail.personalInfo}</h4>
                {!isEditing && (
                  <button
                    onClick={handleEdit}
                    className="ghost-button small"
                    style={{ borderRadius: '9999px' }}
                  >
                    {t.userDetail.edit}
                  </button>
                )}
              </div>

              {isEditing ? (
                <div className="form">
                  <label>
                    {t.userDetail.displayName}
                    <input
                      type="text"
                      value={formData.display_name || ''}
                      onChange={(e) => setFormData({ ...formData, display_name: e.target.value })}
                    />
                  </label>
                  <div className="inline-actions inline-actions--end">
                    <button
                      onClick={() => setIsEditing(false)}
                      className="ghost-button small"
                      style={{ borderRadius: '9999px' }}
                    >
                      {t.common.cancel}
                    </button>
                    <button
                      onClick={handleSave}
                      disabled={updateMutation.isPending}
                      className="primary-button small"
                      style={{ borderRadius: '9999px' }}
                    >
                      {updateMutation.isPending ? t.userDetail.saving : t.userDetail.saveChanges}
                    </button>
                  </div>
                  {updateMutation.error && (
                    <div className="form-error" role="alert">{(updateMutation.error as Error).message}</div>
                  )}
                </div>
              ) : (
                <div className="mini-list">
                  <div className="pill-item">
                    <span className="table-sub">{t.userDetail.displayName}</span>
                    <span className="pill-title ud-value">{user.display_name || notSet}</span>
                  </div>
                </div>
              )}
            </div>

            <div className="panel-inner" style={{ borderRadius: 18 }}>
              <h4 className="ud-section-title">{t.userDetail.roleAndStatus}</h4>
              <div className="mini-list">
                <div className="pill-item">
                  <span className="table-sub">{t.userDetail.role}</span>
                  <span className={`status-pill ${roleStatusTone}`}>{getRoleLabel(user.role_slug)}</span>
                </div>
                <div className="pill-item">
                  <span className="table-sub">{t.userDetail.status}</span>
                  <span className={`status-pill ${user.is_active ? 'success' : 'neutral'}`}>
                    {user.is_active ? t.userDetail.statusActive : t.userDetail.statusPaused}
                  </span>
                </div>
                <div className="pill-item">
                  <span className="table-sub">{t.userDetail.joined}</span>
                  <span className="pill-title ud-value">{new Date(user.created_at).toLocaleDateString(dateLocale)}</span>
                </div>
                <div className="pill-item">
                  <span className="table-sub">{t.userDetail.lastLogin}</span>
                  <span className="pill-title ud-value">
                    {user.last_login ? new Date(user.last_login).toLocaleDateString(dateLocale) : t.userDetail.neverLoggedIn}
                  </span>
                </div>
              </div>

              {role === 'super_admin' && (
                <div className="ud-role-change">
                  <p className="ud-role-label">{t.userDetail.changeRole}</p>
                  <div className="action-group">
                    {roleOptions.map(([slug, label]) => (
                      <button
                        key={slug}
                        onClick={() => handleRoleChange(slug, label)}
                        disabled={user.role_slug === slug || roleChangeMutation.isPending}
                        className="mini-btn"
                        style={{ borderRadius: '9999px' }}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  {roleChangeMutation.error && (
                    <div className="form-error" role="alert">{(roleChangeMutation.error as Error).message}</div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {activeTab === 'wallet' && <UserWalletPanel userId={userId} />}
        {activeTab === 'premium' && <UserPremiumPanel userId={userId} />}
        {activeTab === 'grading' && <UserProductiveGradingPanel userId={userId} />}
        {activeTab === 'levelExam' && <UserLevelExamPanel userId={userId} canExcuse={can('users:update')} />}

        {activeTab === 'activity' && (
          <div className="stack stack--flush">
            {activities && activities.length > 0 ? (
              activities.map((activity, index) => (
                <div key={index} className="ud-activity" style={{ borderRadius: 16 }}>
                  <div
                    className="ud-activity-icon"
                    aria-hidden="true"
                    style={{
                      background: 'rgba(255, 77, 0, 0.1)',
                      color: 'var(--accent, #FF4D00)',
                      borderRadius: '9999px',
                    }}
                  >
                    {activity.activity_type === 'lesson_completed' ? 'L' : 'A'}
                  </div>
                  <div className="ud-activity-main">
                    <div className="table-title ud-value">{activity.description}</div>
                    <div className="ud-activity-meta">
                      <span>{new Date(activity.activity_date).toLocaleDateString(dateLocale)}</span>
                      {activity.xp_earned > 0 && (
                        <span
                          className="ud-activity-xp"
                          style={{
                            background: 'rgba(255, 122, 0, 0.12)',
                            color: 'var(--accent-2, #FF7A00)',
                            borderRadius: '9999px',
                            padding: '2px 8px',
                          }}
                        >
                          +{activity.xp_earned} XP
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              ))
            ) : (
              <div className="empty-state">
                <div className="empty-title">{t.userDetail.noActivity}</div>
                <div className="empty-description">{t.userDetail.noActivityDesc}</div>
              </div>
            )}
          </div>
        )}

        {activeTab === 'gift' && (
          <div className="stack">
            <div className="panel-inner" style={{ borderRadius: 18 }}>
              <h4 className="ud-section-title ud-section-title--spaced">{t.userDetail.giftTitle}</h4>
              {giftWallet && (
                <p className="ud-hint">{t.support.balance}: <strong>{giftWallet.balance.toLocaleString()}</strong></p>
              )}

              {successMessage && <div className="form-success" role="status">{successMessage}</div>}
              {errorMessage && <div className="form-error" role="alert">{errorMessage}</div>}

              <form onSubmit={handleSendGift} className="form ud-gift-form">
                <label className="ud-field">
                  {t.userDetail.giftType}
                  <div className="gift-type-select">
                    <GiftTypeIcon size={18} aria-hidden="true" />
                    <select
                      value={giftType}
                      onChange={(e) => {
                        const val = e.target.value as typeof giftType;
                        setGiftType(val);
                        setAmount(val === 'gems' ? 100 : 1);
                        setSuccessMessage(null);
                        setErrorMessage(null);
                      }}
                    >
                      <option value="gems">{t.userDetail.giftGems}</option>
                      <option value="course">{t.userDetail.giftCourse}</option>
                      <option value="avatar">{t.userDetail.giftAvatar}</option>
                      <option value="shop_item">{t.userDetail.giftItem}</option>
                    </select>
                  </div>
                </label>

                {giftType === 'course' && (
                  <label className="ud-field">
                    {t.userDetail.pickCourse}
                    {isLoadingCourses ? (
                      <span className="ud-hint">{t.userDetail.loadingCourses}</span>
                    ) : (
                      <select value={selectedCourseId} onChange={(e) => setSelectedCourseId(e.target.value)} required>
                        <option value="">{t.userDetail.pickCoursePlaceholder}</option>
                        {coursesList.map((course: any) => (
                          <option key={course.id} value={course.id}>
                            [{course.level}] {course.title}
                          </option>
                        ))}
                      </select>
                    )}
                  </label>
                )}

                {giftType === 'avatar' && (
                  <label className="ud-field">
                    {t.userDetail.pickAvatar}
                    {isLoadingShopItems ? (
                      <span className="ud-hint">{t.userDetail.loadingAvatars}</span>
                    ) : (
                      <select value={selectedShopItemId} onChange={(e) => setSelectedShopItemId(e.target.value)} required>
                        <option value="">{t.userDetail.pickAvatarPlaceholder}</option>
                        {avatarsList.map((item: any) => (
                          <option key={item.id} value={item.id}>
                            {item.name} ({item.price_gems} Gems)
                          </option>
                        ))}
                      </select>
                    )}
                  </label>
                )}

                {giftType === 'shop_item' && (
                  <label className="ud-field">
                    {t.userDetail.pickItem}
                    {isLoadingShopItems ? (
                      <span className="ud-hint">{t.userDetail.loadingItems}</span>
                    ) : (
                      <select value={selectedShopItemId} onChange={(e) => setSelectedShopItemId(e.target.value)} required>
                        <option value="">{t.userDetail.pickItemPlaceholder}</option>
                        {consumablesList.map((item: any) => (
                          <option key={item.id} value={item.id}>
                            {item.name} ({item.item_type})
                          </option>
                        ))}
                      </select>
                    )}
                  </label>
                )}

                {(giftType === 'gems' || giftType === 'shop_item') && (
                  <RangeField
                    label={giftType === 'gems' ? t.userDetail.amountGems : t.userDetail.amountItems}
                    value={amount}
                    min={1}
                    max={amountMax}
                    onChange={setAmount}
                    presets={giftType === 'gems' ? [100, 1000, 10000, 100000, 1000000] : [1, 5, 10, 50, 100]}
                  />
                )}

                <label className="ud-field">
                  {t.userDetail.giftReason}
                  <textarea
                    value={reason}
                    maxLength={300}
                    rows={3}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder={t.userDetail.giftReasonHint}
                    required
                    minLength={5}
                  />
                </label>
                <span className="ud-hint" aria-hidden="true">{reason.length}/300</span>

                <div className="gift-preview" aria-label={t.userDetail.giftPreview}>
                  <span className="ud-hint">{t.userDetail.giftPreview}</span>
                  <strong>{t.userDetail.giftPreviewTitle}</strong>
                  <p>{t.userDetail.giftPreviewBody.replace('{desc}', previewDesc).replace('{note}', reason.trim() || '…')}</p>
                </div>

                {gemLimits?.usage && (
                  <p className="text-muted" role="note">
                    {t.userDetail.giftLimits
                      .replace('{max}', gemLimits.usage.max_per_action.toLocaleString())
                      .replace('{left}', gemLimits.usage.remaining_today.toLocaleString())
                      .replace('{budget}', gemLimits.usage.daily_budget.toLocaleString())}
                  </p>
                )}

                <div className="ud-submit-row">
                  <button
                    type="submit"
                    className="primary-button"
                    disabled={giftMutation.isPending}
                    style={{ borderRadius: '9999px' }}
                  >
                    {giftMutation.isPending ? t.userDetail.sending : t.userDetail.sendGift}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>

      <div className="ud-footer">
        <button onClick={onClose} className="ghost-button small" style={{ borderRadius: '9999px' }}>
          {t.common.close}
        </button>
      </div>
    </Dialog>
  );
}
