import axios from "axios";

const api = axios.create({
    baseURL: import.meta.env.VITE_API_URL,
    headers: {
        "Content-Type": "application/json",
    },
});

// Request interceptor
api.interceptors.request.use((config) => {
    const token = localStorage.getItem("access_token");

    if (token) {
        config.headers.Authorization = `Bearer ${token}`;
    }

    return config;
});

// Response interceptor

api.interceptors.response.use(
    (response) => response,

    (error) => {
        const status = error.response?.status;
        const url = error.config?.url || "";

        const isAuthRequest =
            url.includes("/api/v1/auth/login") ||
            url.includes("/api/v1/auth/register");

        if (status === 401 && !isAuthRequest) {
            localStorage.removeItem("access_token");
            localStorage.removeItem("user");

            window.location.assign("/login");
        }

        return Promise.reject(error);
    }
);


export default api;