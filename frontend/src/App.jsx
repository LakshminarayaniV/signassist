import React from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import Layout from "./components/Layout";
import LoginPage from "./pages/LoginPage";
import RegisterPage from "./pages/RegisterPage";
import VerifyEmailPage from "./pages/VerifyEmailPage";
import ForgotPasswordPage from "./pages/ForgotPasswordPage";
import ResetPasswordPage from "./pages/ResetPasswordPage";
import PrivacyPage from "./pages/PrivacyPage";
import TermsPage from "./pages/TermsPage";
import LandingPage from "./pages/LandingPage";
import DesktopAppPage from "./pages/DesktopAppPage";
import TutorialsPage from "./pages/TutorialsPage";
import DashboardPage from "./pages/DashboardPage";
import GesturesPage from "./pages/GesturesPage";
import DevicesPage from "./pages/DevicesPage";
import ModelsPage from "./pages/ModelsPage";
import GetStartedPage from "./pages/GetStartedPage";
import ActivityHistoryPage from "./pages/ActivityHistoryPage";
import ProfileSettingsPage from "./pages/ProfileSettingsPage";

function ProtectedRoutes() {
  const { isAuthenticated } = useAuth();

  if (!isAuthenticated) {
    return (
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/home" element={<LandingPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/verify-email" element={<VerifyEmailPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />
        <Route path="/desktop-app" element={<DesktopAppPage />} />
        <Route path="/download" element={<DesktopAppPage />} />
        <Route path="/tutorials" element={<TutorialsPage />} />
        <Route path="*" element={<LandingPage />} />
      </Routes>
    );
  }

  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/get-started" element={<GetStartedPage />} />
        <Route path="/gestures" element={<GesturesPage />} />
        <Route path="/activities" element={<ActivityHistoryPage />} />
        <Route path="/history" element={<ActivityHistoryPage />} />
        <Route path="/devices" element={<DevicesPage />} />
        <Route path="/models" element={<ModelsPage />} />
        <Route path="/desktop-app" element={<DesktopAppPage />} />
        <Route path="/download" element={<DesktopAppPage />} />
        <Route path="/profile" element={<ProfileSettingsPage />} />
        <Route path="/settings" element={<ProfileSettingsPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export function AppContent() {
  return <ProtectedRoutes />;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppContent />
      </BrowserRouter>
    </AuthProvider>
  );
}
