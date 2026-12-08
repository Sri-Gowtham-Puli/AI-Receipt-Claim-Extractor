import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ExternalLink, Loader2, XCircle } from "lucide-react";
import { claimsAPI, extractErrorMessage, verificationAPI } from "../services/api";
import { formatCurrency, StatusBadge } from "../components/StatusBadge";
import { useToast } from "../context/ToastContext";

export function VerificationCenterPage() {
  const { showToast } = useToast();
  const [issues, setIssues] = useState([]);
  const [rejectedClaims, setRejectedClaims] = useState([]);
  const [activeTab, setActiveTab] = useState("open");
  const [loading, setLoading] = useState(true);

  const loadData = async () => {
    setLoading(true);
    try {
      const params = {};
      if (activeTab === "open") params.resolved = false;
      if (activeTab === "resolved") params.resolved = true;

      const [issuesRes, rejectedRes] = await Promise.all([
        activeTab === "rejected"
          ? Promise.resolve({ data: [] })
          : verificationAPI.listIssues(params),
        claimsAPI.list({ claim_status: "Rejected", page: 1, page_size: 50 }),
      ]);
      setIssues(issuesRes.data || []);
      setRejectedClaims(rejectedRes.data?.items || []);
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to load verification data."), "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [activeTab]);

  const toggleIssue = async (issue) => {
    try {
      await verificationAPI.updateIssue(issue.id, !issue.resolved);
      showToast(issue.resolved ? "Issue reopened." : "Issue marked resolved.", "success");
      loadData();
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to update issue."), "error");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-navy-800">Verification Center</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Review rejected bills, missing fields, conflicting totals, AI-inferred purposes, and duplicate alerts.
          </p>
        </div>

        <div className="inline-flex flex-wrap rounded-lg border border-slate-200 bg-white p-1">
          {[
            { key: "open", label: "Open Issues" },
            { key: "rejected", label: `Rejected Bills (${rejectedClaims.length})` },
            { key: "resolved", label: "Resolved" },
            { key: "all", label: "All Issues" },
          ].map((tab) => (
            <button
              key={tab.key}
              onClick={() => setActiveTab(tab.key)}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-colors ${
                activeTab === tab.key
                  ? "bg-navy-800 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Rejected Bills Alert Section (always shown on Rejected tab; shown on Open tab when rejected bills exist) */}
      {(activeTab === "rejected" || (activeTab === "open" && rejectedClaims.length > 0)) && !loading && (
        <div className="bg-white rounded-xl border border-rose-200 shadow-sm overflow-hidden">
          <div className="px-5 py-3.5 bg-rose-50 border-b border-rose-200 flex items-center justify-between">
            <div className="flex items-center gap-2 text-rose-900 font-semibold text-sm">
              <XCircle className="w-4 h-4 text-rose-600" />
              <span>Rejected Bills Requiring Revision ({rejectedClaims.length})</span>
            </div>
          </div>

          {rejectedClaims.length === 0 ? (
            activeTab === "rejected" && (
              <div className="p-10 text-center">
                <CheckCircle2 className="w-9 h-9 text-emerald-500 mx-auto mb-2" />
                <p className="text-sm font-semibold text-slate-800">No rejected bills</p>
                <p className="text-xs text-slate-500 mt-1">
                  Any claim rejected by an administrator will appear here with its rejection reason.
                </p>
              </div>
            )
          ) : (
            <div className="divide-y divide-rose-100">
              {rejectedClaims.map((claim) => (
                <div
                  key={claim.id}
                  className="px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4 hover:bg-rose-50/30"
                >
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-semibold text-slate-900">
                        Claim #{claim.id} • {claim.merchant_name || "Unknown Merchant"}
                      </span>
                      <StatusBadge value={claim.claim_status} />
                      <StatusBadge value={claim.verification_status} />
                    </div>
                    <p className="text-xs text-slate-600 mt-1">
                      {claim.receipt_date || "No date"} • {claim.expense_category} •{" "}
                      <span className="font-semibold text-slate-900">
                        {formatCurrency(claim.total_amount, claim.currency)}
                      </span>
                      {claim.expense_purpose ? ` • ${claim.expense_purpose}` : ""}
                    </p>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <Link
                      to={`/claims/${claim.id}/review`}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-xs font-semibold"
                    >
                      <span>Edit &amp; Resubmit</span>
                      <ExternalLink className="w-3.5 h-3.5" />
                    </Link>
                    <Link
                      to={`/claims/${claim.id}`}
                      className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
                    >
                      View Details
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Verification Issues List */}
      {activeTab !== "rejected" && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          {loading ? (
            <div className="p-16 flex justify-center">
              <Loader2 className="w-7 h-7 animate-spin text-blue-600" />
            </div>
          ) : issues.length === 0 ? (
            <div className="p-12 text-center">
              <CheckCircle2 className="w-10 h-10 text-emerald-500 mx-auto mb-3" />
              <p className="text-sm font-semibold text-slate-800">
                {activeTab === "open" ? "Zero open field/AI verification issues!" : "No issues found"}
              </p>
              <p className="text-xs text-slate-500 mt-1">
                Uploaded receipts with missing fields, conflicts, or admin rejections appear here.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {issues.map((iss) => (
                <div
                  key={iss.id}
                  className="px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4 hover:bg-slate-50/70"
                >
                  <div className="flex items-start gap-3">
                    <AlertTriangle
                      className={`w-5 h-5 mt-0.5 shrink-0 ${
                        iss.resolved ? "text-emerald-500" : "text-amber-600"
                      }`}
                    />
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-sm font-semibold text-slate-900">
                          Claim #{iss.claim_id} • {iss.field_name.replace(/_/g, " ")}
                        </span>
                        <StatusBadge value={iss.severity} />
                        <span
                          className={`text-xs font-semibold ${
                            iss.resolved ? "text-emerald-700" : "text-amber-700"
                          }`}
                        >
                          {iss.resolved ? "Resolved" : "Needs Verification"}
                        </span>
                      </div>
                      <p className="text-sm text-slate-600 mt-0.5">{iss.issue_description}</p>
                      <p className="text-xs text-slate-400 mt-1">
                        Flagged {new Date(iss.created_at).toLocaleString()}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <Link
                      to={`/claims/${iss.claim_id}/review`}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
                    >
                      <span>Edit Claim</span>
                      <ExternalLink className="w-3.5 h-3.5" />
                    </Link>
                    <button
                      onClick={() => toggleIssue(iss)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${
                        iss.resolved
                          ? "border border-slate-300 text-slate-600 hover:bg-slate-100"
                          : "bg-emerald-600 hover:bg-emerald-700 text-white"
                      }`}
                    >
                      {iss.resolved ? "Reopen" : "Mark Resolved"}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
