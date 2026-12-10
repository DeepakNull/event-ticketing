
function Toast({
    message,
    type = "success",
    onClose,
}) {
    if (!message) return null;

    const styles = {
        success: "bg-green-100 text-green-800 border-green-300",
        error: "bg-red-100 text-red-800 border-red-300",
        info: "bg-blue-100 text-blue-800 border-blue-300",
    };

    return (
        <div
            role="status"
            className={`
                fixed top-5 right-5 z-50
                max-w-sm w-[calc(100%-2.5rem)]
                border rounded-lg p-4 shadow-lg
                flex items-center justify-between gap-4
                ${styles[type]}
            `}
        >
            <p>{message}</p>

            <button
                onClick={onClose}
                className="font-bold"
                aria-label="Close notification"
            >
                ×
            </button>
        </div>
    );
}

export default Toast;
