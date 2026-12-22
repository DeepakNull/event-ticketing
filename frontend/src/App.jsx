import { Routes, Route } from "react-router-dom";

import ProtectedRoute from "./routes/ProtectedRoute";

import Login from "./pages/auth/Login";
import Register from "./pages/auth/Register";

import Navbar from "./components/Navbar";

import Home from "./pages/public/Home";
import EventDetails from "./pages/public/EventDetails";
import Checkout from "./pages/public/Checkout";
import Seats from "./pages/public/Seats";
import OrderDetails from "./pages/public/OrderDetails";
import EventScanner from "./pages/organizer/EventScanner";

import Events from "./pages/organizer/Event";
import CreateEvent from "./pages/organizer/CreateEvent";
import Tickets from "./pages/attendee/Tickets";

export default function App() {
  return (
    <>
      <Navbar />

      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />

        <Route path="/events/:id" element={<EventDetails />} />

        {/* Attendee routes */}
        <Route element={<ProtectedRoute role="attendee" />}>
          <Route
            path="/events/:id/seats"
            element={<Seats />}
          />
          <Route
            path="/checkout/:holdId"
            element={<Checkout />}
          />
          <Route
            path="/orders/:orderId"
            element={<OrderDetails />}
          />
          <Route
            path="/tickets"
            element={<Tickets />}
          />
        </Route>

        {/* Organizer routes */}
        <Route element={<ProtectedRoute role="organizer" />}>
          <Route
            path="/organizer/events"
            element={<Events />}
          />
          <Route
            path="/organizer/events/new"
            element={<CreateEvent />}
          />
          <Route
            path="/organizer/events/:id/scan"
            element={<EventScanner />}
          />
        </Route>
      </Routes>
    </>
  );
}