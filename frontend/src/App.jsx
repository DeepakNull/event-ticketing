
import { Routes, Route } from "react-router-dom";
import ProtectedRoute from "./routes/ProtectedRoute";
import Login from "./pages/auth/Login";
import Register from "./pages/auth/Register";
import Navbar from "./components/Navbar";
import Home from "./pages/public/Home";
import EventDetails from "./pages/public/EventDetails";
import Events from "./pages/organizer/Event";
import CreateEvent from "./pages/organizer/CreateEvent";


// function Home() {
//   return <h1>Home</h1>;
// }

// function Login() {
//   return <h1>Login</h1>;
// }

// function Register() {
//   return <h1>Register</h1>;
// }

// function OrganizerEvents() {
//   return <h1>Organizer Events</h1>;
// }

// function CreateEvent() {
//   return <h1>Create Event</h1>;
// }

export default function App() {
  return (
    <>
      <Navbar />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/events/:id" element={<EventDetails />} />

        <Route element={<ProtectedRoute role="organizer" />}>
        </Route>
        <Route
          path="/organizer/events"
          element={<Events />}
        />
        <Route
          path="/organizer/events/new"
          element={<CreateEvent />}
        />
      </Routes>
    </>
  )
}
