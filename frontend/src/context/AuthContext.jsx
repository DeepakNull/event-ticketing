import { createContext, useContext, useState } from "react";
import api from "../api/axios";

const AuthContext = createContext(null);


export function AuthProvider({ children }) {
    const [user, setUser] = useState(() => {
        const storedUser = localStorage.getItem("user");
        return storedUser ? JSON.parse(storedUser) : null;
    });

    const [token, setToken] = useState(() => {
        return localStorage.getItem("access_token");
    });

    async function login(email, password) {
        const response = await api.post("/api/v1/auth/login", {
            email,
            password,
        });

        const { access_token, user } = response.data;

        localStorage.setItem("access_token", access_token);
        localStorage.setItem("user", JSON.stringify(user));

        setToken(access_token);
        setUser(user);

        return user;
    }

    async function register(name, email, password, role) {
        const response = await api.post("/api/v1/auth/register", {
            name,
            email,
            password,
            role,
        });

        return response.data;
    }

    function logout() {
        localStorage.removeItem("access_token");
        localStorage.removeItem("user");

        setToken(null);
        setUser(null);
    }

    const value = {
        user,
        token,
        isAuthenticated: !!token && !!user,
        login,
        register,
        logout,
    };

    return (
        <AuthContext.Provider value={value}>
            {children}
        </AuthContext.Provider>
    );
}

export function useAuth() {
    return useContext(AuthContext);
}