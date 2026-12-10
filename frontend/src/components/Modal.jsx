
function Modal({
    isOpen,
    onClose,
    title,
    children,
}) {
    if (!isOpen) return null;

    return (
        <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4"
            onMouseDown={(e) => {
                if (e.target === e.currentTarget) {
                    onClose();
                }
            }}
        >
            <div
                role="dialog"
                aria-modal="true"
                aria-labelledby="modal-title"
                className="bg-white rounded-xl shadow-xl w-full max-w-md p-6"
            >
                <div className="flex items-center justify-between mb-4">
                    <h2
                        id="modal-title"
                        className="text-lg font-semibold"
                    >
                        {title}
                    </h2>

                    <button
                        onClick={onClose}
                        className="text-gray-500 text-xl"
                        aria-label="Close modal"
                    >
                        ×
                    </button>
                </div>

                {children}
            </div>
        </div>
    );
}

export default Modal;
