
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { getOrder } from "../../api/orders";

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


export default function OrderDetails() {
    const { orderId } = useParams();
    const [elapsedSeconds, setElapsedSeconds] = useState(0);

    // Track how long we've been waiting for payment confirmation.
    useEffect(() => {
        const timer = setInterval(() => {
            setElapsedSeconds((current) => current + 1);
        }, 1000);

        return () => clearInterval(timer);
    }, []);

    const {
        data: order,
        isPending,
        isError,
        refetch,
    } = useQuery({
        queryKey: ["order", orderId],
        queryFn: () => getOrder(orderId),

        // Stop automatic polling once paid or after 60 seconds.
        refetchInterval: (query) => {
            const currentOrder = query.state.data;

            if (currentOrder?.status?.toLowerCase() === "paid") {
                return false;
            }

            if (elapsedSeconds >= 60) {
                return false;
            }

            return 2000;
        },
    });

    if (isPending) {
        return (
            <div className="flex justify-center py-24">
                <Spinner size="lg" />
            </div>
        );
    }

    if (isError || !order) {
        return (
            <ErrorState
                title="Unable to load order"
                message="We couldn't retrieve your order details."
                onRetry={refetch}
            />
        );
    }

    const isPaid = order.status.toLowerCase() === "paid";
    const isStillProcessing = !isPaid && elapsedSeconds >= 60;

    return (
        <main className="max-w-3xl mx-auto px-4 py-10">

            {/* Payment status */}
            <Card className="p-6 mb-6 text-center">

                {isPaid ? (
                    <>
                        <div className="text-5xl mb-3">
                            ✓
                        </div>

                        <h1 className="text-2xl font-bold text-green-700">
                            Payment successful!
                        </h1>

                        <p className="text-gray-500 mt-2">
                            Your booking has been confirmed.
                        </p>
                    </>
                ) : isStillProcessing ? (
                    <>
                        <h1 className="text-2xl font-bold">
                            Payment is still processing
                        </h1>

                        <p className="text-gray-500 mt-2">
                            We haven't received final confirmation yet.
                            Please check again shortly.
                        </p>

                        <button
                            type="button"
                            onClick={() => refetch()}
                            className="mt-5 bg-blue-600 text-white px-5 py-2 rounded-lg font-semibold"
                        >
                            Check status again
                        </button>
                    </>
                ) : (
                    <>
                        <div className="flex justify-center mb-4">
                            <Spinner size="lg" />
                        </div>

                        <h1 className="text-2xl font-bold">
                            Confirming payment...
                        </h1>

                        <p className="text-gray-500 mt-2">
                            Please wait while we confirm your booking.
                        </p>
                    </>
                )}

            </Card>

            {/* Order information */}
            <Card className="p-6 mb-6">
                <h2 className="text-xl font-bold mb-4">
                    Order details
                </h2>

                <div className="space-y-3">
                    <div className="flex justify-between gap-4">
                        <span className="text-gray-500">
                            Order ID
                        </span>

                        <span className="font-medium text-sm break-all text-right">
                            {order.id}
                        </span>
                    </div>

                    <div className="flex justify-between">
                        <span className="text-gray-500">
                            Event
                        </span>

                        <span className="font-medium text-right">
                            {order.event.title}
                        </span>
                    </div>

                    <div className="flex justify-between">
                        <span className="text-gray-500">
                            Amount
                        </span>

                        <span className="font-bold">
                            {formatPrice(order.amount_paise)}
                        </span>
                    </div>

                    <div className="flex justify-between">
                        <span className="text-gray-500">
                            Status
                        </span>

                        <span className="font-semibold capitalize">
                            {order.status.replaceAll("_", " ")}
                        </span>
                    </div>
                </div>
            </Card>

            {/* Booked seats */}
            <Card className="p-6 mb-6">
                <h2 className="text-xl font-bold mb-4">
                    {isPaid ? "Your tickets" : "Selected seats"}
                </h2>

                <div className="space-y-4">
                    {order.items.map((item) => (
                        <div
                            key={item.seat_id}
                            className="flex justify-between items-center border-b pb-3"
                        >
                            <div>
                                <p className="font-semibold">
                                    {item.category_name}
                                </p>

                                <p className="text-sm text-gray-500">
                                    Row {item.row_label}, Seat {item.seat_number}
                                </p>
                            </div>

                            <p className="font-medium">
                                {formatPrice(item.price_paise)}
                            </p>
                        </div>
                    ))}
                </div>
            </Card>

            {/* Ticket codes */}
            {isPaid && order.tickets.length > 0 && (
                <Card className="p-6 mb-6">
                    <h2 className="text-xl font-bold mb-4">
                        Ticket information
                    </h2>

                    <div className="space-y-4">
                        {order.tickets.map((ticket) => (
                            <div
                                key={ticket.id}
                                className="border rounded-lg p-4"
                            >
                                <p className="font-semibold">
                                    {ticket.category_name}
                                </p>

                                <p className="text-sm text-gray-500">
                                    Row {ticket.row_label}, Seat {ticket.seat_number}
                                </p>

                                <p className="text-sm mt-2">
                                    Ticket code:
                                </p>

                                <p className="font-mono font-bold break-all">
                                    {ticket.code}
                                </p>
                            </div>
                        ))}
                    </div>
                </Card>
            )}


            <div className="flex flex-wrap gap-3">

                {isPaid && order.tickets.length > 0 && (
                    <Link
                        to="/tickets"
                        className="inline-block bg-blue-600 text-white px-5 py-3 rounded-lg font-semibold"
                    >
                        View My Tickets
                    </Link>
                )}

                <Link
                    to="/"
                    className="inline-block border border-gray-300 px-5 py-3 rounded-lg font-semibold"
                >
                    Back to home
                </Link>

            </div>


        </main>
    );
}
