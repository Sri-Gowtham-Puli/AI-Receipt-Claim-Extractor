import React from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowLeft, ArrowRight, Receipt } from "lucide-react";
import { useAuth } from "../context/AuthContext";

export function PublicNavbar() {
  const { user } = useAuth();
  const { pathname } = useLocation();
  const dashboardPath = user?.role === "admin" ? "/admin" : "/dashboard";

  const isOverview = pathname === "/" || pathname === "/overview" || pathname === "/welcome";
  const isAbout = pathname === "/about";

  return (
    <header className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-slate-200">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
        <Link to="/overview" className="flex items-center gap-2.5 shrink-0">
          <div className="w-9 h-9 rounded-lg bg-navy-800 flex items-center justify-center shadow-sm">
            <Receipt className="w-5 h-5 text-white" />
          </div>
          <div>
            <span className="text-sm sm:text-base font-bold text-navy-800 block leading-tight">
              Receipt &amp; Claim Extractor
            </span>
            <span className="text-[11px] text-slate-500 hidden sm:block">
              Enterprise Expense Automation
            </span>
          </div>
        </Link>

        <nav className="flex items-center gap-4 sm:gap-6 text-sm font-medium">
          <Link
            to="/overview"
            className={`transition-colors ${
              isOverview ? "text-blue-600 font-semibold" : "text-slate-600 hover:text-navy-800"
            }`}
          >
            Overview
          </Link>
          <Link
            to="/about"
            className={`transition-colors ${
              isAbout ? "text-blue-600 font-semibold" : "text-slate-600 hover:text-navy-800"
            }`}
          >
            About Us
          </Link>
          {user ? (
            <Link
              to={dashboardPath}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-xs sm:text-sm font-semibold shadow-sm transition-colors"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>Dashboard</span>
            </Link>
          ) : (
            <Link
              to="/login"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-navy-800 hover:bg-navy-700 text-white text-xs sm:text-sm font-semibold shadow-sm transition-colors"
            >
              <span>Login</span>
              <ArrowRight className="w-4 h-4" />
            </Link>
          )}
        </nav>
      </div>
    </header>
  );
}
