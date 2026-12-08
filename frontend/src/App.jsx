import React from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ToastProvider } from "./context/ToastContext";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { DashboardLayout } from "./layouts/DashboardLayout";
import { WelcomePage } from "./pages/WelcomePage";
import { AboutUsPage } from "./pages/AboutUsPage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { ResetPasswordPage } from "./pages/ResetPasswordPage";
import { UpdatePasswordPage } from "./pages/UpdatePasswordPage";
import { DashboardPage } from "./pages/DashboardPage";
import { UploadReceiptPage } from "./pages/UploadReceiptPage";
import { ReceiptProcessingPage } from "./pages/ReceiptProcessingPage";
import { ExtractedReviewPage } from "./pages/ExtractedReviewPage";
import { ClaimsListPage } from "./pages/ClaimsListPage";
import { ClaimDetailPage } from "./pages/ClaimDetailPage";
import { VerificationCenterPage } from "./pages/VerificationCenterPage";
import { ReportsPage } from "./pages/ReportsPage";
import { ProfilePage } from "./pages/ProfilePage";
import { AdminPage } from "./pages/AdminPage";
import { CompanyPoliciesPage } from "./pages/CompanyPoliciesPage";

function RootLandingOrDashboard() {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }
  if (user) {
    return <Navigate to={user.role === "admin" ? "/admin" : "/dashboard"} replace />;
  }
  return <WelcomePage />;
}

export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<RootLandingOrDashboard />} />
            <Route path="/overview" element={<WelcomePage />} />
            <Route path="/welcome" element={<WelcomePage />} />
            <Route path="/about" element={<AboutUsPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/update-password" element={<UpdatePasswordPage />} />
            <Route path="/forgot-password" element={<Navigate to="/update-password" replace />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />

            <Route
              element={
                <ProtectedRoute>
                  <DashboardLayout />
                </ProtectedRoute>
              }
            >
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/upload" element={<UploadReceiptPage />} />
              <Route path="/receipts/:id/process" element={<ReceiptProcessingPage />} />
              <Route path="/claims/:id/review" element={<ExtractedReviewPage />} />
              <Route path="/claims" element={<ClaimsListPage />} />
              <Route path="/claims/:id" element={<ClaimDetailPage />} />
              <Route path="/verification" element={<VerificationCenterPage />} />
              <Route path="/reports" element={<ReportsPage />} />
              <Route path="/profile" element={<ProfilePage />} />
              <Route
                path="/admin"
                element={
                  <ProtectedRoute adminOnly>
                    <AdminPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/admin/policies"
                element={
                  <ProtectedRoute adminOnly>
                    <CompanyPoliciesPage />
                  </ProtectedRoute>
                }
              />
            </Route>

            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </AuthProvider>
  );
}
