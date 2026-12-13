/**
 * Shared chapter title formatting utilities:
 * - Strips file extensions, course code prefixes, and duplicate "Chương X:" prefixes.
 * - Converts shouting ALL-CAPS titles into natural Vietnamese sentence case while preserving
 *   proper nouns, institutional phrases, and common technical acronyms.
 */

const FILE_EXT_RE = /\.(pdf|docx?|pptx?)$/i;
const COURSE_CODE_PREFIX_RE = /^[A-Z]{2,6}\d{2,4}[_\-\s]+/i;
const CHAPTER_PREFIX_RE = /^(?:chương|chapter|ch\.?)\s*(?:\d+|[ivxlcdm]+)\s*[:.\-–—_]?\s*/i;
const EMBEDDED_CHAPTER_SEGMENT_RE =
  /(?:(?:chương|chapter|ch\.?)\s*(\d+)\s*[:.\-–—]\s*)+(.*?)(?=\)\.|,\s*(?:chương|chapter|\[)|$)/gi;

const PROPER_PHRASE_REPLACEMENTS: ReadonlyArray<readonly [RegExp, string]> = [
  [/(?<![\p{L}\p{N}])đảng cộng sản việt nam(?![\p{L}\p{N}])/gu, 'Đảng Cộng sản Việt Nam'],
  [
    /(?<![\p{L}\p{N}])cộng hòa xã hội chủ nghĩa việt nam(?![\p{L}\p{N}])/gu,
    'Cộng hòa xã hội chủ nghĩa Việt Nam',
  ],
  [/(?<![\p{L}\p{N}])môn tư tưởng hồ chí minh(?![\p{L}\p{N}])/gu, 'môn Tư tưởng Hồ Chí Minh'],
  [/(?<![\p{L}\p{N}])đảng cộng sản(?![\p{L}\p{N}])/gu, 'Đảng Cộng sản'],
  [/(?<![\p{L}\p{N}])hồ chí minh(?![\p{L}\p{N}])/gu, 'Hồ Chí Minh'],
  [/(?<![\p{L}\p{N}])việt nam(?![\p{L}\p{N}])/gu, 'Việt Nam'],
  [/(?<![\p{L}\p{N}])nhà nước(?![\p{L}\p{N}])/gu, 'Nhà nước'],
  [/(?<![\p{L}\p{N}])cách mạng tháng tám(?![\p{L}\p{N}])/gu, 'Cách mạng Tháng Tám'],
  [/(?<![\p{L}\p{N}])mác\s*[-–—]\s*lênin(?![\p{L}\p{N}])/gu, 'Mác - Lênin'],
  [/(?<![\p{L}\p{N}])mác(?![\p{L}\p{N}])/gu, 'Mác'],
  [/(?<![\p{L}\p{N}])lênin(?![\p{L}\p{N}])/gu, 'Lênin'],
  [/(?<![\p{L}\p{N}])ăngghen(?![\p{L}\p{N}])/gu, 'Ăngghen'],
  [/(?<![\p{L}\p{N}])đông dương(?![\p{L}\p{N}])/gu, 'Đông Dương'],
  [/(?<![\p{L}\p{N}])liên xô(?![\p{L}\p{N}])/gu, 'Liên Xô'],
  [/(?<![\p{L}\p{N}])trung quốc(?![\p{L}\p{N}])/gu, 'Trung Quốc'],
  [/(?<![\p{L}\p{N}])đông nam á(?![\p{L}\p{N}])/gu, 'Đông Nam Á'],
  [/(?<![\p{L}\p{N}])hà nội(?![\p{L}\p{N}])/gu, 'Hà Nội'],
  [/(?<![\p{L}\p{N}])sài gòn(?![\p{L}\p{N}])/gu, 'Sài Gòn'],
  [/(?<![\p{L}\p{N}])đà nẵng(?![\p{L}\p{N}])/gu, 'Đà Nẵng'],
  [/(?<![\p{L}\p{N}])tây âu(?![\p{L}\p{N}])/gu, 'Tây Âu'],
  [/(?<![\p{L}\p{N}])châu á(?![\p{L}\p{N}])/gu, 'Châu Á'],
  [/(?<![\p{L}\p{N}])châu âu(?![\p{L}\p{N}])/gu, 'Châu Âu'],
];

