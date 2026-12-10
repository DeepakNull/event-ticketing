
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import {
    getMyEvents,
    publishEvent,
    unpublishEvent,
} from "../../api/events";

import Card from "../../components/Card";
import Button from "../../components/Button";
import Spinner from "../../components/Spinner";
import EmptyState from "../../components/EmptyState";
import ErrorState from "../../components/ErrorState";


function formatDate(date) {
    return new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata",
        dateStyle: "medium",
        timeStyle: "short",
    }).format(new Date(date));
}


function StatusBadge({ status }) {
    const styles = {
        published: "bg-green-100 text-green-700",
        draft: "bg-gray-100 text-gray-700",
        unpublished: "bg-orange-100 text-orange-700",
    };

    const normalizedStatus = status?.toLowerCase();

    return (
        <span
            className={`px-3 py-1 rounded-full text-xs font-semibold ${styles[normalizedStatus] || "bg-gray-100 text-gray-700"
                }`}
        >
            {status}
        </span>
    );
}


function Events() {
    const queryClient = useQueryClient();

    const {
        data: events,
        isPending,
        isError,
        refetch,
    } = useQuery({
        queryKey: ["my-events"],
        queryFn: getMyEvents,
    });

    const publishMutation = useMutation({
        mutationFn: publishEvent,
        onSuccess: () => {
            queryClient.invalidateQueries({
                queryKey: ["my-events"],
            });

            queryClient.invalidateQueries({
                queryKey: ["events"],
            });
        },
    });

    const unpublishMutation = useMutation({
        mutationFn: unpublishEvent,
        onSuccess: () => {
            queryClient.invalidateQueries({
                queryKey: ["my-events"],
            });

            queryClient.invalidateQueries({
                queryKey: ["events"],
            });
        },
    });

    function handleStatusChange(event) {
        if (event.status?.toLowerCase() === "published") {
            unpublishMutation.mutate(event.id);
        } else {
            publishMutation.mutate(event.id);
        }
    }

    const isUpdating =
        publishMutation.isPending || unpublishMutation.isPending;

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
                title="Unable to load your events"
                message="Something went wrong while fetching your events."
                onRetry={refetch}
            />
        );
    }

    return (
        <main className="max-w-7xl mx-auto px-4 py-8">

            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-8">
                <div>
                    <h1 className="text-3xl font-bold">
                        My Events
                    </h1>

                    <p className="text-gray-500 mt-2">
                        Manage the events you've created.
                    </p>
                </div>

                <Link
                    to="/organizer/events/new"
                    className="bg-blue-600 text-white px-4 py-3 rounded-lg text-center hover:bg-blue-700"
                >
                    + Create Event
                </Link>
            </div>


            {events.length === 0 ? (
                <EmptyState
                    title="No events yet"
                    message="Create your first event to get started."
                    action={
                        <Link
                            to="/organizer/events/new"
                            className="bg-blue-600 text-white px-4 py-2 rounded-lg"
                        >
                            Create Event
                        </Link>
                    }
                />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">

                    {events.map((event) => (
                        <Card key={event.id} className="overflow-hidden">

                            {event.banner_url ? (
                                <img
                                    src={event.banner_url}
                                    alt={event.title}
                                    className="w-full h-44 object-cover"
                                />
                            ) : (
                                <div className="w-full h-44 bg-gray-200 flex items-center justify-center text-gray-500">
                                    No image
                                </div>
                            )}

                            <div className="p-5">

                                <div className="flex justify-between items-start gap-2">
                                    <h2 className="text-lg font-bold">
                                        {event.title}
                                    </h2>

                                    <StatusBadge status={event.status} />
                                </div>

                                <p className="text-sm text-gray-500 mt-3">
                                    📍 {event.venue}
                                </p>

                                <p className="text-sm text-gray-500 mt-1">
                                    📅 {formatDate(event.starts_at)}
                                </p>

                                <div className="grid grid-cols-2 gap-3 mt-5">
                                    <div className="bg-gray-50 p-3 rounded-lg">
                                        <p className="text-xs text-gray-500">
                                            Total seats
                                        </p>

                                        <p className="font-bold text-lg">
                                            {event.total_seats}
                                        </p>
                                    </div>

                                    <div className="bg-gray-50 p-3 rounded-lg">
                                        <p className="text-xs text-gray-500">
                                            Available
                                        </p>

                                        <p className="font-bold text-lg">
                                            {event.available_seats}
                                        </p>
                                    </div>
                                </div>

                                <Button
                                    variant={
                                        event.status?.toLowerCase() === "published"
                                            ? "outline"
                                            : "primary"
                                    }
                                    className="w-full mt-5"
                                    loading={isUpdating}
                                    disabled={isUpdating}
                                    onClick={() => handleStatusChange(event)}
                                >
                                    {event.status?.toLowerCase() === "published"
                                        ? "Unpublish Event"
                                        : "Publish Event"}
                                </Button>

                            </div>
                        </Card>
                    ))}

                </div>
            )}

        </main>
    );
}

export default Events;
