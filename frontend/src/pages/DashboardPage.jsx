import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  CopyCheck,
  FileText,
  IndianRupee,
  Loader2,
  Plus,
  Receipt,
  UploadCloud,
  XCircle,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { claimsAPI, extractErrorMessage, reportsAPI } from "../services/api";
import { formatCurrency, StatusBadge } from "../components/StatusBadge";
import { useAuth } from "../context/AuthContext";
import receiptScanningImg from "../assets/illustrations/receipt-scanning.webp";
import aiAutomationImg from "../assets/illustrations/ai-automation.webp";
import expenseApprovalImg from "../assets/illustrations/expense-approval.webp";
import financialAnalyticsImg from "../assets/illustrations/financial-analytics.webp";

const CHART_COLORS = ["#0f2942", "#2563eb", "#0ea5e9", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#64748b"];

export function DashboardPage() {
  const { user } = useAuth();
  const [summary, setSummary] = useState(null);
  const [recentClaims, setRecentClaims] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    setLoading(true);
    Promise.all([reportsAPI.summary(), claimsAPI.list({ page: 1, page_size: 6 })])
      .then(([sumRes, claimsRes]) => {
        setSummary(sumRes.data);
        setRecentClaims(claimsRes.data.items || []);
      })
      .catch((err) => setError(extractErrorMessage(err, "Failed to load dashboard data.")))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-rose-700 text-sm">
        {error}
      </div>
    );
  }

  const kpis = [
    {
      label: "Receipts Uploaded",
      value: summary?.total_receipts ?? 0,
      icon: Receipt,
      tone: "bg-blue-50 text-blue-700",
    },
    {
      label: "Total Expense Amount",
      value: formatCurrency(summary?.total_expense_amount ?? 0, "INR"),
      icon: IndianRupee,
      tone: "bg-navy-50 text-navy-800",
    },
    {
      label: "Claims Submitted",
      value: summary?.total_claims_submitted ?? 0,
      icon: FileText,
      tone: "bg-sky-50 text-sky-700",
    },
    {
      label: "Approved Claims",
      value: summary?.approved_claims ?? 0,
      icon: CheckCircle2,
      tone: "bg-emerald-50 text-emerald-700",
    },
    {
      label: "Pending Verification",
      value: summary?.pending_verification ?? 0,
      icon: Clock,
      tone: "bg-amber-50 text-amber-700",
    },
    {
      label: "Rejected Claims",
      value: summary?.rejected_claims ?? 0,
      icon: XCircle,
      tone: "bg-rose-50 text-rose-700",
    },
    {
      label: "Missing Info Issues",
      value: summary?.missing_information_count ?? 0,
      icon: AlertTriangle,
      tone: "bg-orange-50 text-orange-700",
    },
    {
      label: "Duplicate Flags",
      value: summary?.duplicate_receipt_count ?? 0,
      icon: CopyCheck,
      tone: "bg-purple-50 text-purple-700",
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-navy-800">
            Welcome, {user?.name}
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Real-time overview of uploaded receipts, AI extractions, and claim approvals.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Link
            to="/claims"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-sm font-medium text-slate-700"
          >
            <Plus className="w-4 h-4" />
            <span>View Claims</span>
          </Link>
          <Link
            to="/upload"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold shadow-sm"
          >
            <UploadCloud className="w-4 h-4" />
            <span>Upload Receipt</span>
          </Link>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        {kpis.map((kpi) => {
          const Icon = kpi.icon;
          return (
            <div
              key={kpi.label}
              className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm flex items-center justify-between"
            >
              <div>
                <p className="text-xs font-medium text-slate-500 uppercase tracking-wide">
                  {kpi.label}
                </p>
                <p className="text-2xl font-bold text-slate-900 mt-1.5">{kpi.value}</p>
              </div>
              <div className={`w-11 h-11 rounded-xl flex items-center justify-center ${kpi.tone}`}>
                <Icon className="w-5 h-5" />
              </div>
            </div>
          );
        })}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="text-base font-semibold text-navy-800 mb-4">Monthly Expense Totals</h2>
          {summary?.monthly_expenses?.length ? (
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={summary.monthly_expenses}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="month" tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar dataKey="amount" fill="#2563eb" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-64 flex items-center justify-center text-sm text-slate-400">
              Upload and extract receipts to see monthly expense trends.
            </div>
          )}
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="text-base font-semibold text-navy-800 mb-4">Category Distribution</h2>
          {summary?.category_distribution?.length ? (
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={summary.category_distribution}
                    dataKey="amount"
                    nameKey="category"
                    innerRadius={48}
                    outerRadius={82}
                    paddingAngle={3}
                  >
                    {summary.category_distribution.map((entry, idx) => (
                      <Cell key={entry.category} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-64 flex items-center justify-center text-sm text-slate-400">
              No categorized expenses yet.
            </div>
          )}
        </div>
      </div>

      {/* Recent Claims Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h2 className="text-base font-semibold text-navy-800">Recent Expense Claims</h2>
          <Link to="/claims" className="text-sm font-medium text-blue-600 hover:text-blue-700">
            View all →
          </Link>
        </div>

        {recentClaims.length === 0 ? (
          <div className="p-10 text-center">
            <Receipt className="w-10 h-10 text-slate-300 mx-auto mb-3" />
            <p className="text-sm font-medium text-slate-700">No claims recorded yet</p>
            <p className="text-xs text-slate-500 mt-1 mb-4">
              Upload a receipt image or PDF to run OCR and AI extraction.
            </p>
            <Link
              to="/upload"
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-navy-800 text-white text-sm font-medium"
            >
              <UploadCloud className="w-4 h-4" />
              Upload First Receipt
            </Link>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
                <tr>
                  <th className="px-5 py-3">Merchant</th>
                  <th className="px-5 py-3">Date</th>
                  <th className="px-5 py-3">Category</th>
                  <th className="px-5 py-3">Amount</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Verification</th>
                  <th className="px-5 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {recentClaims.map((claim) => (
                  <tr key={claim.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3.5 font-medium text-slate-900">
                      {claim.merchant_name || <span className="text-slate-400 italic">Missing merchant</span>}
                    </td>
                    <td className="px-5 py-3.5 text-slate-600">
                      {claim.receipt_date || "—"}
                    </td>
                    <td className="px-5 py-3.5 text-slate-600">{claim.expense_category}</td>
                    <td className="px-5 py-3.5 font-semibold text-slate-900">
                      {formatCurrency(claim.total_amount, claim.currency)}
                    </td>
                    <td className="px-5 py-3.5">
                      <StatusBadge value={claim.claim_status} />
                    </td>
                    <td className="px-5 py-3.5">
                      <StatusBadge value={claim.verification_status} />
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <Link
                        to={`/claims/${claim.id}`}
                        className="text-blue-600 hover:text-blue-700 font-medium"
                      >
                        Inspect
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Visual Platform Workflow Highlights */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 className="text-base font-semibold text-navy-800">Automated Expense Workflow</h2>
            <p className="text-xs text-slate-500">Quick visual access to scanning, extraction, verification, and analytics.</p>
          </div>
          <Link to="/about" className="text-xs font-semibold text-blue-600 hover:text-blue-700">
            About Our Platform →
          </Link>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[
            {
              title: "1. Receipt Scanning",
              desc: "Upload JPG, PNG, or PDF bills",
              img: receiptScanningImg,
              alt: "Receipt upload and smart scanning illustration",
              to: "/upload",
            },
            {
              title: "2. AI Extraction",
              desc: "Automatic merchant & amount capture",
              img: aiAutomationImg,
              alt: "AI-powered data extraction illustration",
              to: "/claims",
            },
            {
              title: "3. Smart Verification",
              desc: "Catch missing fields & duplicates",
              img: expenseApprovalImg,
              alt: "Expense approval and verification illustration",
              to: "/verification",
            },
            {
              title: "4. Expense Analytics",
              desc: "Interactive trends & CSV/PDF exports",
              img: financialAnalyticsImg,
              alt: "Financial analytics illustration",
              to: "/reports",
            },
          ].map((card) => (
            <Link
              key={card.title}
              to={card.to}
              className="group rounded-xl border border-slate-200 bg-slate-50/70 hover:bg-white hover:border-blue-300 hover:shadow-sm transition-all p-3 flex flex-col"
            >
              <img
                src={card.img}
                alt={card.alt}
                className="w-full h-28 object-contain rounded-lg bg-white border border-slate-100 p-1.5 mb-3"
                loading="lazy"
              />
              <p className="text-sm font-semibold text-navy-800 group-hover:text-blue-600">
                {card.title}
              </p>
              <p className="text-xs text-slate-500 mt-0.5">{card.desc}</p>
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}
