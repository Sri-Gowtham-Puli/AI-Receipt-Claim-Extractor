import React, { createContext, useContext, useEffect, useState } from "react";
import { authAPI } from "../services/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => {
    try {
      const saved = localStorage.getItem("rce_user");
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
  const [loading, setLoading] = useState(() => Boolean(localStorage.getItem("rce_token")));

  useEffect(() => {
    const token = localStorage.getItem("rce_token");
    if (!token) {
      setLoading(false);
      return;
    }
    authAPI
      .me()
      .then((res) => {
        setUser(res.data);
        localStorage.setItem("rce_user", JSON.stringify(res.data));
      })
      .catch(() => {
        localStorage.removeItem("rce_token");
        localStorage.removeItem("rce_user");
        setUser(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const login = async (email, password) => {
    const res = await authAPI.login({ email, password });
    localStorage.setItem("rce_token", res.data.access_token);
    localStorage.setItem("rce_user", JSON.stringify(res.data.user));
    setUser(res.data.user);
    return res.data.user;
  };

  const register = async (payload) => {
    const res = await authAPI.register(payload);
    localStorage.setItem("rce_token", res.data.access_token);
    localStorage.setItem("rce_user", JSON.stringify(res.data.user));
    setUser(res.data.user);
    return res.data.user;
  };

  const refreshUser = async () => {
    const res = await authAPI.me();
    setUser(res.data);
    localStorage.setItem("rce_user", JSON.stringify(res.data));
    return res.data;
  };

  const logout = () => {
    localStorage.removeItem("rce_token");
    localStorage.removeItem("rce_user");
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
