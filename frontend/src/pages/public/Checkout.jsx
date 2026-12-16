
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getHold, releaseHold } from "../../api/holds";

import Card from "../../components/Card";
import Spinner from "../../components/Spinner";
import ErrorState from "../../components/ErrorState";


function formatPrice(paise) {
    return new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
        maximumFractionDigits: 0,
    }).format(paise / 100);
}


function formatTime(seconds) {
    const minutes = Math.floor(seconds / 60);
    const remainingSeconds = seconds % 60;

    return `${String(minutes).padStart(2, "0")}:${String(
        remainingSeconds
    ).padStart(2, "0")}`;
}


function Checkout() {
    const { holdId } = useParams();
    const queryClient = useQueryClient();

    const [secondsLeft, setSecondsLeft] = useState(0);

    const {
        data: hold,
        isPending,
        isError,
        refetch,
    } = useQuery({
        queryKey: ["hold", holdId],
        queryFn: () => getHold(holdId),
        refetchInterval: 5000,
    });

    // Synchronise the countdown with the server response.
    useEffect(() => {
        if (hold) {
            setSecondsLeft(Math.max(0, hold.seconds_left));
        }
    }, [hold]);

    // Decrease the displayed countdown every second.
    useEffect(() => {
        const timer = setInterval(() => {
            setSecondsLeft((current) => Math.max(0, current - 1));
        }, 1000);

        return () => clearInterval(timer);
    }, []);

    const releaseMutation = useMutation({
        mutationFn: () => releaseHold(holdId),

        onSuccess: async () => {
            if (hold?.event_id) {
                await queryClient.invalidateQueries({
                    queryKey: ["seats", hold.event_id],
                });
            }

            await refetch();
        },
    });

    if (isPending) {
        return (
            <div className="flex justify-center py-24">
                <Spinner size="lg" />
            </div>
        );
    }

    if (isError || !hold) {
        return (
            <ErrorState
                title="Unable to load checkout"
                message="We couldn't retrieve your hold information."
                onRetry={refetch}
            />
        );
    }

    const inactiveStatuses = [
        "expired",
        "released",
        "converted",
        "completed",
    ];

    const isInactive =
        secondsLeft <= 0 ||
        inactiveStatuses.includes(hold.status.toLowerCase());

    const isReleased = releaseMutation.isSuccess;

    return (
        <main className="max-w-3xl mx-auto px-4 py-10">
            <div className="mb-8">
                <h1 className="text-3xl font-bold">
                    Checkout
                </h1>

                <p className="text-gray-500 mt-2">
                    Review your seat reservation.
                </p>
            </div>

            {/* Countdown */}
            <Card className="p-6 mb-6">
                <p className="text-sm text-gray-500 mb-2">
                    Time remaining to complete your booking
                </p>

                <p className={`text-4xl font-bold tabular-nums ${isInactive
                        ? "text-red-600"
                        : "text-blue-600"
                    }`}>
                    {formatTime(secondsLeft)}
                </p>

                {isInactive && (
                    <p className="text-red-600 mt-3 font-medium">
                        This hold is no longer active.
                    </p>
                )}
            </Card>

            {/* Hold details */}
            <Card className="p-6 mb-6">
                <h2 className="text-xl font-bold mb-4">
                    Your selected seats
                </h2>

                <div className="space-y-4">
                    {hold.seats.map((seat) => (
                        <div
                            key={seat.id}
                            className="flex justify-between items-center gap-4 border-b pb-3"
                        >
                            <div>
                                <p className="font-semibold">
                                    {seat.category_name}
                                </p>

                                <p className="text-sm text-gray-500">
                                    Row {seat.row_label}, Seat {seat.seat_number}
                                </p>
                            </div>

                            <p className="font-medium whitespace-nowrap">
                                {formatPrice(seat.price_paise)}
                            </p>
                        </div>
                    ))}
                </div>

                <div className="flex justify-between items-center pt-5 mt-2">
                    <p className="font-semibold text-lg">
                        Total
                    </p>

                    <p className="font-bold text-xl">
                        {formatPrice(hold.total_paise)}
                    </p>
                </div>
            </Card>

            {/* Actions */}
            <Card className="p-6">
                <p className="text-sm text-gray-500 mb-4">
                    Hold status: <span className="font-semibold text-gray-800">
                        {isReleased ? "released" : hold.status}
                    </span>
                </p>

                {isReleased ? (
                    <div>
                        <p className="text-green-700 font-medium mb-4">
                            Your seats have been released.
                        </p>

                        <Link
                            to={`/events/${hold.event_id}`}
                            className="inline-block bg-blue-600 text-white px-5 py-3 rounded-lg font-semibold"
                        >
                            Back to event
                        </Link>
                    </div>
                ) : (
                    <button
                        type="button"
                        disabled={isInactive || releaseMutation.isPending}
                        onClick={() => releaseMutation.mutate()}
                        className="w-full bg-red-600 text-white px-5 py-3 rounded-lg font-semibold disabled:bg-gray-300 disabled:cursor-not-allowed"
                    >
                        {releaseMutation.isPending
                            ? "Releasing seats..."
                            : "Release seats"}
                    </button>
                )}

                {releaseMutation.isError && (
                    <p className="text-red-600 text-sm mt-3">
                        Unable to release your seats. Please try again.
                    </p>
                )}
            </Card>
        </main>
    );
}

export default Checkout;
