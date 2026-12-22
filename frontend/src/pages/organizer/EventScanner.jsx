
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useParams } from "react-router-dom";

import ScanResult from "../../components/tickets/ScanResult";
import QRScanner from "../../components/tickets/QRScanner";
import CheckInStats from "../../components/tickets/CheckInStats";

import { checkInTicket } from "../../api/tickets";

export default function EventScanner() {
    const { id } = useParams();

    const [ticketCode, setTicketCode] = useState("");
    const [scanResult, setScanResult] = useState(null);

    const checkInMutation = useMutation({
        mutationFn: (payload) => checkInTicket(id, payload),

        onSuccess: (response) => {
            setScanResult(response.data);
            setTicketCode("");
        },

        onError: () => {
            setScanResult({
                result: "ERROR",
                message: "Something went wrong. Please try again.",
            });
        },
    });

    function handleManualCheckIn(e) {
        e.preventDefault();

        const code = ticketCode.trim();

        if (!code) return;

        setScanResult(null);

        checkInMutation.mutate({
            ticket_code: code,
        });
    }

    function handleQRScan(token) {
        if (checkInMutation.isPending || scanResult) return;

        checkInMutation.mutate({
            token: token,
        });
    }

    return (
        <main className="mx-auto max-w-3xl px-4 py-10">
            <h1 className="text-2xl font-bold">
                Event Check-in
            </h1>

            <p className="mt-2 text-gray-500">
                Enter an attendee's ticket code to validate their ticket.
            </p>

            <div className="mt-8">
                <CheckInStats eventId={id} />
            </div>

            <QRScanner
                onScan={handleQRScan}
                enabled={!checkInMutation.isPending && !scanResult}
            />

            <form
                onSubmit={handleManualCheckIn}
                className="mt-8 rounded-xl border bg-white p-6 shadow-sm"
            >
                <label className="mb-2 block text-sm font-semibold">
                    Ticket code
                </label>

                <input
                    type="text"
                    value={ticketCode}
                    onChange={(e) => setTicketCode(e.target.value)}
                    placeholder="Enter ticket code"
                    className="w-full rounded-lg border px-4 py-3 outline-none focus:border-blue-500"
                />

                <button
                    type="submit"
                    disabled={!ticketCode.trim() || checkInMutation.isPending}
                    className="mt-4 w-full rounded-lg bg-blue-600 px-5 py-3 font-semibold text-white disabled:opacity-50"
                >
                    {checkInMutation.isPending
                        ? "Checking ticket..."
                        : "Validate ticket"}
                </button>
            </form>

            <ScanResult result={scanResult} />

            {scanResult && (
                <button
                    type="button"
                    onClick={() => setScanResult(null)}
                    className="mt-4 w-full rounded-lg border px-5 py-3 font-semibold"
                >
                    Scan next ticket
                </button>
            )}
        </main>
    );
}
