import React from "react";
import { Navigate, Outlet } from "react-router-dom";
import { useAuth } from "./AuthProvider";
import { authStore } from "../lib/auth";
import { useI18n } from "../lib/i18n";

export const RequireAuth = () => {
  const { user, loading } = useAuth();
  const { t } = useI18n();

  if (loading) {
    return <div className="loading">{t.authSession.verifying}</div>;
  }

  if (!user || !authStore.accessToken) {
    return <Navigate to="/login" replace />;
  }

  return <Outlet />;
};
