import React, { useEffect, useRef, useState } from "react";
import { Bot, Loader2, MessageSquare, RotateCcw, Send, Sparkles, User, X } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { chatbotAPI, extractErrorMessage } from "../services/api";

const DEFAULT_EMPLOYEE_SUGGESTIONS = [
  "How many claims have I submitted?",
  "What is my total claimed amount?",
  "What is the status of my latest claim?",
  "Which of my claims are still awaiting approval?",
];

const DEFAULT_ADMIN_SUGGESTIONS = [
  "How many employees are registered?",
  "How many claims are pending?",
  "What is the total approved amount?",
  "Which employees have submitted the most claims?",
];

export function ExpenseChatbot() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";

  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [suggestions, setSuggestions] = useState(() =>
    isAdmin ? DEFAULT_ADMIN_SUGGESTIONS : DEFAULT_EMPLOYEE_SUGGESTIONS
  );
  const [messages, setMessages] = useState([]);

  const endRef = useRef(null);

  const buildWelcomeMessage = () => ({
    id: `welcome-${Date.now()}`,
    sender: "assistant",
    text: isAdmin
      ? `Hello ${user?.name || "Admin"}! I am AI Expense Assistant. Ask me about registered employees, overall claim counts, pending approvals, or employee expense summaries.`
      : `Hello ${user?.name || "there"}! I am AI Expense Assistant. Ask me about your submitted claims, pending approvals, approved reimbursements, or recent expenses.`,
  });

  // Reset conversation and fetch role-specific suggestions when user changes
  useEffect(() => {
    if (!user) return;
    setMessages([buildWelcomeMessage()]);
    setError("");
    setSuggestions(isAdmin ? DEFAULT_ADMIN_SUGGESTIONS : DEFAULT_EMPLOYEE_SUGGESTIONS);

    chatbotAPI
      .suggestions()
      .then((res) => {
        if (Array.isArray(res.data?.suggested_questions) && res.data.suggested_questions.length > 0) {
          setSuggestions(res.data.suggested_questions);
        }
      })
      .catch(() => {
        // Keep role defaults if suggestions lookup fails
      });
  }, [user?.id, user?.role]);

  useEffect(() => {
    if (open) {
      endRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, loading, open]);

  const sendQuestion = async (rawText) => {
    const question = (rawText ?? input).trim();
    if (!question || loading) return;

    setError("");
    setInput("");
    const userMsg = {
      id: `user-${Date.now()}-${Math.random()}`,
      sender: "user",
      text: question,
    };
    setMessages((prev) => [...prev, userMsg]);
    setLoading(true);

    try {
      const res = await chatbotAPI.chat(question);
      const assistantMsg = {
        id: `bot-${Date.now()}-${Math.random()}`,
        sender: "assistant",
        text: res.data?.answer || "No response received.",
      };
      setMessages((prev) => [...prev, assistantMsg]);
      if (Array.isArray(res.data?.suggested_questions) && res.data.suggested_questions.length > 0) {
        setSuggestions(res.data.suggested_questions);
      }
    } catch (err) {
      const msg = extractErrorMessage(
        err,
        "Unable to reach AI Expense Assistant right now. Please try again."
      );
      setError(msg);
    } finally {
      setLoading(false);
    }
  };

  const handleClearChat = () => {
    setError("");
    setMessages([buildWelcomeMessage()]);
  };

  if (!user) return null;

  return (
    <div className="fixed bottom-4 right-4 sm:bottom-6 sm:right-6 z-40 no-print flex flex-col items-end">
      {open && (
        <div
          role="dialog"
          aria-label="AI Expense Assistant"
          className="mb-3 w-[calc(100vw-2rem)] sm:w-96 h-[72vh] max-h-[560px] bg-white rounded-2xl border border-slate-200 shadow-2xl flex flex-col overflow-hidden"
        >
          {/* Header */}
          <div className="bg-navy-800 text-white px-4 py-3.5 flex items-center justify-between shrink-0">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center shrink-0">
                <Bot className="w-4 h-4 text-white" />
              </div>
              <div className="min-w-0">
                <p className="text-sm font-semibold truncate">AI Expense Assistant</p>
                <p className="text-[11px] text-blue-200 capitalize">{user.role} Mode • Live DB</p>
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={handleClearChat}
                title="Clear Chat"
                aria-label="Clear Chat"
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs text-slate-200 hover:bg-navy-700 hover:text-white transition-colors"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Clear</span>
              </button>
              <button
                type="button"
                onClick={() => setOpen(false)}
                title="Close Assistant"
                aria-label="Close Assistant"
                className="p-1 rounded-md text-slate-200 hover:bg-navy-700 hover:text-white transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-slate-50/70">
            {messages.map((m) => {
              const isUser = m.sender === "user";
              return (
                <div
                  key={m.id}
                  className={`flex items-start gap-2 ${isUser ? "justify-end" : "justify-start"}`}
                >
                  {!isUser && (
                    <div className="w-7 h-7 rounded-full bg-navy-800 text-white flex items-center justify-center shrink-0 mt-0.5">
                      <Bot className="w-3.5 h-3.5" />
                    </div>
                  )}
                  <div
                    className={`max-w-[82%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-line shadow-sm ${
                      isUser
                        ? "bg-blue-600 text-white rounded-br-sm"
                        : "bg-white border border-slate-200 text-slate-800 rounded-bl-sm"
                    }`}
                  >
                    {m.text}
                  </div>
                  {isUser && (
                    <div className="w-7 h-7 rounded-full bg-blue-100 text-blue-700 flex items-center justify-center shrink-0 mt-0.5">
                      <User className="w-3.5 h-3.5" />
                    </div>
                  )}
                </div>
              );
            })}

            {loading && (
              <div className="flex items-center gap-2 text-xs text-slate-500">
                <div className="w-7 h-7 rounded-full bg-navy-800 text-white flex items-center justify-center shrink-0">
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                </div>
                <div className="bg-white border border-slate-200 rounded-2xl px-3.5 py-2 text-slate-600">
                  Querying database and preparing answer...
                </div>
              </div>
            )}

            {error && (
              <div
                role="alert"
                className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700"
              >
                {error}
              </div>
            )}

            <div ref={endRef} />
          </div>

          {/* Suggested Questions */}
          {suggestions.length > 0 && (
            <div className="px-3 py-2 bg-white border-t border-slate-200 shrink-0">
              <div className="flex items-center gap-1 text-[11px] font-medium text-slate-400 mb-1.5">
                <Sparkles className="w-3 h-3 text-blue-600" />
                <span>Suggested questions</span>
              </div>
              <div className="flex gap-1.5 overflow-x-auto pb-1">
                {suggestions.map((q) => (
                  <button
                    key={q}
                    type="button"
                    disabled={loading}
                    onClick={() => sendQuestion(q)}
                    className="shrink-0 text-xs px-2.5 py-1 rounded-full border border-slate-200 bg-slate-50 hover:bg-blue-50 hover:border-blue-200 hover:text-blue-700 text-slate-700 transition-colors disabled:opacity-50"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Input Bar */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendQuestion();
            }}
            className="p-3 bg-white border-t border-slate-200 flex items-center gap-2 shrink-0"
          >
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask about claims or expenses..."
              aria-label="Ask AI Expense Assistant"
              disabled={loading}
              className="flex-1 px-3 py-2 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:bg-slate-50"
            />
            <button
              type="submit"
              disabled={loading || !input.trim()}
              aria-label="Send message"
              className="inline-flex items-center justify-center w-9 h-9 rounded-lg bg-navy-800 hover:bg-navy-700 text-white transition-colors disabled:opacity-50 shrink-0"
            >
              {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
            </button>
          </form>
        </div>
      )}

      {/* Floating Toggle Button */}
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-label={open ? "Close AI Expense Assistant" : "Open AI Expense Assistant"}
        className="w-13 h-13 px-4 py-3 rounded-full bg-navy-800 hover:bg-navy-700 text-white shadow-lg hover:shadow-xl flex items-center gap-2 transition-all border border-navy-600"
      >
        {open ? <X className="w-5 h-5" /> : <MessageSquare className="w-5 h-5" />}
        <span className="text-xs font-semibold hidden sm:inline">
          {open ? "Close" : "AI Assistant"}
        </span>
      </button>
    </div>
  );
}
