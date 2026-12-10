
import { useState } from "react";
import { Link, replace, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";


function Login() {
    const { login } = useAuth();

    const navigate = useNavigate();
    const location = useLocation();

    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");

    const [error, setError] = useState("");
    const [loading, setLoading] = useState(false);


    async function handleSubmit(e) {
        e.preventDefault();

        setError("")
        setLoading(true);

        try {
            const user = await login(email, password);

            const destination = location.state?.from?.pathname || (user.role == "organizer" ? "/organizer/events" : "/");

            navigate(destination, { replace: true });

        } catch (err) {
            setError(
                err.response?.data?.detail?.[0]?.msg ||
                err.response?.data?.detail ||
                "Login failed, Please try again."
            );
        } finally {
            setLoading(false);
        }
    }

    return (
        <div className="min-h-screen flex items-center justify-center bg-gray-100 px-4">
            <div className="w-full max-w-md bg-white p-8 rounded-xl shadow">

                <h1 className="text-2xl font-bold text-center mb-2">
                    Welcome back
                </h1>

                <p className="text-gray-500 text-center mb-6">
                    Login to your account
                </p>

                {error && (
                    <div className="bg-red-100 text-red-700 p-3 rounded mb-4">
                        {Array.isArray(error)
                            ? error.map((e) => e.msg).join(", ")
                            : error}
                    </div>
                )}

                <form onSubmit={handleSubmit} className="space-y-4">

                    <div>
                        <label className="block mb-1 text-sm font-medium">
                            Email
                        </label>

                        <input
                            type="email"
                            value={email}
                            onChange={(e) => setEmail(e.target.value)}
                            required
                            className="w-full border rounded-lg p-3"
                            placeholder="you@example.com"
                        />
                    </div>

                    <div>
                        <label className="block mb-1 text-sm font-medium">
                            Password
                        </label>

                        <input
                            type="password"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            required
                            className="w-full border rounded-lg p-3"
                            placeholder="Enter your password"
                        />
                    </div>

                    <button
                        type="submit"
                        disabled={loading}
                        className="w-full bg-blue-600 text-white py-3 rounded-lg hover:bg-blue-700 disabled:opacity-50"
                    >
                        {loading ? "Logging in..." : "Login"}
                    </button>

                </form>

                <p className="text-center text-sm mt-6">
                    Don't have an account?{" "}
                    <Link
                        to="/register"
                        className="text-blue-600 font-medium"
                    >
                        Register
                    </Link>
                </p>

            </div>
        </div>
    );
}

export default Login;