
import api from "./axios";

// Create an order from an existing seat hold
export async function createCheckout(holdId) {
    const response = await api.post(
        `/api/v1/holds/${holdId}/checkout`,
        {},
        {
            headers: {
                "Idempotency-Key": crypto.randomUUID(),
            },
        }
    );

    return response.data;
}

// Send Razorpay payment details to the backend for verification
export async function verifyPayment(orderId, paymentDetails) {
    const response = await api.post(
        `/api/v1/orders/${orderId}/verify-payment`,
        {
            razorpay_order_id: paymentDetails.razorpay_order_id,
            razorpay_payment_id: paymentDetails.razorpay_payment_id,
            razorpay_signature: paymentDetails.razorpay_signature,
        }
    );

    return response.data;
}

// Fetch the latest order status
export async function getOrder(orderId) {
    const response = await api.get(`/api/v1/orders/${orderId}`);
    return response.data;
}
