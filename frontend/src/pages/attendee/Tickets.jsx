
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { requestRefund } from "../../api/tickets";
import RefundModal from "../../components/tickets/RefundModal";

import { useQuery } from "@tanstack/react-query";
import { getMyTickets } from "../../api/tickets";
import TicketCard from "../../components/tickets/TicketCard";


function groupTicketsByOrder(tickets) {
    return tickets.reduce((groups, ticket) => {
        const orderId = ticket.order_id;

        if (!groups[orderId]) {
            groups[orderId] = [];
        }

        groups[orderId].push(ticket);

        return groups;
    }, {});
}

export default function Tickets() {
    const [selectedOrder, setSelectedOrder] = useState(null);
    const [refundMessage, setRefundMessage] = useState("");

    const queryClient = useQueryClient();

    const refundMutation = useMutation({
        mutationFn: ({ orderId, reason }) =>
            requestRefund(orderId, reason),

        onSuccess: (data) => {
            setSelectedOrder(null);

            if (data.refund_status === "processed") {
                setRefundMessage("Refund processed successfully.");
            } else if (data.refund_status === "pending") {
                setRefundMessage("Your refund request is pending processing.");
            } else {
                setRefundMessage("Refund request submitted.");
            }

            queryClient.invalidateQueries({
                queryKey: ["my-tickets"],
            });
        },
    });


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

            {refundMessage && (
                <p className="mb-4 rounded-lg bg-green-50 p-3 text-sm text-green-700">
                    {refundMessage}
                </p>
            )}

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

                        <div className="space-y-6">
                            {Object.entries(groupTicketsByOrder(event.tickets)).map(
                                ([orderId, orderTickets]) => (
                                    <div
                                        key={orderId}
                                        className="rounded-xl border border-gray-200 p-4"
                                    >
                                        <div className="mb-4">
                                            <p className="text-sm font-semibold text-gray-700">
                                                Order
                                            </p>
                                            <p className="break-all font-mono text-xs text-gray-500">
                                                {orderId}
                                            </p>
                                        </div>

                                        <div className="grid gap-5 sm:grid-cols-2">
                                            {orderTickets.map(ticket => (
                                                <TicketCard
                                                    key={ticket.id}
                                                    event={event.event}
                                                    ticket={ticket}
                                                />
                                            ))}
                                        </div>
                                        {orderTickets.every(ticket => ticket.status === "valid") && (
                                            <div className="mt-5 border-t pt-4">
                                                <button
                                                    onClick={() => {
                                                        refundMutation.reset();
                                                        setRefundMessage("");
                                                        setSelectedOrder(orderId);
                                                    }}
                                                    className="rounded-lg border border-red-300 px-4 py-2 text-sm font-medium text-red-600 hover:bg-red-50"
                                                >
                                                    Request Refund for Entire Order
                                                </button>
                                            </div>
                                        )}

                                        {orderTickets.some(ticket => ticket.status === "used") && (
                                            <p className="mt-4 text-sm text-gray-500">
                                                This order cannot be refunded because at least one ticket has already been used.
                                            </p>
                                        )}
                                    </div>

                                )
                            )}
                        </div>
                    </section>
                ))}
            </div>
            <RefundModal
                open={Boolean(selectedOrder)}
                onClose={() => setSelectedOrder(null)}
                onConfirm={(reason) =>
                    refundMutation.mutate({
                        orderId: selectedOrder,
                        reason,
                    })
                }
                isPending={refundMutation.isPending}
                error={
                    refundMutation.error?.response?.data?.detail ||
                    refundMutation.error?.message ||
                    ""
                }
            />
        </div>
    );
}
