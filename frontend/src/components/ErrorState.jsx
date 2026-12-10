
function ErrorState({
    title = "Something went wrong",
    message = "We couldn't load the data. Please try again.",
    onRetry,
}) {
    return (
        <div className="flex flex-col items-center justify-center py-16 px-4 text-center">
            <div className="text-4xl mb-4">⚠️</div>

            <h2 className="text-lg font-semibold text-gray-800">
                {title}
            </h2>

            <p className="text-gray-500 mt-2 max-w-sm">
                {message}
            </p>

            {onRetry && (
                <button
                    onClick={onRetry}
                    className="mt-5 bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700"
                >
                    Try Again
                </button>
            )}
        </div>
    );
}

export default ErrorState;
