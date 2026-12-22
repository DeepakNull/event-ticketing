
const resultStyles = {
    VALID: {
        container: "bg-green-50 border-green-300",
        heading: "text-green-800",
        icon: "✓",
        title: "VALID TICKET",
    },
    ALREADY_USED: {
        container: "bg-red-50 border-red-300",
        heading: "text-red-800",
        icon: "✕",
        title: "ALREADY USED",
    },
    REFUNDED: {
        container: "bg-red-50 border-red-300",
        heading: "text-red-800",
        icon: "✕",
        title: "REFUNDED TICKET",
    },
    WRONG_EVENT: {
        container: "bg-red-50 border-red-300",
        heading: "text-red-800",
        icon: "✕",
        title: "WRONG EVENT",
    },
    INVALID_TOKEN: {
        container: "bg-red-50 border-red-300",
        heading: "text-red-800",
        icon: "✕",
        title: "INVALID TICKET",
    },
    ERROR: {
        container: "bg-yellow-50 border-yellow-300",
        heading: "text-yellow-800",
        icon: "!",
        title: "CHECK-IN ERROR",
    },
};

export default function ScanResult({ result }) {
    if (!result) return null;

    const style = resultStyles[result.result] || resultStyles.ERROR;
    const ticket = result.ticket;

    return (
        <div
            className={`mt-6 rounded-2xl border-2 p-6 text-center ${style.container}`}
        >
            <div className={`text-6xl font-bold ${style.heading}`}>
                {style.icon}
            </div>

            <h2 className={`mt-3 text-2xl font-extrabold ${style.heading}`}>
                {style.title}
            </h2>

            <p className="mt-2 text-gray-700">
                {result.message}
            </p>

            {ticket && (
                <div className="mt-5 rounded-xl bg-white p-4 text-left">
                    <p className="font-semibold text-lg">
                        {ticket.attendee_name}
                    </p>

                    <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
                        <div>
                            <p className="text-gray-500">Category</p>
                            <p className="font-semibold">
                                {ticket.category_name}
                            </p>
                        </div>

                        <div>
                            <p className="text-gray-500">Seat</p>
                            <p className="font-semibold">
                                {ticket.seat_label || "General admission"}
                            </p>
                        </div>
                    </div>
                </div>
            )}

            {result.used_at && (
                <p className="mt-4 text-sm font-medium text-red-700">
                    Previously checked in:{" "}
                    {new Date(result.used_at).toLocaleString("en-IN")}
                </p>
            )}

            <p className="mt-5 text-xs text-gray-500">
                {new Date().toLocaleTimeString("en-IN")}
            </p>
        </div>
    );
}
