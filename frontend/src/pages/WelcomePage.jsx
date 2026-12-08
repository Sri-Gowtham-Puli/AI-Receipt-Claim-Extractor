import React from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BarChart3,
  CheckCircle2,
  ClipboardCheck,
  Receipt,
  ScanLine,
  ShieldCheck,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { PublicNavbar } from "../components/PublicNavbar";
import heroImg from "../assets/illustrations/hero-expense-management.webp";
import receiptScanningImg from "../assets/illustrations/receipt-scanning.webp";
import aiAutomationImg from "../assets/illustrations/ai-automation.webp";
import expenseApprovalImg from "../assets/illustrations/expense-approval.webp";
import financialAnalyticsImg from "../assets/illustrations/financial-analytics.webp";

const FEATURE_SECTIONS = [
  {
    title: "Receipt Upload & Scanning",
    description:
      "Drag and drop single or multiple receipts and invoices. Automatic visual preview and text scanning turn cluttered paper bills into readable digital records.",
    image: receiptScanningImg,
    alt: "Receipt upload and smart scanning illustration",
    icon: ScanLine,
  },
  {
    title: "AI Data Extraction",
    description:
      "Automatically extract merchant names, dates, receipt numbers, line items, taxes, and totals while clearly flagging uncertain fields for review.",
    image: aiAutomationImg,
    alt: "AI-powered expense data extraction and automation visual",
    icon: Sparkles,
  },
  {
    title: "Expense Approval Workflow",
    description:
      "Reviewers inspect claims alongside original receipt previews, resolve verification alerts or duplicate warnings, and approve or request edits in one place.",
    image: expenseApprovalImg,
    alt: "Expense claim review and approval illustration",
    icon: ShieldCheck,
  },
  {
    title: "Financial Analytics & Reporting",
    description:
      "Track monthly expense trends, category breakdowns, and claim approval statuses with downloadable summaries ready for accounting.",
    image: financialAnalyticsImg,
    alt: "Financial analytics and expense reporting illustration",
    icon: BarChart3,
  },
];

const HOW_IT_WORKS_STEPS = [
  { step: "1", title: "Receipt Upload", icon: UploadCloud, detail: "Upload images or PDF bills." },
  { step: "2", title: "Text Extraction", icon: ScanLine, detail: "Read printed & digital text." },
  { step: "3", title: "AI Processing", icon: Sparkles, detail: "Capture structured claim fields." },
  { step: "4", title: "Validation", icon: ShieldCheck, detail: "Flag missing fields & duplicates." },
  { step: "5", title: "Admin Review", icon: ClipboardCheck, detail: "Approve, reject, or request edits." },
  { step: "6", title: "Claim Status", icon: CheckCircle2, detail: "Track reimbursement updates." },
];

