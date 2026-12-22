
import { useEffect, useRef } from "react";
import { Html5Qrcode } from "html5-qrcode";

export default function QRScanner({ onScan, enabled = true }) {
    const scannerRef = useRef(null);
    const onScanRef = useRef(onScan);

    useEffect(() => {
        onScanRef.current = onScan;
    }, [onScan]);

    useEffect(() => {
        if (!enabled) return;

        let scanner;
        let isMounted = true;

        async function startScanner() {
            try {
                scanner = new Html5Qrcode("ticket-qr-reader");
                scannerRef.current = scanner;

                await scanner.start(
                    { facingMode: "environment" },
                    {
                        fps: 10,
                        qrbox: { width: 250, height: 250 },
                        aspectRatio: 1,
                    },
                    (decodedText) => {
                        if (!isMounted) return;

                        // Stop scanning this QR and pass its signed token
                        // to the parent component.
                        onScanRef.current(decodedText);
                    },
                    () => {}
                );
            } catch (error) {
                if (isMounted) {
                    console.error("Unable to start camera:", error);
                }
            }
        }

        startScanner();

        return () => {
            isMounted = false;

            if (scanner) {
                const stopScanner = async () => {
                    try {
                        if (scanner.isScanning) {
                            await scanner.stop();
                        }

                        scanner.clear();
                    } catch (error) {
                        console.error("Error stopping scanner:", error);
                    }
                };

                stopScanner();
            }
        };
    }, [enabled]);

    return (
        <div className="rounded-xl border bg-white p-4">
            <h2 className="mb-3 font-semibold">
                Scan attendee QR code
            </h2>

            {enabled ? (
                <div
                    id="ticket-qr-reader"
                    className="w-full overflow-hidden rounded-lg"
                />
            ) : (
                <p className="py-8 text-center text-sm text-gray-500">
                    Scanner paused. Ready for the next check-in.
                </p>
            )}
        </div>
    );
}
