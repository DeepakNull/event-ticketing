import api from "./axios";

export async function getEvents({ q = "", page = 1, page_size = 12 }) {
    const response = await api.get("/api/v1/events", {
        params: {
            q: q || undefined,
            page,
            page_size,
        },
    });

    return response.data;
}


export async function getEventById(id) {
    const response = await api.get(`/api/v1/events/${id}`);
    return response.data;
}


//Organizer's api endpoints
export async function getMyEvents() {
    const response = await api.get("/api/v1/me/events");
    return response.data;
}

export async function publishEvent(id) {
    const response = await api.post(
        `/api/v1/events/${id}/publish`
    );

    return response.data;
}

export async function unpublishEvent(id) {
    const response = await api.post(
        `/api/v1/events/${id}/unpublish`
    );

    return response.data;
}

export async function createEvent(eventData) {
    const response = await api.post(
        "/api/v1/events",
        eventData
    );

    return response.data;
}


export async function getSeats(eventId) {
    const response = await api.get(
        `/api/v1/events/${eventId}/seats`
    );

    return response.data;
}