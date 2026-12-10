
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

function Navbar() {
    const { user, isAuthenticated, logout } = useAuth();

    const navigate = useNavigate();
    const [menuOpen, setMenuOpen] = useState(false);

    function handleLogout() {
        logout();
        setMenuOpen(false);
        navigate("/login", { replace: true });
    }

    return (
        <nav className="bg-white border-b shadow-sm">
            <div className="max-w-7xl mx-auto px-4">
                <div className="flex items-center justify-between h-16">

                    {/* Logo */}
                    <Link
                        to="/"
                        className="text-xl font-bold text-blue-600"
                    >
                        Eventify
                    </Link>

                    {/* Desktop navigation */}
                    <div className="hidden md:flex items-center gap-6">

                        <Link to="/" className="text-gray-600 hover:text-blue-600">
                            Events
                        </Link>

                        {!isAuthenticated && (
                            <>
                                <Link
                                    to="/login"
                                    className="text-gray-600 hover:text-blue-600"
                                >
                                    Login
                                </Link>

                                <Link
                                    to="/register"
                                    className="bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700"
                                >
                                    Register
                                </Link>
                            </>
                        )}

                        {isAuthenticated && user?.role === "attendee" && (
                            <button
                                onClick={handleLogout}
                                className="text-gray-600 hover:text-red-600"
                            >
                                Logout
                            </button>
                        )}

                        {isAuthenticated && user?.role === "organizer" && (
                            <>
                                <Link
                                    to="/organizer/events"
                                    className="text-gray-600 hover:text-blue-600"
                                >
                                    My Events
                                </Link>

                                <Link
                                    to="/organizer/events/new"
                                    className="bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700"
                                >
                                    Create Event
                                </Link>

                                <button
                                    onClick={handleLogout}
                                    className="text-gray-600 hover:text-red-600"
                                >
                                    Logout
                                </button>
                            </>
                        )}
                    </div>

                    {/* Mobile menu button */}
                    <button
                        className="md:hidden text-gray-700 text-2xl"
                        onClick={() => setMenuOpen(!menuOpen)}
                        aria-label="Toggle navigation menu"
                        aria-expanded={menuOpen}
                    >
                        {menuOpen ? "×" : "☰"}
                    </button>
                </div>

                {/* Mobile navigation */}
                {menuOpen && (
                    <div className="md:hidden flex flex-col gap-4 pb-4">

                        <Link to="/" onClick={() => setMenuOpen(false)}>
                            Events
                        </Link>

                        {!isAuthenticated && (
                            <>
                                <Link to="/login" onClick={() => setMenuOpen(false)}>
                                    Login
                                </Link>

                                <Link to="/register" onClick={() => setMenuOpen(false)}>
                                    Register
                                </Link>
                            </>
                        )}

                        {isAuthenticated && user?.role === "attendee" && (
                            <button
                                onClick={handleLogout}
                                className="text-left"
                            >
                                Logout
                            </button>
                        )}

                        {isAuthenticated && user?.role === "organizer" && (
                            <>
                                <Link
                                    to="/organizer/events"
                                    onClick={() => setMenuOpen(false)}
                                >
                                    My Events
                                </Link>

                                <Link
                                    to="/organizer/events/new"
                                    onClick={() => setMenuOpen(false)}
                                >
                                    Create Event
                                </Link>

                                <button
                                    onClick={handleLogout}
                                    className="text-left"
                                >
                                    Logout
                                </button>
                            </>
                        )}
                    </div>
                )}
            </div>
        </nav>
    );
}

export default Navbar;