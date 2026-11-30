/**
 * UI preview flags for backend capabilities that are not shipped yet.
 * Public, non-secret build flag: set NEXT_PUBLIC_SP_PREVIEW_FEATURES=1 to show the slots.
 * Each slot stays disabled until its parent passes a real handler.
 */
export const PREVIEW_FEATURES = process.env.NEXT_PUBLIC_SP_PREVIEW_FEATURES === "1";
