
import { useState } from "react";
import { Link, replace, useNavigate } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";

function Register() {
    const { register } = useAuth();
    const navigate = useNavigate();

    const [name, setName] = useState("");
    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");

    const [isOrganizer, setIsOrganizer] = useState(false);

    const [error, setError] = useState("");
    const [loading, setLoading] = useState(false);

    async function handleSubmit(e) {
        e.preventDefault();

        setError("");
        setLoading(true);

        const role = isOrganizer ? "organizer" : "attendee";

        try {
            await register(name, email, password, role);

            navigate("/login", { replace: true, state: { registered: true }, });
        } catch (err) {
            const detail = err.response?.data?.detail;

            if (Array.isArray(detail)) {
                setError(detail.map((e) => e.msg).join(", "));
            } else {
                setError(detail || "Registration failed. Please try again.");
            }
        } finally {
            setLoading(false);
        }
    }
    return (
        <div className="min-h-screen flex items-center justify-center bg-gray-100 px-4 py-8">
            <div className="w-full max-w-md bg-white p-8 rounded-xl shadow">

                <h1 className="text-2xl font-bold text-center mb-2">
                    Create an account
                </h1>

                <p className="text-gray-500 text-center mb-6">
                    Join us and discover events
                </p>

                {error && (
                    <div className="bg-red-100 text-red-700 p-3 rounded mb-4">
                        {error}
                    </div>
                )}

                <form onSubmit={handleSubmit} className="space-y-4">

                    <div>
                        <label className="block mb-1 text-sm font-medium">
                            Full name
                        </label>

                        <input
                            type="text"
                            value={name}
                            onChange={(e) => setName(e.target.value)}
                            required
                            className="w-full border rounded-lg p-3"
                            placeholder="Your name"
                        />
                    </div>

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
                            minLength={8}
                            className="w-full border rounded-lg p-3"
                            placeholder="At least 8 characters"
                        />
                    </div>

                    {/* Organizer toggle */}
                    <div className="flex items-center justify-between border rounded-lg p-4">
                        <div>
                            <p className="font-medium text-sm">
                                I'm an organizer
                            </p>
                            <p className="text-xs text-gray-500">
                                I want to create and manage events
                            </p>
                        </div>

                        <button
                            type="button"
                            role="switch"
                            aria-checked={isOrganizer}
                            onClick={() => setIsOrganizer(!isOrganizer)}
                            className={`relative w-12 h-6 rounded-full transition ${isOrganizer
                                ? "bg-blue-600"
                                : "bg-gray-300"
                                }`}
                        >
                            <span
                                className={`absolute top-1 left-1 w-4 h-4 bg-white rounded-full transition-transform ${isOrganizer ? "translate-x-6" : ""
                                    }`}
                            />
                        </button>
                    </div>

                    <button
                        type="submit"
                        disabled={loading}
                        className="w-full bg-blue-600 text-white py-3 rounded-lg hover:bg-blue-700 disabled:opacity-50"
                    >
                        {loading ? "Creating account..." : "Register"}
                    </button>

                </form>

                <p className="text-center text-sm mt-6">
                    Already have an account?{" "}
                    <Link
                        to="/login"
                        className="text-blue-600 font-medium"
                    >
                        Login
                    </Link>
                </p>

            </div>
        </div>
    );
}

export default Register;