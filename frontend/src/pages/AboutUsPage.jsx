import React from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BarChart3,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  FileSearch,
  Layers,
  Mail,
  Receipt,
  ScanLine,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  UploadCloud,
  UserCircle,
  Zap,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { PublicNavbar } from "../components/PublicNavbar";
import aboutBannerImg from "../assets/illustrations/about-banner.webp";
import receiptScanningImg from "../assets/illustrations/receipt-scanning.webp";
import aiAutomationImg from "../assets/illustrations/ai-automation.webp";
import expenseApprovalImg from "../assets/illustrations/expense-approval.webp";
import financialAnalyticsImg from "../assets/illustrations/financial-analytics.webp";

const KEY_FEATURES = [
  {
    title: "Smart Receipt Scanning",
    description:
      "Upload digital or scanned receipts and invoices in seconds with automatic text reading and document preview.",
    icon: ScanLine,
  },
  {
    title: "AI-Powered Data Extraction",
    description:
      "Automatically captures merchant names, dates, receipt numbers, taxes, line items, and totals without manual typing.",
    icon: Sparkles,
  },
  {
    title: "Automated Expense Validation",
    description:
      "Detects missing details, inconsistent amounts, and potential duplicate receipts before claims reach reviewers.",
    icon: ShieldCheck,
  },
  {
    title: "Employee Claim Management",
    description:
      "Create, edit, verify, and submit reimbursement claims from a single organized workspace.",
    icon: ClipboardCheck,
  },
  {
    title: "Admin Approval Workflow",
    description:
      "Dedicated administrator review queue to approve, reject, or request corrections with clear audit comments.",
    icon: CheckCircle2,
  },
  {
    title: "Expense Analytics",
    description:
      "Interactive spending summaries, category breakdowns, and exportable expense reports for financial visibility.",
    icon: BarChart3,
  },
  {
    title: "Claim Status Tracking",
    description:
      "Real-time visibility into every stage of a claim—from draft and verification through final reimbursement approval.",
    icon: TrendingUp,
  },
];

const WHY_CHOOSE_CARDS = [
  {
    title: "Faster Receipt Processing",
    description:
      "Turn paper bills and digital invoices into structured expense claims in moments instead of minutes.",
    icon: Zap,
  },
  {
    title: "Reduced Manual Data Entry",
    description:
      "Eliminate repetitive form filling so employees can focus on high-value work rather than paperwork.",
    icon: Layers,
  },
  {
    title: "Improved Expense Accuracy",
    description:
      "Automated verification highlights missing or mismatched figures early to prevent costly reimbursement errors.",
    icon: ShieldCheck,
  },
  {
    title: "Transparent Claim Tracking",
    description:
      "Employees and reviewers stay aligned with clear statuses, issue alerts, and complete review history.",
    icon: FileSearch,
  },
  {
    title: "Simplified Approval Process",
    description:
      "Reviewers get clean summaries, original receipt previews, and one-click approval or correction actions.",
    icon: CheckCircle2,
  },
  {
    title: "Convenient Expense Management",
    description:
      "Manage uploads, claims, verification, and downloadable reports from any desktop or mobile browser.",
    icon: Clock,
  },
];

const WORKFLOW_STEPS = [
  { step: "1", title: "Receipt Upload", icon: UploadCloud, detail: "Submit receipt images or documents." },
  { step: "2", title: "Text Extraction", icon: ScanLine, detail: "Read printed and digital bill text." },
  { step: "3", title: "AI Processing", icon: Sparkles, detail: "Structure key expense details." },
  { step: "4", title: "Validation", icon: ShieldCheck, detail: "Check missing fields and duplicates." },
  { step: "5", title: "Admin Review", icon: ClipboardCheck, detail: "Approve, reject, or request edits." },
  { step: "6", title: "Claim Status", icon: CheckCircle2, detail: "Track final reimbursement outcome." },
];

