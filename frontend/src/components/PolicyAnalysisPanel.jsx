import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  FileSearch,
  Info,
  Loader2,
  Scale,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { adminAPI, extractErrorMessage, policiesAPI } from "../services/api";
import { formatCurrency, StatusBadge } from "./StatusBadge";
import { useToast } from "../context/ToastContext";

const RECOMMENDATION_STYLES = {
  "Recommended for Approval": {
    box: "bg-emerald-50 border-emerald-200 text-emerald-900",
    icon: CheckCircle2,
    iconColor: "text-emerald-600",
  },
  "Recommended for Rejection": {
    box: "bg-rose-50 border-rose-200 text-rose-900",
    icon: ShieldAlert,
    iconColor: "text-rose-600",
  },
  "Requires Clarification": {
    box: "bg-amber-50 border-amber-200 text-amber-900",
    icon: AlertTriangle,
    iconColor: "text-amber-600",
  },
  "Requires Special Approval": {
    box: "bg-violet-50 border-violet-200 text-violet-900",
    icon: Scale,
    iconColor: "text-violet-600",
  },
  "Insufficient Policy Information": {
    box: "bg-slate-50 border-slate-300 text-slate-900",
    icon: Info,
    iconColor: "text-slate-600",
  },
};

export function PolicyAnalysisPanel({ claim, onClaimUpdated }) {
  const { showToast } = useToast();

  const [analysis, setAnalysis] = useState(null);
  const [availableCompanies, setAvailableCompanies] = useState([]);
  const [selectedCompany, setSelectedCompany] = useState("");
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [analyzing, setAnalyzing] = useState(false);
  const [decisionBusy, setDecisionBusy] = useState(false);
  const [adminComment, setAdminComment] = useState("");
  const [analysisError, setAnalysisError] = useState("");

  useEffect(() => {
    let active = true;
    setLoadingInitial(true);
    setAnalysisError("");
    Promise.all([
      policiesAPI.getClaimAnalysis(claim.id).catch(() => ({ data: null })),
      policiesAPI.list().catch(() => ({ data: [] })),
    ])
      .then(([analysisRes, policiesRes]) => {
        if (!active) return;
        const saved = analysisRes?.data || null;
        setAnalysis(saved);
        if (saved?.target_company) {
          setSelectedCompany(saved.target_company);
        }
        const names = Array.from(
          new Set(
            (policiesRes?.data || [])
              .filter((p) => p.processing_status === "indexed" && p.company_name)
              .map((p) => p.company_name)
          )
        ).sort();
        setAvailableCompanies(names);
      })
      .finally(() => {
        if (active) setLoadingInitial(false);
      });
    return () => {
      active = false;
    };
  }, [claim.id]);

  const handleAnalyze = async () => {
    setAnalyzing(true);
    setAnalysisError("");
    try {
      const res = await policiesAPI.analyzeClaim(claim.id, selectedCompany || null);
      setAnalysis(res.data);
      showToast(`Policy analysis completed: ${res.data.recommendation}`, "success");
    } catch (err) {
      const msg = extractErrorMessage(err, "Failed to analyze claim against company policies.");
      setAnalysisError(msg);
      showToast(msg, "error");
    } finally {
      setAnalyzing(false);
    }
  };

  const handleAdminDecision = async (action) => {
    setDecisionBusy(true);
    try {
      let res;
      if (action === "approve") {
        res = await adminAPI.approveClaim(claim.id, adminComment);
        showToast(`Claim #${claim.id} approved by administrator.`, "success");
      } else if (action === "reject") {
        res = await adminAPI.rejectClaim(claim.id, adminComment);
        showToast(`Claim #${claim.id} rejected by administrator.`, "info");
      } else {
        res = await adminAPI.requestCorrection(claim.id, adminComment);
        showToast(`Correction requested for Claim #${claim.id}.`, "info");
      }
      setAdminComment("");
      if (onClaimUpdated && res?.data) {
        onClaimUpdated(res.data);
      }
    } catch (err) {
      showToast(extractErrorMessage(err, "Failed to submit administrator decision."), "error");
    } finally {
      setDecisionBusy(false);
    }
  };

  const styleCfg =
    RECOMMENDATION_STYLES[analysis?.recommendation] ||
    RECOMMENDATION_STYLES["Insufficient Policy Information"];
  const RecIcon = styleCfg.icon;
  const excessPositive =
    analysis?.excess_amount !== null &&
    analysis?.excess_amount !== undefined &&
    Number(analysis.excess_amount) > 0;

  return (
    <div id="policy-verification-section" className="space-y-6">
      {/* RAG Policy Analysis Card */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-6 py-4 bg-slate-50/80 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-blue-600 text-white flex items-center justify-center shrink-0 mt-0.5">
              <FileSearch className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-navy-800">
                RAG Company Policy Verification
              </h2>
              <p className="text-xs text-slate-500">
                Retrieves applicable rules from uploaded company policy documents and verifies claim amounts, deadlines, and evidence.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0 no-print">
            {availableCompanies.length > 0 && (
              <select
                value={selectedCompany}
                onChange={(e) => setSelectedCompany(e.target.value)}
                aria-label="Company policy scope"
                className="px-3 py-2 rounded-lg border border-slate-300 bg-white text-xs font-medium text-slate-700"
              >
                <option value="">All Expense Policies (Auto)</option>
                {availableCompanies.map((comp) => (
                  <option key={comp} value={comp}>
                    {comp} Policies
                  </option>
                ))}
              </select>
            )}
            <Link
              to="/admin/policies"
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700"
            >
              <BookOpen className="w-3.5 h-3.5 text-blue-600" />
              <span>Policies</span>
            </Link>
            <button
              type="button"
              onClick={handleAnalyze}
              disabled={analyzing}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-navy-800 hover:bg-navy-900 text-white text-sm font-semibold shadow-sm disabled:opacity-60"
            >
              {analyzing ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Sparkles className="w-4 h-4" />
              )}
              <span>{analyzing ? "Analyzing Policy..." : "Analyze Against Company Policy"}</span>
            </button>
          </div>
        </div>

        <div className="p-6 space-y-5">
          {analysisError && (
            <div className="p-3.5 rounded-lg border border-rose-200 bg-rose-50 text-rose-800 text-sm flex items-start gap-2">
              <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
              <span>{analysisError}</span>
            </div>
          )}

          {loadingInitial ? (
            <div className="py-6 flex items-center justify-center text-slate-500 text-sm gap-2">
              <Loader2 className="w-4 h-4 animate-spin text-blue-600" />
              <span>Checking saved policy analysis...</span>
            </div>
          ) : !analysis ? (
            <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50/60 p-6 text-center">
              <p className="text-sm font-medium text-slate-800">
                No policy analysis has been run for this claim yet.
              </p>
              <p className="text-xs text-slate-500 mt-1">
                Click &ldquo;Analyze Against Company Policy&rdquo; to evaluate this claim against your uploaded policy documents.
              </p>
            </div>
          ) : (
            <div className="space-y-5">
              {/* Advisory Guardrail Notice */}
              <div className="px-3.5 py-2.5 rounded-lg bg-blue-50 border border-blue-200 text-xs text-blue-900 flex items-center justify-between gap-2 flex-wrap">
                <span className="font-medium">
                  AI Recommendation Only — This analysis is advisory and never automatically approves or rejects a claim.
                </span>
                <span className="text-blue-700">
                  Analyzed {new Date(analysis.analysis_date).toLocaleString()}
                </span>
              </div>

              {/* A. AI Recommendation */}
              <div className={`rounded-xl border p-4 ${styleCfg.box}`}>
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <RecIcon className={`w-5 h-5 shrink-0 ${styleCfg.iconColor}`} />
                    <div>
                      <p className="text-[11px] uppercase tracking-wider font-semibold opacity-75">
                        A. AI Recommendation (Advisory)
                      </p>
                      <p className="text-lg font-bold leading-tight mt-0.5">
                        {analysis.recommendation}
                      </p>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {analysis.special_approval_required && (
                      <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-violet-100 text-violet-800 border border-violet-300">
                        Special Approval Required
                      </span>
                    )}
                    {analysis.policy_conflict_detected && (
                      <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-900 border border-amber-300">
                        Conflicting Policy Rules
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* B. Policy Verification */}
              <div className="rounded-xl border border-slate-200 p-4 space-y-4">
                <h3 className="text-sm font-semibold text-navy-800 border-b border-slate-100 pb-2">
                  B. Policy Verification
                </h3>
                <dl className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 text-sm">
                  <div className="min-w-0">
                    <dt className="text-xs text-slate-500">Applicable Company Policy</dt>
                    <dd className="font-semibold text-slate-900 mt-0.5 break-words">
                      {analysis.applicable_policy || "No matching policy found"}
                    </dd>
                  </div>
                  <div className="min-w-0">
                    <dt className="text-xs text-slate-500">Policy Compliance Status</dt>
                    <dd className="font-semibold text-slate-900 mt-0.5 break-words">
                      {analysis.compliance_status}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Allowed Reimbursement Limit</dt>
                    <dd className="font-semibold text-slate-900 mt-0.5">
                      {analysis.allowed_limit !== null && analysis.allowed_limit !== undefined
                        ? formatCurrency(analysis.allowed_limit, analysis.currency)
                        : "Not specified in retrieved policy"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Actual Claimed Amount</dt>
                    <dd className="font-bold text-navy-800 mt-0.5">
                      {analysis.actual_claimed_amount !== null && analysis.actual_claimed_amount !== undefined
                        ? formatCurrency(analysis.actual_claimed_amount, analysis.currency)
                        : "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">OCR Extracted Amount</dt>
                    <dd className="font-medium text-slate-900 mt-0.5">
                      {analysis.ocr_extracted_amount !== null && analysis.ocr_extracted_amount !== undefined
                        ? formatCurrency(analysis.ocr_extracted_amount, analysis.currency)
                        : "Not detected"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Amount Exceeding Limit</dt>
                    <dd
                      className={`font-bold mt-0.5 ${
                        excessPositive ? "text-rose-600" : "text-emerald-700"
                      }`}
                    >
                      {analysis.excess_amount !== null && analysis.excess_amount !== undefined
                        ? excessPositive
                          ? `+${formatCurrency(analysis.excess_amount, analysis.currency)}`
                          : "Within Limit (0.00)"
                        : "—"}
                    </dd>
                  </div>
                </dl>

                {analysis.python_checks?.days_since_receipt !== null &&
                  analysis.python_checks?.days_since_receipt !== undefined && (
                    <div className="text-xs text-slate-600 bg-slate-50 border border-slate-200 rounded-lg px-3 py-2">
                      Submission Timing Check:{" "}
                      <span className="font-semibold text-slate-800">
                        {analysis.python_checks.days_since_receipt} day(s)
                      </span>{" "}
                      between receipt date and claim submission
                      {analysis.python_checks.deadline_exceeded ? (
                        <span className="text-rose-700 font-semibold">
                          {" "}
                          (exceeds policy deadline)
                        </span>
                      ) : null}
                      .
                    </div>
                  )}

                <div>
                  <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                    Violations Identified
                  </p>
                  {analysis.violations?.length > 0 ? (
                    <ul className="space-y-1.5">
                      {analysis.violations.map((v, idx) => (
                        <li
                          key={idx}
                          className="text-sm text-rose-800 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2 flex items-start gap-2"
                        >
                          <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                          <span>{v}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-sm text-emerald-700 flex items-center gap-1.5">
                      <CheckCircle2 className="w-4 h-4" />
                      <span>No policy violations identified.</span>
                    </p>
                  )}
                </div>
              </div>

              {/* C. Explanation */}
              <div className="rounded-xl border border-slate-200 p-4">
                <h3 className="text-sm font-semibold text-navy-800 mb-2">C. Explanation</h3>
                <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-line">
                  {analysis.explanation}
                </p>
              </div>

              {/* D. Supporting Evidence */}
              <div className="rounded-xl border border-slate-200 p-4 space-y-3">
                <h3 className="text-sm font-semibold text-navy-800">D. Supporting Evidence</h3>
                {analysis.policy_references?.length > 0 ? (
                  <div className="space-y-2.5">
                    {analysis.policy_references.map((ref, idx) => (
                      <div
                        key={idx}
                        className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-1.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {ref.company_name && (
                              <span className="px-2 py-0.5 rounded bg-blue-100 text-blue-800 text-[11px] font-semibold">
                                {ref.company_name}
                              </span>
                            )}
                            <p className="text-xs font-semibold text-navy-800">
                              {ref.document_name}
                              {ref.page_number ? ` • Page ${ref.page_number}` : ""}
                              {ref.section ? ` • ${ref.section}` : ""}
                            </p>
                          </div>
                          {ref.relevance_score !== null && ref.relevance_score !== undefined && (
                            <span className="text-[11px] font-medium text-slate-500">
                              Match score: {(Number(ref.relevance_score) * 100).toFixed(0)}%
                            </span>
                          )}
                        </div>
                        <blockquote className="text-xs text-slate-700 border-l-2 border-blue-400 pl-2.5 whitespace-pre-line">
                          {ref.excerpt}
                        </blockquote>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-slate-500">
                    No matching policy excerpts were retrieved from uploaded documents.
                  </p>
                )}
              </div>

              {/* E. Missing Information */}
              <div className="rounded-xl border border-slate-200 p-4">
                <h3 className="text-sm font-semibold text-navy-800 mb-2">
                  E. Missing Information
                </h3>
                {analysis.missing_information?.length > 0 ? (
                  <ul className="space-y-1.5">
                    {analysis.missing_information.map((m, idx) => (
                      <li
                        key={idx}
                        className="text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 flex items-start gap-2"
                      >
                        <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                        <span>{m}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-emerald-700 flex items-center gap-1.5">
                    <CheckCircle2 className="w-4 h-4" />
                    <span>All required supporting details and documents appear present.</span>
                  </p>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Distinct Admin Final Decision Card */}
      <div className="bg-white rounded-xl border-2 border-navy-200 p-6 shadow-sm space-y-4 no-print">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-100 pb-3">
          <div>
            <p className="text-[11px] uppercase tracking-wider font-semibold text-blue-700">
              Human Review Required
            </p>
            <h2 className="text-base font-semibold text-navy-800">Admin Final Decision</h2>
            <p className="text-xs text-slate-500">
              AI analysis provides recommendations only. Independently review evidence and submit your final decision below.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-xs text-slate-500">Current Status:</span>
            <StatusBadge value={claim.claim_status} />
          </div>
        </div>

        <div className="flex flex-col md:flex-row md:items-center gap-3">
          <input
            type="text"
            value={adminComment}
            onChange={(e) => setAdminComment(e.target.value)}
            placeholder="Optional administrator decision note or clarification request..."
            className="flex-1 px-3.5 py-2 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={decisionBusy}
              onClick={() => handleAdminDecision("approve")}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50"
            >
              <Check className="w-4 h-4" />
              <span>Approve</span>
            </button>
            <button
              type="button"
              disabled={decisionBusy}
              onClick={() => handleAdminDecision("correction")}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 text-sm font-semibold disabled:opacity-50"
            >
              <AlertTriangle className="w-4 h-4" />
              <span>Request Clarification</span>
            </button>
            <button
              type="button"
              disabled={decisionBusy}
              onClick={() => handleAdminDecision("reject")}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-sm font-semibold disabled:opacity-50"
            >
              <X className="w-4 h-4" />
              <span>Reject</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
