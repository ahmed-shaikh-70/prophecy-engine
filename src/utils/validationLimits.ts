export const MAX_QUERY_LEN = 2000;
export const MAX_REPORT_ID_LEN = 256;
export const MAX_CATEGORY_LEN = 100;
export const MAX_LEXEME_LEN = 200;
export const MAX_CHAT_QUESTION_LEN = 4000;
export const MAX_CHAT_TURN_LEN = 12000;
export const MAX_CONTEXT_SUMMARY_LEN = 8000;
export const MAX_SAVED_HISTORY_ITEMS = 50;
export const MAX_CHAT_SESSIONS = 30;

/**
 * Clamp a string safely to at most `max` UTF-16 code units.
 */
export function clampText(str: string, max: number): string {
  if (typeof str !== 'string' || max <= 0) {
    return '';
  }
  return str.length > max ? str.slice(0, max) : str;
}
