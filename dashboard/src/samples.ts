// Synthetic sample prompts for the playground. Every value is made up: Aadhaar numbers
// pass the Verhoeff check and the card is a standard test number, but none belong to anyone.

export interface Sample {
  label: string;
  text: string;
}

export const SAMPLES: Sample[] = [
  {
    label: "Payment reminder",
    text:
      "Write a two-line payment reminder for customer PAN ABCPD1234F (Aadhaar 2345 6789 0124). " +
      "Ask them to pay via UPI to shop@okaxis or call +91 98765 43210.",
  },
  {
    label: "Delivery note",
    text:
      "Write a short delivery note from Kavya Textiles Pvt Ltd to Aarav Dutta at Flat 12, " +
      "Shanti Apartments, MG Road, Pune 411001. Ask him to call 98765 43210 if no one is home.",
  },
  {
    label: "Hinglish support chat",
    text:
      "Mera naam Priya Iyer hai, mera UPI priya.iyer@ybl hai aur card 4111 1111 1111 1111 " +
      "se payment fail ho gaya. Refund kab aayega? Email: priya.iyer@example.com",
  },
  {
    label: "Business invoice",
    text:
      "Draft an invoice email for GSTIN 27ABCPD1234F1ZC, bank IFSC HDFC0001234, " +
      "contact rahul.sharma@example.com. Order 234567890123 is not an Aadhaar.",
  },
];
