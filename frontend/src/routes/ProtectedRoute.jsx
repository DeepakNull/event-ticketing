
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

function ProtectedRoute({ role }) {
    const { isAuthenticated, user } = useAuth();
    const location = useLocation();

    // Not logged in 
    if (!isAuthenticated) {
        return (
            <Navigate
                to="/login"
                state={{ from: location }}
                replace
            />
        );
    }

    //LoggedIn in but wrong role 
    if (role && user.role !== role) {
        return <Navigate to="/" replace />
    }

    return <Outlet />;
}

export default ProtectedRoute;