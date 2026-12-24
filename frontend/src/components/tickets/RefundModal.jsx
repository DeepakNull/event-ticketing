import { useState } from "react";

export default function RefundModal({
    open,
    onClose,
    onConfirm,
    isPending,
    error,
}) {
    const [reason, setReason] = useState("");

    if (!open) return null;

    function handleSubmit(e) {
        e.preventDefault();
        onConfirm(reason.trim() || null);
    }

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
            <div
                role="dialog"
                aria-modal="true"
                aria-labelledby="refund-title"
                className="w-full max-w-md rounded-xl bg-white p-6 shadow-xl"
            >
                <h2
                    id="refund-title"
                    className="text-xl font-bold text-gray-900"
                >
                    Request Refund
                </h2>

                <p className="mt-3 text-sm text-gray-600">
                    Are you sure you want to request a refund?
                </p>

                <div className="mt-4 rounded-lg bg-yellow-50 p-3 text-sm text-yellow-800">
                    <p className="font-semibold">Important</p>

                    <ul className="mt-1 list-disc pl-5">
                        <li>The entire order will be refunded.</li>
                        <li>All tickets belonging to this order will be cancelled if the refund is accepted.</li>
                        <li>Refund eligibility is subject to the event's refund policy.</li>
                    </ul>
                </div>

                <form onSubmit={handleSubmit}>
                    <label
                        htmlFor="refund-reason"
                        className="mt-5 block text-sm font-medium"
                    >
                        Reason (optional)
                    </label>

                    <textarea
                        id="refund-reason"
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        maxLength={200}
                        rows={3}
                        placeholder="Tell us why you're requesting a refund..."
                        disabled={isPending}
                        className="mt-2 w-full rounded-lg border p-3 text-sm outline-none focus:border-gray-500"
                    />

                    <p className="mt-1 text-right text-xs text-gray-400">
                        {reason.length}/200
                    </p>

                    {error && (
                        <p className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-600">
                            {error}
                        </p>
                    )}

                    <div className="mt-6 flex justify-end gap-3">
                        <button
                            type="button"
                            onClick={onClose}
                            disabled={isPending}
                            className="rounded-lg border px-4 py-2 text-sm font-medium hover:bg-gray-100 disabled:opacity-50"
                        >
                            Cancel
                        </button>

                        <button
                            type="submit"
                            disabled={isPending}
                            className="rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50"
                        >
                            {isPending ? "Processing..." : "Confirm Refund"}
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
}