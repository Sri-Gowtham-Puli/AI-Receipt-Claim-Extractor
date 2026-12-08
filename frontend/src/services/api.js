import axios from "axios";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "";

const api = axios.create({
  baseURL: API_BASE_URL,
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem("rce_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      const path = window.location.pathname;
      if (
        path !== "/login" &&
        path !== "/register" &&
        path !== "/update-password" &&
        path !== "/forgot-password" &&
        path !== "/reset-password"
      ) {
        localStorage.removeItem("rce_token");
        localStorage.removeItem("rce_user");
        window.location.href = "/login";
      }
    }
    return Promise.reject(error);
  }
);

export const authAPI = {
  register: (data) => api.post("/api/auth/register", data),
  login: (data) => api.post("/api/auth/login", data),
  me: () => api.get("/api/auth/me"),
  updateMe: (data) => api.put("/api/auth/me", data),
  forgotPassword: (email) => api.post("/api/auth/forgot-password", { email }),
  validateResetToken: (token) => api.get("/api/auth/reset-password/validate", { params: { token } }),
  resetPassword: (token, new_password) =>
    api.post("/api/auth/reset-password", { token, new_password }),
  updatePassword: (data) => api.post("/api/auth/update-password", data),
};

export const receiptsAPI = {
  upload: (files, onUploadProgress) => {
    const formData = new FormData();
    files.forEach((f) => formData.append("files", f));
    return api.post("/api/receipts/upload", formData, {
      headers: { "Content-Type": "multipart/form-data" },
      onUploadProgress,
    });
  },
  list: () => api.get("/api/receipts"),
  get: (id) => api.get(`/api/receipts/${id}`),
  getFileBlob: (id) => api.get(`/api/receipts/${id}/file`, { responseType: "blob" }),
  delete: (id) => api.delete(`/api/receipts/${id}`),
  extract: (id) => api.post(`/api/receipts/${id}/extract`),
  getExtraction: (id) => api.get(`/api/receipts/${id}/extraction`),
};

export const claimsAPI = {
  list: (params) => api.get("/api/claims", { params }),
  create: (data) => api.post("/api/claims", data),
  get: (id) => api.get(`/api/claims/${id}`),
  update: (id, data) => api.put(`/api/claims/${id}`, data),
  delete: (id) => api.delete(`/api/claims/${id}`),
  submit: (id) => api.post(`/api/claims/${id}/submit`),
  semanticSearch: (query, top_k = 20) =>
    api.post("/api/claims/search", { query, top_k }),
};

export const verificationAPI = {
  listIssues: (params) => api.get("/api/verification/issues", { params }),
  updateIssue: (id, resolved) => api.put(`/api/verification/issues/${id}`, { resolved }),
  verifyClaim: (id, data) => api.post(`/api/claims/${id}/verify`, data),
  reviewDuplicate: (dupId, review_status) =>
    api.put(`/api/verification/duplicates/${dupId}`, { review_status }),
};

export const adminAPI = {
  dashboard: () => api.get("/api/admin/dashboard"),
  listClaims: (params) => api.get("/api/admin/claims", { params }),
  approveClaim: (id, comments) => api.put(`/api/admin/claims/${id}/approve`, { comments }),
  rejectClaim: (id, comments) => api.put(`/api/admin/claims/${id}/reject`, { comments }),
  requestCorrection: (id, comments) => api.put(`/api/admin/claims/${id}/request-correction`, { comments }),
  listUsers: () => api.get("/api/admin/users"),
  updateUserRole: (id, role) => api.put(`/api/admin/users/${id}/role`, { role }),
};

export const policiesAPI = {
  list: (companyName) =>
    api.get("/api/policies", {
      params: companyName ? { company_name: companyName } : undefined,
    }),
  upload: (file, companyName) => {
    const formData = new FormData();
    formData.append("file", file);
    if (companyName && companyName.trim()) {
      formData.append("company_name", companyName.trim());
    }
    return api.post("/api/policies/upload", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    });
  },
  replace: (id, file, companyName) => {
    const formData = new FormData();
    formData.append("file", file);
    if (companyName && companyName.trim()) {
      formData.append("company_name", companyName.trim());
    }
    return api.post(`/api/policies/${id}/replace`, formData, {
      headers: { "Content-Type": "multipart/form-data" },
    });
  },
  reprocess: (id) => api.post(`/api/policies/${id}/reprocess`),
  getFileBlob: (id) => api.get(`/api/policies/${id}/file`, { responseType: "blob" }),
  delete: (id) => api.delete(`/api/policies/${id}`),
  analyzeClaim: (claimId, companyName) =>
    api.post(
      `/api/claims/${claimId}/policy-analysis`,
      companyName ? { company_name: companyName } : undefined
    ),
  getClaimAnalysis: (claimId) => api.get(`/api/claims/${claimId}/policy-analysis`),
};

export const reportsAPI = {
  summary: (params) => api.get("/api/reports/summary", { params }),
  exportCsv: (params) =>
    api.get("/api/reports/export/csv", { params, responseType: "blob" }),
  exportPdf: (params) =>
    api.get("/api/reports/export/pdf", { params, responseType: "blob" }),
};

export const chatbotAPI = {
  suggestions: () => api.get("/api/chatbot/suggestions"),
  chat: (question) => api.post("/api/chatbot/chat", { question }),
};

export function extractErrorMessage(err, fallback = "An unexpected error occurred.") {
  const detail = err?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg || String(d)).join("; ");
  return err?.message || fallback;
}

export default api;