const VISUAL_HIGHLIGHTS = [
  {
    title: "Receipt Upload & Scanning",
    description: "Seamless drag-and-drop intake with clear document preview and fast text reading.",
    image: receiptScanningImg,
    alt: "Smart receipt scanning illustration showing a paper receipt scanned into structured cards",
  },
  {
    title: "AI Data Extraction",
    description: "Structured identification of merchants, dates, categories, taxes, and totals.",
    image: aiAutomationImg,
    alt: "AI automation illustration transforming receipt details into organized expense fields",
  },
  {
    title: "Expense Approval",
    description: "Streamlined reviewer workflow with verification checks and audit-ready decisions.",
    image: expenseApprovalImg,
    alt: "Expense approval illustration with reviewer card, verification shield, and approval badge",
  },
  {
    title: "Financial Analytics",
    description: "Clear visual trends across monthly spending, categories, and claim statuses.",
    image: financialAnalyticsImg,
    alt: "Financial analytics illustration showing expense charts and exportable report icon",
  },
];

const TEAM_PLACEHOLDERS = [
  { name: "Team Member 1", role: "Project Lead (Editable Placeholder)" },
  { name: "Team Member 2", role: "Product & Experience (Editable Placeholder)" },
  { name: "Team Member 3", role: "Operations & Quality (Editable Placeholder)" },
];

