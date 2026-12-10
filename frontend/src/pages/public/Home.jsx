
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { getEvents } from "../../api/events";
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
        dateStyle: "medium",
        timeStyle: "short",
    }).format(new Date(date));
}


function AvailabilityBadge({ available, total }) {
    if (available <= 0) {
        return (
            <span className="text-xs font-semibold bg-red-100 text-red-700 px-3 py-1 rounded-full">
                Sold out
            </span>
        );
    }

    // Few left when 10% or less capacity remains.
    if (total > 0 && available / total <= 0.1) {
        return (
            <span className="text-xs font-semibold bg-orange-100 text-orange-700 px-3 py-1 rounded-full">
                Few left
            </span>
        );
    }

    return (
        <span className="text-xs font-semibold bg-green-100 text-green-700 px-3 py-1 rounded-full">
            Available
        </span>
    );
}


function EventCard({ event }) {
    return (
        <Card className="overflow-hidden flex flex-col">
            {event.banner_url ? (
                <img
                    src={event.banner_url}
                    alt={event.title}
                    className="w-full h-48 object-cover"
                />
            ) : (
                <div className="w-full h-48 bg-gray-200 flex items-center justify-center text-gray-500">
                    No event image
                </div>
            )}

            <div className="p-4 flex flex-col flex-1">

                <div className="flex items-start justify-between gap-2">
                    <h2 className="font-bold text-lg text-gray-900">
                        {event.title}
                    </h2>

                    <AvailabilityBadge
                        available={event.available_seats}
                        total={event.total_seats}
                    />
                </div>

                <p className="text-sm text-gray-500 mt-2">
                    📍 {event.venue}
                </p>

                <p className="text-sm text-gray-500 mt-1">
                    📅 {formatDate(event.starts_at)}
                </p>

                <div className="mt-auto pt-5 flex items-center justify-between gap-2">
                    <div>
                        <p className="text-xs text-gray-500">
                            Starting from
                        </p>

                        <p className="font-bold text-lg text-blue-600">
                            {formatPrice(event.price_from_paise)}
                        </p>
                    </div>

                    <Link
                        to={`/events/${event.id}`}
                        className="bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700"
                    >
                        View Event
                    </Link>
                </div>

            </div>
        </Card>
    );
}


function Home() {
    const [searchInput, setSearchInput] = useState("");
    const [searchQuery, setSearchQuery] = useState("");
    const [page, setPage] = useState(1);

    const pageSize = 12;

    const {
        data,
        isPending,
        isError,
        refetch,
        isFetching,
    } = useQuery({
        queryKey: ["events", searchQuery, page],
        queryFn: () =>
            getEvents({
                q: searchQuery,
                page,
                page_size: pageSize,
            }),
    });

    function handleSearch(e) {
        e.preventDefault();

        setPage(1);
        setSearchQuery(searchInput.trim());
    }

    const totalPages = data
        ? Math.ceil(data.total / pageSize)
        : 0;

    return (
        <main className="max-w-7xl mx-auto px-4 py-8">

            {/* Header */}
            <div className="mb-8">
                <h1 className="text-3xl font-bold text-gray-900">
                    Discover Events
                </h1>

                <p className="text-gray-500 mt-2">
                    Find events happening around you.
                </p>
            </div>


            {/* Search */}
            <form
                onSubmit={handleSearch}
                className="flex flex-col sm:flex-row gap-3 mb-8"
            >
                <input
                    type="search"
                    value={searchInput}
                    onChange={(e) => setSearchInput(e.target.value)}
                    placeholder="Search events..."
                    maxLength={100}
                    className="flex-1 border rounded-lg px-4 py-3 outline-none focus:ring-2 focus:ring-blue-500"
                />

                <Button type="submit">
                    Search
                </Button>
            </form>


            {/* Loading */}
            {isPending && (
                <div className="flex justify-center py-20">
                    <Spinner size="lg" />
                </div>
            )}


            {/* Error */}
            {isError && (
                <ErrorState
                    title="Unable to load events"
                    message="Something went wrong while fetching events."
                    onRetry={refetch}
                />
            )}


            {/* Events */}
            {!isPending && !isError && (
                <>
                    {data.items.length === 0 ? (
                        <EmptyState
                            title="No events found"
                            message="Try searching with a different keyword."
                        />
                    ) : (
                        <>
                            <div className="flex items-center justify-between mb-5">
                                <p className="text-gray-600 text-sm">
                                    {data.total} events found
                                </p>

                                {isFetching && (
                                    <span className="text-sm text-gray-400">
                                        Updating...
                                    </span>
                                )}
                            </div>

                            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
                                {data.items.map((event) => (
                                    <EventCard
                                        key={event.id}
                                        event={event}
                                    />
                                ))}
                            </div>


                            {/* Pagination */}
                            {totalPages > 1 && (
                                <div className="flex items-center justify-center gap-4 mt-10">

                                    <Button
                                        variant="outline"
                                        disabled={page === 1}
                                        onClick={() => setPage((p) => p - 1)}
                                    >
                                        Previous
                                    </Button>

                                    <span className="text-sm text-gray-600">
                                        Page {data.page} of {totalPages}
                                    </span>

                                    <Button
                                        variant="outline"
                                        disabled={page >= totalPages}
                                        onClick={() => setPage((p) => p + 1)}
                                    >
                                        Next
                                    </Button>

                                </div>
                            )}
                        </>
                    )}
                </>
            )}

        </main>
    );
}

export default Home;