const ACRONYMS = [
  'AI',
  'ML',
  'SQL',
  'NOSQL',
  'UML',
  'CPU',
  'RAM',
  'HTTP',
  'HTTPS',
  'API',
  'REST',
  'JSON',
  'JWT',
  'CLO',
  'OOP',
  'HTML',
  'CSS',
  'OSI',
  'TCP',
  'UDP',
  'IP',
  'DNS',
  'DBMS',
  'SDLC',
  'CMMI',
  'ISO',
  'QA',
  'QC',
  'IT',
  'CNTT',
  'XHCN',
  'CNXH',
  'PDF',
  'DOCX',
  'RAG',
  'LLM',
];

const ACRONYM_RE = new RegExp(`(?<![\\p{L}\\p{N}])(${ACRONYMS.join('|')})(?![\\p{L}\\p{N}])`, 'giu');

function capitalizeFirstLetter(text: string): string {
  const chars = Array.from(text);
  for (let i = 0; i < chars.length; i += 1) {
    const ch = chars[i];
    if (ch && /\p{L}/u.test(ch)) {
      chars[i] = ch.toLocaleUpperCase('vi-VN');
      break;
    }
  }
  return chars.join('');
}

export function normalizeAllCapsTitle(text: string): string {
  const trimmed = (text || '').trim();
  if (!trimmed) return '';

  const letters = Array.from(trimmed).filter((ch) => /\p{L}/u.test(ch));
  if (letters.length < 6 || !letters.every((ch) => ch === ch.toLocaleUpperCase('vi-VN'))) {
    return trimmed;
  }

  let result = capitalizeFirstLetter(trimmed.toLocaleLowerCase('vi-VN'));
  for (const [pattern, replacement] of PROPER_PHRASE_REPLACEMENTS) {
    result = result.replace(pattern, replacement);
  }
  result = result.replace(ACRONYM_RE, (match) =>
    match.toLowerCase() === 'nosql' ? 'NoSQL' : match.toUpperCase(),
  );
  return capitalizeFirstLetter(result);
}

export function cleanChapterTitle(rawTitle: string): string {
  const original = (rawTitle || '').trim();
  if (!original) return '';

  let cleaned = original
    .replace(FILE_EXT_RE, '')
    .replace(COURSE_CODE_PREFIX_RE, '')
    .replace(/_/g, ' ')
    .trim();

  while (true) {
    const stripped = cleaned.replace(CHAPTER_PREFIX_RE, '').trim();
    if (!stripped || stripped === cleaned) break;
    cleaned = stripped;
  }

  const normalized = normalizeAllCapsTitle(cleaned || original);
  return normalized || original;
}

export function formatChapterLabel(
  chapterIndex: number | null | undefined,
  rawTitle: string,
): string {
  const body = cleanChapterTitle(rawTitle);
  if (chapterIndex != null && chapterIndex > 0) {
    return body ? `Chương ${chapterIndex}: ${body}` : `Chương ${chapterIndex}`;
  }
  return body;
}

/**
 * Cleanly formats weakness topic names, remediation summaries, and Study Plan titles
 * that may contain already-persisted duplicate "Chương X: CHƯƠNG X: ALL CAPS..." segments.
 */
export function formatChapterDisplayText(text: string | null | undefined): string {
  const raw = (text || '').trim();
  if (!raw) return '';

  return raw.replace(EMBEDDED_CHAPTER_SEGMENT_RE, (_full, idx: string, body: string) => {
    const cleanedBody = cleanChapterTitle(body || '');
    return cleanedBody ? `Chương ${idx}: ${cleanedBody}` : `Chương ${idx}`;
  });
}
