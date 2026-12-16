import api from "./axios";

export async function createHold(eventId, seatIds) {
    const response = await api.post(
        `/api/v1/events/${eventId}/holds`,
        {
            seat_ids: seatIds,
        }
    );

    return response.data;
}

export async function getHold(holdId) {
    const response = await api.get(
        `/api/v1/holds/${holdId}`
    );

    return response.data;
}

export async function releaseHold(holdId) {
    const response = await api.delete(
        `/api/v1/holds/${holdId}`
    );

    return response.status;
}

export async function getMyHolds() {
    const response = await api.get("/api/v1/me/holds");
    return response.data;
}
