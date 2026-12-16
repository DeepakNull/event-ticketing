import { useEffect, useMemo, useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { useQuery, useMutation } from "@tanstack/react-query";

import { getEventById, getSeats } from "../../api/events";
import { createHold, getMyHolds } from "../../api/holds";

import Card from "../../components/Card";
import Spinner from "../../components/Spinner";
import EmptyState from "../../components/EmptyState";
import ErrorState from "../../components/ErrorState";
import Toast from "../../components/Toast";


const MAX_SEATS = 6;


function formatPrice(paise) {
    return new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
        maximumFractionDigits: 0,
    }).format(paise / 100);
}


function SeatLegend() {
    const items = [
        { label: "Available", color: "bg-gray-200" },
        { label: "Selected", color: "bg-blue-600" },
        { label: "Held", color: "bg-yellow-400" },
        { label: "Sold", color: "bg-gray-500" },
    ];

    return (
        <div className="flex flex-wrap gap-4">
            {items.map((item) => (
                <div
                    key={item.label}
                    className="flex items-center gap-2 text-sm text-gray-600"
                >
                    <span
                        className={`w-4 h-4 rounded ${item.color}`}
                    />
                    {item.label}
                </div>
            ))}
        </div>
    );
}


function Seats() {
    const { id: eventId } = useParams();

    const navigate = useNavigate();

    const createHoldMutation = useMutation({
        mutationFn: (seatIds) => createHold(eventId, seatIds),

        onSuccess: (hold) => {
            navigate(`/checkout/${hold.id}`);
        },

        onError: (error) => {
            const errorData = error?.response?.data?.error;

            if (!errorData) {
                setToastMessage("Something went wrong. Please try again.");
                return;
            }

            // Case 1: Attendee already has an active hold.
            if (errorData.code === "ACTIVE_HOLD_EXISTS") {
                const existingHoldId = errorData.details?.hold_id;

                if (existingHoldId) {
                    navigate(`/checkout/${existingHoldId}`);
                    return;
                }

                setToastMessage(errorData.message);
                return;
            }

            // Case 2: Some selected seats are no longer available.
            if (errorData.code === "SEATS_UNAVAILABLE") {
                const unavailableIds = errorData.details?.seat_ids ?? [];

                const unavailableSeats = seats?.filter(
                    (seat) => unavailableIds.includes(seat.id)
                ) ?? [];

                const unavailableLabels = unavailableSeats.map(
                    (seat) => `${seat.row_label}-${seat.seat_number}`
                );

                setSelectedSeats((current) =>
                    current.filter(
                        (seatId) => !unavailableIds.includes(seatId)
                    )
                );

                setToastMessage(
                    unavailableLabels.length > 0
                        ? `${unavailableLabels.join(", ")} just became unavailable.`
                        : errorData.message
                );

                refetchSeats();
                return;
            }

            // Other backend errors.
            setToastMessage(errorData.message || "Unable to reserve seats.");
        },
    });

    const [selectedSeats, setSelectedSeats] = useState([]);
    const [toastMessage, setToastMessage] = useState("");

    const {
        data: event,
        isPending: eventPending,
        isError: eventError,
        refetch: refetchEvent,
    } = useQuery({
        queryKey: ["event", eventId],
        queryFn: () => getEventById(eventId),
    });

    const {
        data: myHolds,
        isPending: holdsPending,
        isError: holdsError,
        refetch: refetchHolds,
    } = useQuery({
        queryKey: ["my-holds"],
        queryFn: getMyHolds,
    });

    useEffect(() => {
        if (!myHolds) {
            return;
        }

        const activeHold = myHolds.find(
            (hold) =>
                hold.event_id === eventId &&
                hold.status.toLowerCase() === "active" &&
                hold.seconds_left > 0
        );

        if (activeHold) {
            navigate(`/checkout/${activeHold.id}`, {
                replace: true,
            });
        }
    }, [myHolds, eventId, navigate]);

    const {
        data: seats,
        isPending: seatsPending,
        isError: seatsError,
        refetch: refetchSeats,
    } = useQuery({
        queryKey: ["seats", eventId],
        queryFn: () => getSeats(eventId),
        refetchInterval: 5000,
    });

    const categories = useMemo(() => {
        if (!event?.categories || !seats) {
            return [];
        }

        return event.categories.map((category) => {
            const categorySeats = seats
                .filter(
                    (seat) => seat.category_id === category.id
                )
                .sort((a, b) => {
                    const rowComparison = a.row_label.localeCompare(
                        b.row_label,
                        undefined,
                        { numeric: true }
                    );

                    return rowComparison ||
                        a.seat_number - b.seat_number;
                });

            const rows = {};

            categorySeats.forEach((seat) => {
                if (!rows[seat.row_label]) {
                    rows[seat.row_label] = [];
                }

                rows[seat.row_label].push(seat);
            });

            return {
                ...category,
                rows,
            };
        });
    }, [event, seats]);

    const selectedSeatDetails = useMemo(() => {
        if (!seats || !event?.categories) {
            return [];
        }

        return seats
            .filter((seat) => selectedSeats.includes(seat.id))
            .map((seat) => {
                const category = event.categories.find(
                    (item) => item.id === seat.category_id
                );

                return {
                    ...seat,
                    category_name: category?.name,
                    price_paise: category?.price_paise ?? 0,
                };
            });
    }, [seats, event, selectedSeats]);

    useEffect(() => {
        if (!seats) {
            return;
        }

        const unavailableSeats = selectedSeats
            .map((seatId) => seats.find((seat) => seat.id === seatId))
            .filter(
                (seat) => !seat || seat.status.toLowerCase() !== "available"
            );

        if (unavailableSeats.length === 0) {
            return;
        }

        const unavailableLabels = unavailableSeats.map((seat) =>
            seat
                ? `${seat.row_label}-${seat.seat_number}`
                : "A previously selected seat"
        );

        const unavailableIds = new Set(
            selectedSeats.filter((seatId) =>
                unavailableSeats.some(
                    (seat) => !seat || seat.id === seatId
                )
            )
        );

        setSelectedSeats((current) =>
            current.filter((seatId) => !unavailableIds.has(seatId))
        );

        setToastMessage(
            `${unavailableLabels.join(", ")} ${unavailableLabels.length === 1 ? "is" : "are"
            } no longer available.`
        );
    }, [seats, selectedSeats]);

    const totalPrice = selectedSeatDetails.reduce(
        (total, seat) => total + seat.price_paise,
        0
    );

    function toggleSeat(seat) {
        if (seat.status !== "available") {
            return;
        }

        setSelectedSeats((current) => {
            if (current.includes(seat.id)) {
                return current.filter((id) => id !== seat.id);
            }

            if (current.length >= MAX_SEATS) {
                return current;
            }

            return [...current, seat.id];
        });
    }

    function getSeatClass(seat) {
        if (selectedSeats.includes(seat.id)) {
            return "bg-blue-600 text-white border-blue-600";
        }

        switch (seat.status.toLowerCase()) {
            case "available":
                return "bg-gray-200 text-gray-800 hover:bg-gray-300 border-gray-300";

            case "held":
                return "bg-yellow-400 text-gray-900 border-yellow-500 cursor-not-allowed";

            case "sold":
                return "bg-gray-500 text-white border-gray-500 cursor-not-allowed";

            default:
                return "bg-gray-300 text-gray-500 border-gray-300 cursor-not-allowed";
        }
    }

    if (eventPending || seatsPending || holdsPending) {
        return (
            <div className="flex justify-center py-24">
                <Spinner size="lg" />
            </div>
        );
    }

    if (eventError || seatsError || holdsError) {
        return (
            <ErrorState
                title="Unable to load seats"
                message="We couldn't retrieve the seat map."
                onRetry={() => {
                    refetchEvent();
                    refetchSeats();
                    refetchHolds();
                }}
            />
        );
    }

    if (!event || !seats) {
        return (
            <EmptyState
                title="Seat information unavailable"
                message="We couldn't find the seats for this event."
            />
        );
    }

    return (
        <main className="max-w-7xl mx-auto px-4 py-8 pb-36">

            {toastMessage && (
                <Toast
                    message={toastMessage}
                    type="error"
                    onClose={() => setToastMessage("")}
                />
            )}

            <div className="mb-8">
                <h1 className="text-3xl font-bold">
                    Select your seats
                </h1>

                <p className="text-gray-600 mt-2">
                    {event.title}
                </p>

                <p className="text-sm text-gray-500 mt-1">
                    Select up to {MAX_SEATS} seats.
                </p>
            </div>

            <Card className="p-5 mb-8">
                <SeatLegend />
            </Card>

            {categories.length === 0 ? (
                <EmptyState
                    title="No seats available"
                    message="There are no seats configured for this event."
                />
            ) : (
                <div className="space-y-8">
                    {categories.map((category) => (
                        <Card
                            key={category.id}
                            className="p-5"
                        >
                            <div className="flex flex-col sm:flex-row sm:justify-between gap-2 mb-6">
                                <div>
                                    <h2 className="text-xl font-bold">
                                        {category.name}
                                    </h2>

                                    <p className="text-blue-600 font-semibold">
                                        {formatPrice(category.price_paise)}
                                    </p>
                                </div>

                                <p className="text-sm text-gray-500">
                                    {Object.values(category.rows).flat().filter(
                                        (seat) => seat.status === "available"
                                    ).length} seats available
                                </p>
                            </div>

                            <div className="bg-gray-100 rounded-lg py-3 text-center text-sm font-semibold text-gray-500 mb-8">
                                FRONT / STAGE
                            </div>

                            <div className="space-y-3">
                                {Object.entries(category.rows).map(
                                    ([rowLabel, rowSeats]) => (
                                        <div
                                            key={rowLabel}
                                            className="flex items-center gap-3"
                                        >
                                            <div className="w-7 shrink-0 font-bold text-gray-600 text-sm">
                                                {rowLabel}
                                            </div>

                                            <div className="overflow-x-auto flex-1 pb-2">
                                                <div className="flex gap-2 min-w-max">
                                                    {rowSeats.map((seat) => (
                                                        <button
                                                            key={seat.id}
                                                            type="button"
                                                            title={`Row ${seat.row_label}, Seat ${seat.seat_number} — ${seat.status}`}
                                                            disabled={
                                                                seat.status.toLowerCase() !== "available" &&
                                                                !selectedSeats.includes(seat.id)
                                                            }
                                                            onClick={() => toggleSeat(seat)}
                                                            className={`
                                                                w-9 h-9 shrink-0
                                                                rounded-md border
                                                                text-xs font-semibold
                                                                transition
                                                                ${getSeatClass(seat)}
                                                            `}
                                                        >
                                                            {seat.seat_number}
                                                        </button>
                                                    ))}
                                                </div>
                                            </div>
                                        </div>
                                    )
                                )}
                            </div>
                        </Card>
                    ))}
                </div>
            )}

            {createHoldMutation.isError && (
                <div className="mb-4 rounded-lg bg-red-50 border border-red-200 p-4 text-sm text-red-700">
                    {createHoldMutation.error?.response?.data?.detail?.message ||
                        createHoldMutation.error?.response?.data?.message ||
                        "Unable to reserve these seats. Please try again."}
                </div>
            )}

            {/* Sticky selection summary */}
            <div className="fixed bottom-0 left-0 right-0 bg-white border-t shadow-lg z-40">
                <div className="max-w-7xl mx-auto px-4 py-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">

                    <div>
                        <p className="text-sm text-gray-500">
                            {selectedSeats.length} of {MAX_SEATS} seats selected
                        </p>

                        <p className="font-bold text-xl">
                            {formatPrice(totalPrice)}
                        </p>

                        <p className="text-xs text-gray-500">
                            {selectedSeatDetails.map(
                                (seat) => `${seat.row_label}-${seat.seat_number}`
                            ).join(", ") || "No seats selected"}
                        </p>
                    </div>

                    <button
                        type="button"
                        disabled={
                            selectedSeats.length === 0 ||
                            createHoldMutation.isPending
                        }
                        onClick={() => createHoldMutation.mutate(selectedSeats)}
                        className="bg-blue-600 text-white px-6 py-3 rounded-lg font-semibold disabled:bg-gray-300 disabled:cursor-not-allowed"
                    >
                        {createHoldMutation.isPending
                            ? "Reserving seats..."
                            : "Continue"}
                    </button>
                </div>
            </div>

        </main>
    );
}

export default Seats;