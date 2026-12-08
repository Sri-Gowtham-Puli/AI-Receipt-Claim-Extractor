import React, { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Receipt,
} from "lucide-react";
import { authAPI, extractErrorMessage } from "../services/api";
import { useToast } from "../context/ToastContext";

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { showToast } = useToast();

  const token = (searchParams.get("token") || "").trim();

  const [checking, setChecking] = useState(true);
  const [tokenValid, setTokenValid] = useState(false);
  const [tokenError, setTokenError] = useState("");

  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!token) {
      setChecking(false);
      setTokenValid(false);
      setTokenError("Password reset token is missing from the link.");
      return;
    }

    let active = true;
    setChecking(true);
    authAPI
      .validateResetToken(token)
      .then(() => {
        if (active) {
          setTokenValid(true);
          setTokenError("");
        }
      })
      .catch((err) => {
        if (active) {
          setTokenValid(false);
          setTokenError(
            extractErrorMessage(err, "Invalid, expired, or already used password reset link.")
          );
        }
      })
      .finally(() => {
        if (active) setChecking(false);
      });

    return () => {
      active = false;
    };
  }, [token]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");

    if (newPassword.length < 6) {
      setError("Password must be at least 6 characters long.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      await authAPI.resetPassword(token, newPassword);
      setDone(true);
      showToast("Password reset successful. Please sign in.", "success");
      setTimeout(() => {
        navigate("/login", { replace: true });
      }, 1800);
    } catch (err) {
      setError(extractErrorMessage(err, "Failed to reset password."));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-50 via-blue-50/40 to-slate-100 px-4 py-8 sm:px-6">
      <div className="w-full max-w-md bg-white rounded-2xl shadow-lg border border-slate-200 p-6 sm:p-8">
        <div className="flex items-center gap-3 mb-7">
          <div className="w-11 h-11 rounded-xl bg-navy-800 flex items-center justify-center shadow-sm shrink-0">
            <Receipt className="w-6 h-6 text-white" />
          </div>
          <div>
            <h1 className="text-lg sm:text-xl font-bold text-navy-800 leading-tight">
              Receipt &amp; Claim Extractor
            </h1>
            <p className="text-xs text-slate-500">Set a new account password</p>
          </div>
        </div>

        {checking ? (
          <div className="py-10 flex flex-col items-center justify-center text-slate-500 gap-2">
            <Loader2 className="w-6 h-6 animate-spin text-blue-600" />
            <span className="text-sm">Validating password reset link...</span>
          </div>
        ) : !tokenValid ? (
          <div className="space-y-5">
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 flex items-start gap-2.5">
              <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">Reset Link Unavailable</p>
                <p className="mt-1">{tokenError}</p>
              </div>
            </div>
            <Link
              to="/forgot-password"
              className="w-full flex items-center justify-center rounded-lg bg-navy-800 hover:bg-navy-700 text-white font-semibold py-2.5 text-sm shadow-sm transition-colors"
            >
              Request a New Reset Link
            </Link>
            <div className="text-center">
              <Link to="/login" className="text-sm font-semibold text-blue-600 hover:text-blue-700">
                Back to Sign In
              </Link>
            </div>
          </div>
        ) : done ? (
          <div className="space-y-5">
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900 flex items-start gap-2.5">
              <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">Password Reset Successful</p>
                <p className="mt-1 text-emerald-800">
                  Your password has been updated. Redirecting you to the login page...
                </p>
              </div>
            </div>
            <Link
              to="/login"
              className="w-full flex items-center justify-center rounded-lg bg-navy-800 hover:bg-navy-700 text-white font-semibold py-2.5 text-sm shadow-sm transition-colors"
            >
              Sign In Now
            </Link>
          </div>
        ) : (
          <>
            <div className="mb-6">
              <h2 className="text-lg font-semibold text-slate-900">Create a new password</h2>
              <p className="text-sm text-slate-500 mt-0.5">
                Enter and confirm your new password below.
              </p>
            </div>

            {error && (
              <div
                role="alert"
                className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-700"
              >
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label htmlFor="reset-password" className="block text-sm font-medium text-slate-700 mb-1.5">
                  New Password
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-3" />
                  <input
                    id="reset-password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    required
                    minLength={6}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="At least 6 characters"
                    className="w-full pl-10 pr-10 py-2.5 rounded-lg border border-slate-300 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    className="absolute right-3 top-2.5 text-slate-400 hover:text-slate-600 p-0.5"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                  >
                    {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              <div>
                <label htmlFor="reset-confirm-password" className="block text-sm font-medium text-slate-700 mb-1.5">
                  Confirm New Password
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-3" />
                  <input
                    id="reset-confirm-password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    required
                    minLength={6}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter your new password"
                    className="w-full pl-10 pr-3.5 py-2.5 rounded-lg border border-slate-300 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="w-full mt-2 flex items-center justify-center gap-2 rounded-lg bg-navy-800 hover:bg-navy-700 text-white font-semibold py-2.5 text-sm shadow-sm transition-colors disabled:opacity-60"
              >
                {submitting && <Loader2 className="w-4 h-4 animate-spin" />}
                <span>{submitting ? "Updating Password..." : "Reset Password"}</span>
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
}
