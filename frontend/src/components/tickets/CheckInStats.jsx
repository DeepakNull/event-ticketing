
import { useQuery } from "@tanstack/react-query";
import { getCheckInStats } from "../../api/tickets";

export default function CheckInStats({ eventId }) {
    const {
        data: stats,
        isPending,
        isError,
    } = useQuery({
        queryKey: ["check-in-stats", eventId],
        queryFn: () => getCheckInStats(eventId),
        refetchInterval: 3000,
    });

    if (isPending) {
        return (
            <div className="rounded-xl border bg-white p-5">
                Loading check-in statistics...
            </div>
        );
    }

    if (isError) {
        return (
            <div className="rounded-xl border bg-red-50 p-5 text-red-700">
                Unable to load check-in statistics.
            </div>
        );
    }

    const cards = [
        {
            label: "Tickets sold",
            value: stats.sold,
            style: "bg-blue-50 text-blue-700",
        },
        {
            label: "Checked in",
            value: stats.checked_in,
            style: "bg-green-50 text-green-700",
        },
        {
            label: "Remaining",
            value: stats.remaining,
            style: "bg-yellow-50 text-yellow-700",
        },
        {
            label: "Refunded",
            value: stats.refunded,
            style: "bg-red-50 text-red-700",
        },
    ];

    const progress =
        stats.sold > 0
            ? Math.round((stats.checked_in / stats.sold) * 100)
            : 0;

    return (
        <div className="space-y-5">
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                {cards.map((card) => (
                    <div
                        key={card.label}
                        className={`rounded-xl p-4 ${card.style}`}
                    >
                        <p className="text-sm font-medium">
                            {card.label}
                        </p>

                        <p className="mt-2 text-3xl font-bold">
                            {card.value}
                        </p>
                    </div>
                ))}
            </div>

            <div className="rounded-xl border bg-white p-5">
                <div className="mb-2 flex justify-between text-sm">
                    <span className="font-semibold">
                        Check-in progress
                    </span>

                    <span className="font-bold">
                        {progress}%
                    </span>
                </div>

                <div className="h-3 overflow-hidden rounded-full bg-gray-100">
                    <div
                        className="h-full rounded-full bg-green-500 transition-all duration-500"
                        style={{ width: `${progress}%` }}
                    />
                </div>

                <p className="mt-2 text-xs text-gray-500">
                    {stats.checked_in} of {stats.sold} tickets checked in
                </p>
            </div>
        </div>
    );
}
