
import TicketQR from "./TicketQR";


function formatDate(date) {
    return new Date(date).toLocaleString("en-IN", {
        dateStyle: "medium",
        timeStyle: "short",
    });
}

export default function TicketCard({ event, ticket }) {
    // const [isRefundModalOpen, setIsRefundModalOpen] = useState(false);
    // const [refundMessage, setRefundMessage] = useState("");

    // const queryClient = useQueryClient();

    const statusStyles = {
        valid: "bg-green-100 text-green-700",
        used: "bg-gray-100 text-gray-700",
        refunded: "bg-red-100 text-red-700",
    };

    return (
        <div className="overflow-hidden rounded-xl border bg-white shadow-sm">

            {/* Ticket header */}
            <div className="border-b border-dashed bg-gray-50 p-4">
                <div className="flex items-start justify-between gap-3">
                    <div>
                        <h3 className="font-bold text-lg">
                            {event.title}
                        </h3>

                        <p className="mt-1 text-sm text-gray-500">
                            {event.venue}
                        </p>
                    </div>

                    <span
                        className={`shrink-0 rounded-full px-3 py-1 text-xs font-semibold ${statusStyles[ticket.status] ||
                            "bg-gray-100 text-gray-700"
                            }`}
                    >
                        {ticket.status.toUpperCase()}
                    </span>
                </div>
            </div>

            {/* Ticket details */}
            <div className="p-4">
                <p className="text-sm text-gray-500">Event date</p>
                <p className="font-medium">
                    {formatDate(event.starts_at)}
                </p>

                <div className="my-4 grid grid-cols-2 gap-4">
                    <div>
                        <p className="text-sm text-gray-500">Category</p>
                        <p className="font-semibold">
                            {ticket.category_name}
                        </p>
                    </div>

                    <div>
                        <p className="text-sm text-gray-500">Seat</p>
                        <p className="font-semibold">
                            {ticket.seat_label || "General admission"}
                        </p>
                    </div>
                </div>

                <div className="border-t pt-4">
                    <p className="text-xs text-gray-500">
                        Ticket code
                    </p>

                    <p className="font-mono font-bold break-all">
                        {ticket.code}
                    </p>
                </div>

                {/* QR code */}
                {ticket.status === "valid" && (
                    <div className="mt-4 flex justify-center border-t pt-4">
                        <TicketQR token={ticket.qr_token} />
                    </div>
                )}

                {/* {ticket.status === "valid" && (
                    <div className="mt-4 border-t pt-4">
                        <button
                            onClick={() => {
                                setRefundMessage("");
                                setIsRefundModalOpen(true);
                            }}
                            className="w-full rounded-lg border border-red-300 px-4 py-2 text-sm font-medium text-red-600 hover:bg-red-50"
                        >
                            Request Refund
                        </button>
                    </div>
                )} */}



                {ticket.status === "used" && ticket.used_at && (
                    <p className="mt-3 text-center text-xs text-gray-500">
                        Checked in: {formatDate(ticket.used_at)}
                    </p>
                )}
            </div>

            <div className="border-t bg-gray-50 px-4 py-2 text-center">
                <p className="text-xs text-gray-400">
                    Ticket ID: {ticket.id}
                </p>
            </div>
        </div>
    );
}
