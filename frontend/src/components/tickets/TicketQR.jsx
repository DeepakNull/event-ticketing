
import { QRCodeSVG } from "qrcode.react";

export default function TicketQR({ token }) {
    if (!token) {
        return (
            <p className="text-sm text-red-500">
                QR code unavailable.
            </p>
        );
    }

    return (
        <div className="flex flex-col items-center rounded-lg bg-white p-3">
            <QRCodeSVG
                value={token}
                size={180}
                level="M"
                includeMargin
            />

            <p className="mt-2 text-xs text-gray-500">
                Show this QR code at the entrance
            </p>
        </div>
    );
}
