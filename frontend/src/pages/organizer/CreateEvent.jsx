
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { createEvent } from "../../api/events";
import Card from "../../components/Card";
import Button from "../../components/Button";


const initialCategory = {
    name: "",
    price: "",
    rows: "",
    seats_per_row: "",
};


function CreateEvent() {
    const navigate = useNavigate();
    const queryClient = useQueryClient();

    const [title, setTitle] = useState("");
    const [description, setDescription] = useState("");
    const [venue, setVenue] = useState("");
    const [startsAt, setStartsAt] = useState("");
    const [bannerUrl, setBannerUrl] = useState("");

    const [categories, setCategories] = useState([
        { ...initialCategory },
    ]);

    const [error, setError] = useState("");

    const createMutation = useMutation({
        mutationFn: createEvent,

        onSuccess: () => {
            queryClient.invalidateQueries({
                queryKey: ["my-events"],
            });

            queryClient.invalidateQueries({
                queryKey: ["events"],
            });

            navigate("/organizer/events");
        },

        onError: (err) => {
            const detail = err.response?.data?.detail;

            if (Array.isArray(detail)) {
                setError(detail.map((e) => e.msg).join(", "));
            } else {
                setError(detail || "Unable to create event.");
            }
        },
    });


    // Update a particular category
    function updateCategory(index, field, value) {
        setCategories((previous) =>
            previous.map((category, i) =>
                i === index
                    ? { ...category, [field]: value }
                    : category
            )
        );
    }


    // Add a new category
    function addCategory() {
        setCategories((previous) => [
            ...previous,
            { ...initialCategory },
        ]);
    }


    // Remove a category
    function removeCategory(index) {
        setCategories((previous) =>
            previous.filter((_, i) => i !== index)
        );
    }


    // Calculate total seats
    const totalSeats = categories.reduce((total, category) => {
        const rows = Number(category.rows) || 0;
        const seats = Number(category.seats_per_row) || 0;

        return total + rows * seats;
    }, 0);


    function handleSubmit(e) {
        e.preventDefault();
        setError("");

        // Validate categories
        for (const category of categories) {
            if (!category.name.trim()) {
                setError("Every category must have a name.");
                return;
            }

            // if (
            //     category.price === "" ||
            //     !Number.isFinite(Number(category.price)) ||
            //     Number(category.price) <= 0
            // ) {
            //     setError("Category prices must be greater than zero.");
            //     return;
            // }

            if (
                !Number.isInteger(Number(category.rows)) ||
                Number(category.rows) <= 0
            ) {
                setError("Rows must be a positive whole number.");
                return;
            }

            if (
                !Number.isInteger(Number(category.seats_per_row)) ||
                Number(category.seats_per_row) <= 0
            ) {
                setError("Seats per row must be a positive whole number.");
                return;
            }
        }

        if (categories.length === 0) {
            setError("Add at least one ticket category.");
            return;
        }

        if (!startsAt || new Date(startsAt) <= new Date()) {
            setError("Please select a future event date and time.");
            return;
        }

        // Convert frontend data into backend request format
        const payload = {
            title: title.trim(),
            description: description.trim(),
            venue: venue.trim(),
            starts_at: new Date(startsAt).toISOString(),
            banner_url: bannerUrl.trim(),
            categories: categories.map((category) => ({
                name: category.name.trim(),
                price_paise: Math.round(Number(category.price) * 100),
                rows: Number(category.rows),
                seats_per_row: Number(category.seats_per_row),
            })),
        };

        createMutation.mutate(payload);
    }


    return (
        <main className="max-w-3xl mx-auto px-4 py-8">

            <div className="mb-8">
                <h1 className="text-3xl font-bold">
                    Create Event
                </h1>

                <p className="text-gray-500 mt-2">
                    Add your event details and ticket categories.
                </p>
            </div>


            <form onSubmit={handleSubmit} className="space-y-6">

                {/* Basic event information */}
                <Card className="p-5 space-y-5">

                    <h2 className="text-xl font-semibold">
                        Event Information
                    </h2>

                    <div>
                        <label className="block text-sm font-medium mb-2">
                            Event title
                        </label>

                        <input
                            type="text"
                            value={title}
                            onChange={(e) => setTitle(e.target.value)}
                            required
                            maxLength={200}
                            placeholder="Enter event title"
                            className="w-full border rounded-lg p-3"
                        />
                    </div>

                    <div>
                        <label className="block text-sm font-medium mb-2">
                            Description
                        </label>

                        <textarea
                            value={description}
                            onChange={(e) => setDescription(e.target.value)}
                            rows={4}
                            placeholder="Describe your event"
                            className="w-full border rounded-lg p-3"
                        />
                    </div>

                    <div>
                        <label className="block text-sm font-medium mb-2">
                            Venue
                        </label>

                        <input
                            type="text"
                            value={venue}
                            onChange={(e) => setVenue(e.target.value)}
                            required
                            placeholder="Event location"
                            className="w-full border rounded-lg p-3"
                        />
                    </div>

                    <div>
                        <label className="block text-sm font-medium mb-2">
                            Event date and time
                        </label>

                        <input
                            type="datetime-local"
                            value={startsAt}
                            onChange={(e) => setStartsAt(e.target.value)}
                            required
                            min={new Date(
                                Date.now() - new Date().getTimezoneOffset() * 60000
                            ).toISOString().slice(0, 16)}
                            className="w-full border rounded-lg p-3"
                        />

                        <p className="text-xs text-gray-500 mt-1">
                            Select the event time in your local timezone.
                        </p>
                    </div>

                    <div>
                        <label className="block text-sm font-medium mb-2">
                            Banner image URL
                        </label>

                        <input
                            type="url"
                            value={bannerUrl}
                            onChange={(e) => setBannerUrl(e.target.value)}
                            placeholder="https://example.com/banner.jpg"
                            className="w-full border rounded-lg p-3"
                        />
                    </div>

                </Card>


                {/* Ticket categories */}
                <Card className="p-5 space-y-5">

                    <div>
                        <h2 className="text-xl font-semibold">
                            Ticket Categories
                        </h2>

                        <p className="text-sm text-gray-500 mt-1">
                            Add one or more ticket categories.
                        </p>
                    </div>


                    {categories.map((category, index) => (
                        <div
                            key={index}
                            className="border rounded-lg p-4 space-y-4"
                        >

                            <div className="flex items-center justify-between">
                                <h3 className="font-semibold">
                                    Category {index + 1}
                                </h3>

                                <button
                                    type="button"
                                    onClick={() => removeCategory(index)}
                                    className="text-red-600 text-sm hover:text-red-800"
                                >
                                    Remove
                                </button>
                            </div>


                            <div>
                                <label className="block text-sm font-medium mb-2">
                                    Category name
                                </label>

                                <input
                                    type="text"
                                    value={category.name}
                                    onChange={(e) =>
                                        updateCategory(index, "name", e.target.value)
                                    }
                                    placeholder="General, VIP, Premium..."
                                    required
                                    className="w-full border rounded-lg p-3"
                                />
                            </div>


                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">

                                <div>
                                    <label className="block text-sm font-medium mb-2">
                                        Price (₹)
                                    </label>

                                    <input
                                        type="number"
                                        min="0"
                                        step="0.01"
                                        value={category.price}
                                        onChange={(e) =>
                                            updateCategory(index, "price", e.target.value)
                                        }
                                        required
                                        placeholder="500"
                                        className="w-full border rounded-lg p-3"
                                    />
                                </div>

                                <div>
                                    <label className="block text-sm font-medium mb-2">
                                        Rows
                                    </label>

                                    <input
                                        type="number"
                                        min="1"
                                        step="1"
                                        value={category.rows}
                                        onChange={(e) =>
                                            updateCategory(index, "rows", e.target.value)
                                        }
                                        required
                                        placeholder="10"
                                        className="w-full border rounded-lg p-3"
                                    />
                                </div>

                                <div>
                                    <label className="block text-sm font-medium mb-2">
                                        Seats per row
                                    </label>

                                    <input
                                        type="number"
                                        min="1"
                                        step="1"
                                        value={category.seats_per_row}
                                        onChange={(e) =>
                                            updateCategory(index, "seats_per_row", e.target.value)
                                        }
                                        required
                                        placeholder="10"
                                        className="w-full border rounded-lg p-3"
                                    />
                                </div>

                            </div>


                            <div className="bg-gray-50 rounded-lg p-3">
                                <p className="text-sm text-gray-500">
                                    Total seats in this category
                                </p>

                                <p className="text-lg font-bold">
                                    {(Number(category.rows) || 0) *
                                        (Number(category.seats_per_row) || 0)}
                                </p>
                            </div>

                        </div>
                    ))}


                    <Button
                        type="button"
                        variant="outline"
                        onClick={addCategory}
                        className="w-full"
                    >
                        + Add Category
                    </Button>


                    {/* Total seats preview */}
                    <div className="bg-blue-50 border border-blue-200 rounded-lg p-4">
                        <p className="text-sm text-blue-700">
                            Total seats across all categories
                        </p>

                        <p className="text-3xl font-bold text-blue-700 mt-1">
                            {totalSeats}
                        </p>
                    </div>

                </Card>


                {/* Error message */}
                {error && (
                    <div className="bg-red-100 text-red-700 p-4 rounded-lg">
                        {error}
                    </div>
                )}


                {/* Submit */}
                <div className="flex flex-col sm:flex-row gap-3">
                    <Button
                        type="button"
                        variant="outline"
                        className="flex-1"
                        onClick={() => navigate("/organizer/events")}
                    >
                        Cancel
                    </Button>

                    <Button
                        type="submit"
                        loading={createMutation.isPending}
                        disabled={createMutation.isPending}
                        className="flex-1"
                    >
                        Create Event
                    </Button>
                </div>

            </form>

        </main>
    );
}

export default CreateEvent;
