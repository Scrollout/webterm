// SAST plant: credential in the bundle and a token from Math.random (FR-003). Never built.
export const client_secret = "plantNotARealValue0123"; // PLANT: frontend-secret-literal
export const sessionToken = Math.random().toString(36); // PLANT: insecure-random-token
