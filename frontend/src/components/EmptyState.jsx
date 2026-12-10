
function EmptyState({
    title = "Nothing found",
    message = "There is nothing to display right now.",
    action,
}) {
    return (
        <div className="flex flex-col items-center justify-center py-16 px-4 text-center">
            <div className="text-4xl mb-4">📭</div>

            <h2 className="text-lg font-semibold text-gray-800">
                {title}
            </h2>

            <p className="text-gray-500 mt-2 max-w-sm">
                {message}
            </p>

            {action && (
                <div className="mt-5">
                    {action}
                </div>
            )}
        </div>
    );
}

export default EmptyState;
