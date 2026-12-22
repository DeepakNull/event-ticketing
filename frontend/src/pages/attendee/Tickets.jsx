
import { useQuery } from "@tanstack/react-query";
import { getMyTickets } from "../../api/tickets";
import TicketCard from "../../components/tickets/TicketCard";

export default function Tickets() {
    const {
        data: events = [],
        isLoading,
        isError,
        error,
    } = useQuery({
        queryKey: ["my-tickets"],
        queryFn: getMyTickets,
    });

    if (isLoading) {
        return <div className="p-8 text-center">Loading your tickets...</div>;
    }

    if (isError) {
        return (
            <div className="p-8 text-center text-red-600">
                {error?.response?.data?.detail || "Failed to load tickets."}
            </div>
        );
    }

    if (events.length === 0) {
        return (
            <div className="p-8 text-center">
                <h2 className="text-xl font-semibold">No tickets yet</h2>
                <p className="mt-2 text-gray-500">
                    Your purchased tickets will appear here.
                </p>
            </div>
        );
    }

    return (
        <div className="mx-auto max-w-5xl px-4 py-8">
            <h1 className="mb-6 text-2xl font-bold">My Tickets</h1>

            <div className="space-y-8">
                {events.map((event) => (
                    <section
                        key={event.event.id}
                        className="rounded-xl border bg-white p-5 shadow-sm"
                    >
                        <div className="mb-4">
                            <h2 className="text-xl font-semibold">
                                {event.event.title}
                            </h2>

                            <p className="text-sm text-gray-500">
                                {event.event.venue}
                            </p>

                            <p className="text-sm text-gray-500">
                                {new Date(event.event.starts_at).toLocaleString(
                                    "en-IN",
                                    {
                                        dateStyle: "medium",
                                        timeStyle: "short",
                                    }
                                )}
                            </p>
                        </div>

                        <div className="grid gap-4 sm:grid-cols-2">
                            <div className="grid gap-5 sm:grid-cols-2">
                                {event.tickets.map((ticket) => (
                                    <TicketCard
                                        key={ticket.id}
                                        event={event.event}
                                        ticket={ticket}
                                    />
                                ))}
                            </div>
                        </div>
                    </section>
                ))}
            </div>
        </div>
    );
}
