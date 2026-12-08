import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  CheckCircle2,
  Clock,
  Edit3,
  Loader2,
  Printer,
  Send,
  ShieldCheck,
} from "lucide-react";
import { claimsAPI, extractErrorMessage, verificationAPI } from "../services/api";
import { formatCurrency, StatusBadge } from "../components/StatusBadge";
import { ReceiptPreview } from "../components/ReceiptPreview";
import { PolicyAnalysisPanel } from "../components/PolicyAnalysisPanel";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";

export function ClaimDetailPage() {
  const { id } = useParams();
  const { user } = useAuth();
  const { showToast } = useToast();
  const isAdmin = user?.role === "admin";

  const [claim, setClaim] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const fetchClaim = () => {
    setLoading(true);
    claimsAPI
      .get(id)
      .then((res) => setClaim(res.data))
      .catch((err) => setError(extractErrorMessage(err, "Failed to load claim.")))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    fetchClaim();
  }, [id]);

  const handleVerify = async () => {
    setBusy(true);
    try {
      const res = await verificationAPI.verifyClaim(id, {
        comments: "Manually verified from claim detail view.",
        mark_verified: true,
        resolve_all_issues: true,
      });
      setClaim(res.data);
      showToast("Claim marked as verified.", "success");
    } catch (err) {
      showToast(extractErrorMessage(err, "Verification failed."), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async () => {
    setBusy(true);
    try {
      const res = await claimsAPI.submit(id);
      setClaim(res.data);
      showToast(`Claim submitted (${res.data.claim_status}).`, "success");
    } catch (err) {
      showToast(extractErrorMessage(err, "Submit failed."), "error");
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }

  if (!claim) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-rose-700 text-sm">
        {error || "Claim not found."}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-2xl font-bold text-navy-800">
              Claim #{claim.id} — {claim.merchant_name || "Unassigned Merchant"}
            </h1>
            <StatusBadge value={claim.claim_status} />
            <StatusBadge value={claim.verification_status} />
          </div>
          <p className="text-sm text-slate-500 mt-0.5">
            {claim.receipt_uid ? `Receipt ${claim.receipt_uid} • ` : ""}
            Created {new Date(claim.created_at).toLocaleString()}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 no-print">
          <button
            onClick={() => window.print()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-sm font-medium text-slate-700"
          >
            <Printer className="w-4 h-4" />
            <span>Print Summary</span>
          </button>
          <Link
            to={`/claims/${claim.id}/review`}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-sm font-medium text-slate-700"
          >
            <Edit3 className="w-4 h-4" />
            <span>Edit Fields</span>
          </Link>
          {claim.verification_status !== "VERIFIED" && (
            <button
              onClick={handleVerify}
              disabled={busy}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold disabled:opacity-60"
            >
              <ShieldCheck className="w-4 h-4" />
              <span>Mark Verified</span>
            </button>
          )}
          {(claim.claim_status === "Draft" || claim.claim_status === "Rejected") && (
            <button
              onClick={handleSubmit}
              disabled={busy}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-60"
            >
              <Send className="w-4 h-4" />
              <span>{claim.claim_status === "Rejected" ? "Resubmit Claim" : "Submit Claim"}</span>
            </button>
          )}
        </div>
      </div>

      {isAdmin && (
        <PolicyAnalysisPanel
          claim={claim}
          onClaimUpdated={(updatedClaim) => setClaim(updatedClaim)}
        />
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 space-y-6">
          {/* Core Claim Metadata */}
          <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm">
            <h2 className="text-base font-semibold text-navy-800 border-b border-slate-100 pb-3 mb-4">
              Expense Details
            </h2>
            <dl className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
              <div>
                <dt className="text-xs text-slate-500">Merchant / Vendor</dt>
                <dd className="font-semibold text-slate-900 mt-0.5">{claim.merchant_name || "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Receipt Number</dt>
                <dd className="font-medium text-slate-900 mt-0.5">{claim.receipt_number || "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Receipt Date</dt>
                <dd className="font-medium text-slate-900 mt-0.5">{claim.receipt_date || "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Expense Category</dt>
                <dd className="font-medium text-slate-900 mt-0.5">{claim.expense_category}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Total Amount</dt>
                <dd className="text-lg font-bold text-navy-800 mt-0.5">
                  {formatCurrency(claim.total_amount, claim.currency)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Tax Amount</dt>
                <dd className="font-medium text-slate-900 mt-0.5">
                  {claim.tax_amount != null ? formatCurrency(claim.tax_amount, claim.currency) : "—"}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Payment Method</dt>
                <dd className="font-medium text-slate-900 mt-0.5">{claim.payment_method || "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Claimant</dt>
                <dd className="font-medium text-slate-900 mt-0.5">{claim.user_name || claim.user_email}</dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="text-xs text-slate-500">
                  Expense Purpose {claim.purpose_inferred && <span className="text-blue-600">(AI-Inferred)</span>}
                </dt>
                <dd className="font-medium text-slate-900 mt-0.5">{claim.expense_purpose || "—"}</dd>
              </div>
            </dl>
          </div>

          {/* Verification Issues */}
          <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm">
            <h2 className="text-base font-semibold text-navy-800 mb-3">Verification Issues</h2>
            {claim.verification_issues?.length ? (
              <div className="space-y-2.5">
                {claim.verification_issues.map((iss) => (
                  <div
                    key={iss.id}
                    className={`flex items-start justify-between gap-3 p-3 rounded-lg border text-sm ${
                      iss.resolved
                        ? "bg-emerald-50/60 border-emerald-200 text-emerald-900"
                        : "bg-amber-50 border-amber-200 text-amber-900"
                    }`}
                  >
                    <div>
                      <p className="font-semibold">
                        {iss.field_name}{" "}
                        <StatusBadge value={iss.severity} />
                      </p>
                      <p className="text-xs mt-0.5">{iss.issue_description}</p>
                    </div>
                    <span className="text-xs font-semibold shrink-0">
                      {iss.resolved ? "Resolved" : "Open"}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="flex items-center gap-2 text-sm text-emerald-700">
                <CheckCircle2 className="w-4 h-4" />
                <span>No verification issues detected.</span>
              </div>
            )}
          </div>

          {/* Audit History */}
          <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm">
            <h2 className="text-base font-semibold text-navy-800 mb-4">Claim Audit History</h2>
            {claim.history?.length ? (
              <div className="space-y-3">
                {claim.history.map((h) => (
                  <div key={h.id} className="flex items-start gap-3 text-sm border-l-2 border-blue-200 pl-3.5 py-0.5">
                    <Clock className="w-4 h-4 text-blue-600 mt-0.5 shrink-0" />
                    <div>
                      <p className="font-semibold text-slate-900">
                        {h.action}{" "}
                        <span className="font-normal text-xs text-slate-500">
                          by {h.performer_name || "System"} • {new Date(h.created_at).toLocaleString()}
                        </span>
                      </p>
                      {h.comments && <p className="text-xs text-slate-600 mt-0.5">{h.comments}</p>}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-slate-500">No history events recorded.</p>
            )}
          </div>
        </div>

        {/* Receipt Document & OCR */}
        <div className="lg:col-span-5 space-y-6">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
            <h2 className="text-base font-semibold text-navy-800 mb-3">Attached Receipt</h2>
            <ReceiptPreview
              receiptId={claim.receipt_id}
              mimeType={claim.receipt?.mime_type}
              filename={claim.receipt?.original_filename}
              className="h-96"
            />
          </div>

          {claim.receipt?.ocr_text && (
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <h2 className="text-base font-semibold text-navy-800 mb-2">Preserved OCR Text</h2>
              <pre className="bg-slate-50 border border-slate-200 rounded-lg p-3 text-xs font-mono text-slate-700 whitespace-pre-wrap max-h-64 overflow-auto">
                {claim.receipt.ocr_text}
              </pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
