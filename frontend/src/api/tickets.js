
import api from "./axios";


export async function getMyTickets() {
    const response = await api.get("/api/v1/me/tickets");
    return response.data;
}

export async function getTicket(ticketId) {
    const response = await api.get(`/api/v1/tickets/${ticketId}`);
    return response.data;
}


export async function checkInTicket(eventId, payload) {
    const response = await api.post(
        `/api/v1/events/${eventId}/check-in`,
        payload,
        {
            validateStatus: () => true,
        }
    );

    return {
        status: response.status,
        data: response.data,
    };
}

// Fetch live check-in statistics for an event
export async function getCheckInStats(eventId) {
    const response = await api.get(
        `/api/v1/events/${eventId}/check-in/stats`
    );

    return response.data;
}



export async function requestRefund(orderId, reason = null) {
    const response = await api.post(
        `/api/v1/orders/${orderId}/refund`,
        reason ? { reason } : {}
    );

    return response.data;
}