export function AboutUsPage() {
  const { user } = useAuth();
  const dashboardPath = user?.role === "admin" ? "/admin" : "/dashboard";

  return (
    <div className="min-h-screen flex flex-col bg-slate-50 text-slate-800">
      <PublicNavbar />

      <main className="flex-1">
        {/* 1. Hero Section */}
        <section className="bg-gradient-to-br from-white via-slate-50 to-blue-50/50 border-b border-slate-200">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 lg:py-16 grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
            <div className="lg:col-span-6 space-y-5">
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-xs font-semibold">
                <Sparkles className="w-3.5 h-3.5" />
                <span>Intelligent Expense Operations</span>
              </span>
              <h1 className="text-3xl sm:text-4xl lg:text-5xl font-bold text-navy-800 tracking-tight">
                About Our Platform
              </h1>
              <p className="text-lg sm:text-xl font-medium text-blue-700">
                Simplifying Expense Management with AI
              </p>
              <p className="text-sm sm:text-base text-slate-600 leading-relaxed max-w-xl">
                Built for modern teams, Receipt and Claim Extractor transforms everyday receipts and
                invoices into verified, audit-ready expense claims—helping employees submit faster
                and helping administrators review with complete confidence.
              </p>
              <div className="flex flex-wrap items-center gap-3 pt-1">
                {user ? (
                  <Link
                    to={dashboardPath}
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-sm font-semibold shadow-sm transition-colors"
                  >
                    <span>Return to Workspace</span>
                    <ArrowRight className="w-4 h-4" />
                  </Link>
                ) : (
                  <>
                    <Link
                      to="/login"
                      className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-sm font-semibold shadow-sm transition-colors"
                    >
                      <span>Sign In</span>
                      <ArrowRight className="w-4 h-4" />
                    </Link>
                    <Link
                      to="/register"
                      className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-sm font-semibold transition-colors"
                    >
                      <span>Create Employee Account</span>
                    </Link>
                  </>
                )}
              </div>
            </div>

            <div className="lg:col-span-6">
              <div className="rounded-2xl overflow-hidden border border-slate-200 bg-white shadow-md">
                <img
                  src={aboutBannerImg}
                  alt="Business and finance professionals collaborating around an intelligent expense management workspace"
                  className="w-full h-auto object-cover aspect-[16/9]"
                  loading="eager"
                />
              </div>
            </div>
          </div>
        </section>

        {/* 2 & 3. About the Project & Our Mission */}
        <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 lg:py-16">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-sm hover:shadow-md transition-shadow">
              <div className="w-11 h-11 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center mb-4">
                <Receipt className="w-5 h-5" />
              </div>
              <h2 className="text-xl font-bold text-navy-800 mb-3">About the Project</h2>
              <p className="text-sm sm:text-base text-slate-600 leading-relaxed">
                Entering expense details manually from paper bills and digital invoices is slow and
                prone to mistakes. Our platform streamlines the entire reimbursement lifecycle by
                automatically reading uploaded receipts, extracting essential billing fields,
                flagging missing or duplicate details, and guiding every claim cleanly through
                employee verification and administrator approval.
              </p>
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-sm hover:shadow-md transition-shadow">
              <div className="w-11 h-11 rounded-xl bg-navy-50 text-navy-800 flex items-center justify-center mb-4">
                <TrendingUp className="w-5 h-5" />
              </div>
              <h2 className="text-xl font-bold text-navy-800 mb-3">Our Mission</h2>
              <p className="text-sm sm:text-base text-slate-600 leading-relaxed">
                Our mission is to eliminate repetitive manual work, elevate financial data accuracy,
                and make reimbursement workflows effortless and transparent for both employees and
                finance administrators. By combining automated validation with clear human
                oversight, organizations save time while maintaining trustworthy expense records.
              </p>
            </div>
          </div>
        </section>

        {/* Visual Feature Showcase */}
        <section className="bg-white border-y border-slate-200 py-12 lg:py-16">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center max-w-2xl mx-auto mb-10">
              <h2 className="text-2xl sm:text-3xl font-bold text-navy-800">
                Built for Every Stage of Expense Management
              </h2>
              <p className="text-sm sm:text-base text-slate-500 mt-2">
                Purpose-built visual workflows from receipt capture to executive reporting.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
              {VISUAL_HIGHLIGHTS.map((item) => (
                <div
                  key={item.title}
                  className="bg-slate-50 rounded-2xl border border-slate-200 overflow-hidden hover:shadow-md hover:-translate-y-0.5 transition-all flex flex-col"
                >
                  <div className="bg-white p-3 border-b border-slate-100">
                    <img
                      src={item.image}
                      alt={item.alt}
                      className="w-full h-40 object-contain rounded-lg"
                      loading="lazy"
                    />
                  </div>
                  <div className="p-5 flex-1">
                    <h3 className="text-base font-semibold text-navy-800">{item.title}</h3>
                    <p className="text-xs sm:text-sm text-slate-600 mt-1.5 leading-relaxed">
                      {item.description}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* 4. Key Features */}
        <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 lg:py-16">
          <div className="text-center max-w-2xl mx-auto mb-10">
            <h2 className="text-2xl sm:text-3xl font-bold text-navy-800">Key Features</h2>
            <p className="text-sm sm:text-base text-slate-500 mt-2">
              Everything employees and administrators need to handle expense claims accurately.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
            {KEY_FEATURES.map((feat) => {
              const Icon = feat.icon;
              return (
                <div
                  key={feat.title}
                  className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm hover:shadow-md hover:border-blue-200 transition-all"
                >
                  <div className="w-10 h-10 rounded-lg bg-blue-50 text-blue-600 flex items-center justify-center mb-4">
                    <Icon className="w-5 h-5" />
                  </div>
                  <h3 className="text-base font-semibold text-navy-800">{feat.title}</h3>
                  <p className="text-sm text-slate-600 mt-1.5 leading-relaxed">{feat.description}</p>
                </div>
              );
            })}
          </div>
        </section>

        {/* 5. Why Choose Our Platform? */}
        <section className="bg-navy-800 text-white py-12 lg:py-16">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center max-w-2xl mx-auto mb-10">
              <h2 className="text-2xl sm:text-3xl font-bold">Why Choose Our Platform?</h2>
              <p className="text-sm sm:text-base text-slate-300 mt-2">
                Designed to bring speed, clarity, and reliability to every reimbursement cycle.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
              {WHY_CHOOSE_CARDS.map((card) => {
                const Icon = card.icon;
                return (
                  <div
                    key={card.title}
                    className="rounded-xl bg-navy-700/70 border border-navy-600 p-6 hover:bg-navy-700 transition-colors"
                  >
                    <div className="w-10 h-10 rounded-lg bg-blue-600/20 text-blue-300 flex items-center justify-center mb-3.5">
                      <Icon className="w-5 h-5" />
                    </div>
                    <h3 className="text-base font-semibold text-white">{card.title}</h3>
                    <p className="text-sm text-slate-300 mt-1.5 leading-relaxed">
                      {card.description}
                    </p>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        {/* 6. How It Works */}
        <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 lg:py-16">
          <div className="text-center max-w-2xl mx-auto mb-10">
            <h2 className="text-2xl sm:text-3xl font-bold text-navy-800">How It Works</h2>
            <p className="text-sm sm:text-base text-slate-500 mt-2">
              A clear, six-step workflow from document upload to final claim resolution.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
            {WORKFLOW_STEPS.map((item, idx) => {
              const Icon = item.icon;
              return (
                <div
                  key={item.title}
                  className="relative bg-white rounded-xl border border-slate-200 p-5 text-center shadow-sm hover:shadow-md transition-shadow"
                >
                  <span className="inline-flex items-center justify-center w-7 h-7 rounded-full bg-navy-800 text-white text-xs font-bold mb-3">
                    {item.step}
                  </span>
                  <div className="w-10 h-10 rounded-lg bg-blue-50 text-blue-600 flex items-center justify-center mx-auto mb-3">
                    <Icon className="w-5 h-5" />
                  </div>
                  <h3 className="text-sm font-semibold text-navy-800">{item.title}</h3>
                  <p className="text-xs text-slate-500 mt-1 leading-relaxed">{item.detail}</p>
                  {idx < WORKFLOW_STEPS.length - 1 && (
                    <ArrowRight className="hidden lg:block w-4 h-4 text-blue-400 absolute -right-3 top-1/2 -translate-y-1/2 z-10 bg-slate-50 rounded-full" />
                  )}
                </div>
              );
            })}
          </div>
        </section>

        {/* 7. Optional Project Team (Editable Placeholders) */}
        <section className="bg-white border-t border-slate-200 py-12 lg:py-16">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center max-w-2xl mx-auto mb-10">
              <h2 className="text-2xl sm:text-3xl font-bold text-navy-800">Project Team</h2>
              <p className="text-sm text-slate-500 mt-2">
                Customize these placeholders with your organization or project team details.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-6 max-w-4xl mx-auto">
              {TEAM_PLACEHOLDERS.map((member) => (
                <div
                  key={member.name}
                  className="rounded-xl border border-slate-200 bg-slate-50 p-6 text-center hover:shadow-sm transition-shadow"
                >
                  <div className="w-14 h-14 rounded-full bg-navy-100 text-navy-800 flex items-center justify-center mx-auto mb-3">
                    <UserCircle className="w-8 h-8" />
                  </div>
                  <h3 className="text-base font-semibold text-navy-800">{member.name}</h3>
                  <p className="text-xs text-slate-500 mt-1">{member.role}</p>
                </div>
              ))}
            </div>
          </div>
        </section>
      </main>

      {/* 8. Footer */}
      <footer className="bg-navy-900 text-slate-300 border-t border-navy-800">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-sm">
          <div className="flex items-center gap-2.5">
            <Receipt className="w-5 h-5 text-blue-400" />
            <span className="font-semibold text-white">Receipt and Claim Extractor</span>
          </div>

          <div className="flex flex-wrap items-center gap-5 text-xs sm:text-sm">
            <Link to="/overview" className="hover:text-white transition-colors">
              Overview
            </Link>
            <Link to="/about" className="hover:text-white transition-colors">
              About Us
            </Link>
            {user ? (
              <Link to={dashboardPath} className="hover:text-white transition-colors">
                Dashboard
              </Link>
            ) : (
              <Link to="/login" className="hover:text-white transition-colors">
                Login
              </Link>
            )}
          </div>

          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Mail className="w-4 h-4 text-blue-400" />
            <span>Support contact configurable in workspace settings</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
