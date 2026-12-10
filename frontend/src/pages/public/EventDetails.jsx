
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { getEventById } from "../../api/events";
import { useAuth } from "../../context/AuthContext";

import Card from "../../components/Card";
import Button from "../../components/Button";
import Spinner from "../../components/Spinner";
import EmptyState from "../../components/EmptyState";
import ErrorState from "../../components/ErrorState";


function formatPrice(paise) {
    return new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
        maximumFractionDigits: 0,
    }).format(paise / 100);
}


function formatDate(date) {
    return new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata",
        dateStyle: "full",
        timeStyle: "short",
    }).format(new Date(date));
}


function AvailabilityBar({ available, total }) {
    const percentage = total > 0
        ? (available / total) * 100
        : 0;

    return (
        <div className="w-full">
            <div className="flex justify-between text-sm text-gray-500 mb-2">
                <span>{available} seats available</span>
                <span>{Math.round(percentage)}%</span>
            </div>

            <div className="w-full h-2 bg-gray-200 rounded-full overflow-hidden">
                <div
                    className={`h-full rounded-full ${available === 0 ? "bg-red-500" : "bg-green-500"
                        }`}
                    style={{ width: `${percentage}%` }}
                />
            </div>
        </div>
    );
}


function EventDetails() {
    const { id } = useParams();
    const navigate = useNavigate();

    const { isAuthenticated, user } = useAuth();

    const {
        data: event,
        isPending,
        isError,
        refetch,
    } = useQuery({
        queryKey: ["event", id],
        queryFn: () => getEventById(id),
    });

    function handleSelectSeats() {
        if (!isAuthenticated) {
            navigate("/login", {
                state: {
                    from: {
                        pathname: `/events/${id}`,
                    },
                },
            });
            return;
        }

        if (user?.role !== "attendee") {
            return;
        }

        // Seat selection will be implemented in a later phase.
        alert("Seat selection is coming soon!");
    }

    if (isPending) {
        return (
            <div className="flex justify-center py-24">
                <Spinner size="lg" />
            </div>
        );
    }

    if (isError) {
        return (
            <ErrorState
                title="Unable to load event"
                message="We couldn't retrieve this event."
                onRetry={refetch}
            />
        );
    }

    if (!event) {
        return (
            <EmptyState
                title="Event not found"
                message="This event may no longer be available."
            />
        );
    }

    return (
        <main className="max-w-5xl mx-auto px-4 py-8">

            {/* Event banner */}
            {event.banner_url ? (
                <img
                    src={event.banner_url}
                    alt={event.title}
                    className="w-full h-64 md:h-96 object-cover rounded-xl"
                />
            ) : (
                <div className="w-full h-64 bg-gray-200 rounded-xl flex items-center justify-center text-gray-500">
                    No event image
                </div>
            )}

            {/* Event information */}
            <div className="mt-8">
                <h1 className="text-3xl md:text-4xl font-bold">
                    {event.title}
                </h1>

                <div className="mt-4 space-y-2 text-gray-600">
                    <p>📍 {event.venue}</p>
                    <p>📅 {formatDate(event.starts_at)}</p>
                </div>

                <p className="mt-6 text-gray-700 whitespace-pre-line">
                    {event.description}
                </p>
            </div>

            {/* Categories */}
            <section className="mt-12">
                <h2 className="text-2xl font-bold mb-6">
                    Ticket Categories
                </h2>

                {event.categories.length === 0 ? (
                    <EmptyState
                        title="No ticket categories"
                        message="There are no ticket categories for this event."
                    />
                ) : (
                    <div className="space-y-4">
                        {event.categories.map((category) => (
                            <Card
                                key={category.id}
                                className="p-5"
                            >
                                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">

                                    <div className="flex-1">
                                        <h3 className="text-lg font-semibold">
                                            {category.name}
                                        </h3>

                                        <p className="text-blue-600 font-bold mt-1">
                                            {formatPrice(category.price_paise)}
                                        </p>
                                    </div>

                                    <div className="w-full sm:w-64">
                                        <AvailabilityBar
                                            available={category.available}
                                            total={category.total}
                                        />
                                    </div>

                                </div>
                            </Card>
                        ))}
                    </div>
                )}
            </section>

            {/* Total availability */}
            <Card className="mt-8 p-5">
                <div className="flex justify-between items-center">
                    <span className="text-gray-600">
                        Total available seats
                    </span>

                    <span className="font-bold text-xl">
                        {event.available_seats} / {event.total_seats}
                    </span>
                </div>

                <Button
                    onClick={handleSelectSeats}
                    disabled={
                        event.available_seats <= 0 ||
                        user?.role === "organizer"
                    }
                    className="w-full mt-5"
                >
                    Select seats
                </Button>
            </Card>

        </main>
    );
}

export default EventDetails;
