
function Button({
    children,
    variant = "primary",
    type = "button",
    disabled = false,
    loading = false,
    onClick,
    className = "",
}) {
    const variants = {
        primary: "bg-blue-600 text-white hover:bg-blue-700",
        secondary: "bg-gray-200 text-gray-800 hover:bg-gray-300",
        danger: "bg-red-600 text-white hover:bg-red-700",
        outline: "border border-gray-300 text-gray-700 hover:bg-gray-100",
    };

    return (
        <button
            type={type}
            onClick={onClick}
            disabled={disabled || loading}
            className={`
                px-4 py-2 rounded-lg font-medium transition
                disabled:opacity-50 disabled:cursor-not-allowed
                ${variants[variant]}
                ${className}
            `}
        >
            {loading ? "Please wait..." : children}
        </button>
    );
}

export default Button;