export function WelcomePage() {
  const { user } = useAuth();
  const dashboardPath = user?.role === "admin" ? "/admin" : "/dashboard";

  return (
    <div className="min-h-screen flex flex-col bg-slate-50 text-slate-800">
      <PublicNavbar />

      <main className="flex-1">
        {/* Hero Section */}
        <section className="bg-gradient-to-br from-white via-slate-50 to-blue-50/40 border-b border-slate-200">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 lg:py-20 grid grid-cols-1 lg:grid-cols-12 gap-10 items-center">
            <div className="lg:col-span-6 space-y-5">
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-xs font-semibold">
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>Automated Receipt &amp; Expense Processing</span>
              </span>
              <h1 className="text-3xl sm:text-4xl lg:text-5xl font-bold text-navy-800 tracking-tight leading-tight">
                Smarter Receipt Capture &amp; Claim Approvals
              </h1>
              <p className="text-sm sm:text-base text-slate-600 leading-relaxed max-w-xl">
                Upload receipts and invoices, automatically extract and validate expense fields,
                detect duplicates early, and streamline administrator approvals in one clean
                enterprise workspace.
              </p>
              <div className="flex flex-wrap items-center gap-3 pt-1">
                {user ? (
                  <Link
                    to={dashboardPath}
                    className="inline-flex items-center gap-2 px-6 py-3 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-sm font-semibold shadow-sm transition-colors"
                  >
                    <span>Open Dashboard</span>
                    <ArrowRight className="w-4 h-4" />
                  </Link>
                ) : (
                  <>
                    <Link
                      to="/login"
                      className="inline-flex items-center gap-2 px-6 py-3 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-sm font-semibold shadow-sm transition-colors"
                    >
                      <span>Get Started / Login</span>
                      <ArrowRight className="w-4 h-4" />
                    </Link>
                    <Link
                      to="/about"
                      className="inline-flex items-center gap-2 px-5 py-3 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-sm font-semibold transition-colors"
                    >
                      <span>About Us</span>
                    </Link>
                  </>
                )}
              </div>
            </div>

            <div className="lg:col-span-6">
              <div className="rounded-2xl overflow-hidden border border-slate-200 bg-white shadow-lg">
                <img
                  src={heroImg}
                  alt="Enterprise expense management dashboard hero illustration with receipts and approved claims"
                  className="w-full h-auto object-cover aspect-[16/9]"
                  loading="eager"
                />
              </div>
            </div>
          </div>
        </section>

        {/* Main Application Features */}
        <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 lg:py-16 space-y-10">
          <div className="text-center max-w-2xl mx-auto">
            <h2 className="text-2xl sm:text-3xl font-bold text-navy-800">
              End-to-End Expense Intelligence
            </h2>
            <p className="text-sm sm:text-base text-slate-500 mt-2">
              Designed for accuracy from receipt upload through final reimbursement analytics.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {FEATURE_SECTIONS.map((sec) => {
              const Icon = sec.icon;
              return (
                <div
                  key={sec.title}
                  className="bg-white rounded-2xl border border-slate-200 overflow-hidden shadow-sm hover:shadow-md transition-all flex flex-col"
                >
                  <div className="bg-slate-50 p-4 border-b border-slate-100">
                    <img
                      src={sec.image}
                      alt={sec.alt}
                      className="w-full h-48 object-contain rounded-lg"
                      loading="lazy"
                    />
                  </div>
                  <div className="p-6 flex-1">
                    <div className="flex items-center gap-2.5 mb-2">
                      <div className="w-8 h-8 rounded-lg bg-blue-50 text-blue-600 flex items-center justify-center">
                        <Icon className="w-4 h-4" />
                      </div>
                      <h3 className="text-lg font-semibold text-navy-800">{sec.title}</h3>
                    </div>
                    <p className="text-sm text-slate-600 leading-relaxed">{sec.description}</p>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* How the System Works */}
        <section className="bg-white border-t border-slate-200 py-12 lg:py-16">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center max-w-2xl mx-auto mb-10">
              <h2 className="text-2xl sm:text-3xl font-bold text-navy-800">How the System Works</h2>
              <p className="text-sm sm:text-base text-slate-500 mt-2">
                Six guided stages from uploading a receipt to approved reimbursement.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
              {HOW_IT_WORKS_STEPS.map((item, idx) => {
                const Icon = item.icon;
                return (
                  <div
                    key={item.title}
                    className="relative bg-slate-50 rounded-xl border border-slate-200 p-5 text-center hover:bg-white hover:shadow-md transition-all"
                  >
                    <span className="inline-flex items-center justify-center w-7 h-7 rounded-full bg-navy-800 text-white text-xs font-bold mb-3">
                      {item.step}
                    </span>
                    <div className="w-10 h-10 rounded-lg bg-blue-50 text-blue-600 flex items-center justify-center mx-auto mb-3">
                      <Icon className="w-5 h-5" />
                    </div>
                    <h3 className="text-sm font-semibold text-navy-800">{item.title}</h3>
                    <p className="text-xs text-slate-500 mt-1 leading-relaxed">{item.detail}</p>
                    {idx < HOW_IT_WORKS_STEPS.length - 1 && (
                      <ArrowRight className="hidden lg:block w-4 h-4 text-blue-400 absolute -right-3 top-1/2 -translate-y-1/2 z-10 bg-white rounded-full" />
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      </main>

      <footer className="bg-navy-900 text-slate-300 border-t border-navy-800 py-6">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs sm:text-sm">
          <div className="flex items-center gap-2">
            <Receipt className="w-4 h-4 text-blue-400" />
            <span className="font-semibold text-white">Receipt and Claim Extractor</span>
          </div>
          <div className="flex items-center gap-5">
            <Link to="/overview" className="hover:text-white transition-colors">
              Overview
            </Link>
            <Link to="/about" className="hover:text-white transition-colors">
              About Us
            </Link>
            <Link to={user ? dashboardPath : "/login"} className="hover:text-white transition-colors">
              {user ? "Dashboard" : "Login"}
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
