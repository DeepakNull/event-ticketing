
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getHold, releaseHold } from "../../api/holds";
import {
    createCheckout,
    verifyPayment,
} from "../../api/orders";

import { useAuth } from "../../context/AuthContext";
import loadRazorpay from "../../utils/loadRazorpay";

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
    const navigate = useNavigate();
    const queryClient = useQueryClient();
    const { user } = useAuth();

    const [secondsLeft, setSecondsLeft] = useState(0);
    const [isProcessing, setIsProcessing] = useState(false);
    const [orderCreated, setOrderCreated] = useState(false);
    const [paymentError, setPaymentError] = useState("");
    const [paymentMessage, setPaymentMessage] = useState("");
    const [verificationDetails, setVerificationDetails] = useState(null);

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

    // Verify a successful Razorpay payment with the backend.
    async function submitVerification(orderId, paymentDetails) {
        setPaymentError("");
        setPaymentMessage("Verifying your payment...");

        try {
            await verifyPayment(orderId, paymentDetails);

            navigate(`/orders/${orderId}`);
        } catch (error) {
            console.error("Payment verification failed:", error);

            setVerificationDetails({
                orderId,
                paymentDetails,
            });

            setPaymentMessage("");

            setPaymentError(
                "Payment may have succeeded, but verification could not be completed. Please retry verification before attempting another payment."
            );
        }
    }

    // Create the backend order and open Razorpay.
    async function handlePayment() {
        setIsProcessing(true);
        setPaymentError("");
        setPaymentMessage("");

        try {
            const checkout = await createCheckout(holdId);

            setOrderCreated(true);

            // Refresh the hold because checkout may extend its expiry.
            await refetch();

            // Free bookings are fulfilled directly by the backend.
            if (!checkout.requires_payment) {
                navigate(`/orders/${checkout.order_id}`);
                return;
            }

            // Load Razorpay's checkout SDK.
            const loaded = await loadRazorpay();

            if (!loaded) {
                throw new Error(
                    "Unable to load Razorpay. Please check your internet connection and try again."
                );
            }

            const options = {
                key: checkout.key_id,
                amount: checkout.amount_paise,
                currency: checkout.currency,
                name: "Event Tickets",
                description: `Booking payment`,
                order_id: checkout.gateway_order_id,

                prefill: {
                    name: user?.name || "",
                    email: user?.email || "",
                },

                theme: {
                    color: "#2563eb",
                },

                handler: async function (response) {
                    await submitVerification(
                        checkout.order_id,
                        response
                    );
                },

                modal: {
                    ondismiss: function () {
                        setPaymentMessage(
                            "Payment window closed. Your order is still available for retry."
                        );
                    },
                },
            };

            const razorpay = new window.Razorpay(options);

            razorpay.on("payment.failed", function (response) {
                setPaymentError(
                    response.error?.description ||
                    "Payment failed. You can try again."
                );
            });

            razorpay.open();
        } catch (error) {
            console.error("Checkout failed:", error);

            setPaymentError(
                error.response?.data?.detail ||
                error.message ||
                "Unable to start checkout. Please try again."
            );
        } finally {
            setIsProcessing(false);
        }
    }

    // Retry verification without making another payment.
    async function handleRetryVerification() {
        if (!verificationDetails) return;

        await submitVerification(
            verificationDetails.orderId,
            verificationDetails.paymentDetails
        );
    }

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
    const isFree = hold.total_paise === 0;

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

                <p
                    className={`text-4xl font-bold tabular-nums ${isInactive
                            ? "text-red-600"
                            : "text-blue-600"
                        }`}
                >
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

            {/* Payment and hold actions */}
            <Card className="p-6">
                <p className="text-sm text-gray-500 mb-4">
                    Hold status:{" "}
                    <span className="font-semibold text-gray-800">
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
                    <>
                        {/* Payment button */}
                        <button
                            type="button"
                            disabled={
                                isInactive ||
                                isProcessing ||
                                !!verificationDetails
                            }
                            onClick={handlePayment}
                            className="w-full bg-blue-600 text-white px-5 py-3 rounded-lg font-semibold disabled:bg-gray-300 disabled:cursor-not-allowed"
                        >
                            {isProcessing
                                ? "Preparing checkout..."
                                : isFree
                                    ? "Reserve free"
                                    : `Pay ${formatPrice(hold.total_paise)}`}
                        </button>

                        {/* Release seats only before an order exists */}
                        {!orderCreated && (
                            <button
                                type="button"
                                disabled={
                                    isInactive ||
                                    releaseMutation.isPending
                                }
                                onClick={() => releaseMutation.mutate()}
                                className="w-full mt-3 bg-red-600 text-white px-5 py-3 rounded-lg font-semibold disabled:bg-gray-300 disabled:cursor-not-allowed"
                            >
                                {releaseMutation.isPending
                                    ? "Releasing seats..."
                                    : "Release seats"}
                            </button>
                        )}
                    </>
                )}

                {paymentMessage && (
                    <p className="text-blue-700 text-sm mt-4">
                        {paymentMessage}
                    </p>
                )}

                {paymentError && (
                    <p className="text-red-600 text-sm mt-4">
                        {paymentError}
                    </p>
                )}

                {verificationDetails && (
                    <button
                        type="button"
                        disabled={isProcessing}
                        onClick={handleRetryVerification}
                        className="w-full mt-3 border border-blue-600 text-blue-600 px-5 py-3 rounded-lg font-semibold disabled:opacity-50"
                    >
                        Retry payment verification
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
