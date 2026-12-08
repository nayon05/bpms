// Minimal RFC-4180 CSV reader (pure). Handles a UTF-8 BOM, CRLF/LF/CR, quoted fields with
// embedded delimiters/newlines and "" escapes. It never evaluates anything: cells are plain text.

export interface CsvRecord {
  /** 1-based physical line on which the record starts (for error messages). */
  line: number;
  cells: string[];
}

export interface CsvParseResult {
  records: CsvRecord[];
  delimiter: "," | ";";
  /** Set when the text is not well-formed (for example an unterminated quote). */
  error: string | null;
}

/** Excel in some locales writes ';'. Decide from the first physical line, ignoring quoted text. */
export function detectDelimiter(text: string): "," | ";" {
  let commas = 0;
  let semis = 0;
  let quoted = false;
  for (const ch of text) {
    if (ch === '"') quoted = !quoted;
    else if (!quoted) {
      if (ch === "\n" || ch === "\r") break;
      if (ch === ",") commas += 1;
      else if (ch === ";") semis += 1;
    }
  }
  return semis > commas ? ";" : ",";
}

export function parseCsv(input: string): CsvParseResult {
  const text = input.charCodeAt(0) === 0xfeff ? input.slice(1) : input;
  const delimiter = detectDelimiter(text);
  const records: CsvRecord[] = [];
  let cells: string[] = [];
  let field = "";
  let quoted = false;
  let wasQuoted = false; // a quoted empty string ("") is a value, not a blank line
  let line = 1;
  let recordLine = 1;

  const endField = (): void => {
    cells.push(field);
    field = "";
  };
  const endRecord = (): void => {
    endField();
    const blank = cells.length === 1 && cells[0] === "" && !wasQuoted;
    if (!blank) records.push({ line: recordLine, cells });
    cells = [];
    wasQuoted = false;
  };

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i] as string;
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i += 1;
        } else quoted = false;
      } else {
        if (ch === "\n") line += 1;
        field += ch;
      }
      continue;
    }
    if (ch === '"' && field === "") {
      quoted = true;
      wasQuoted = true;
    } else if (ch === delimiter) endField();
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      endRecord();
      line += 1;
      recordLine = line;
    } else field += ch;
  }
  if (quoted) {
    return { records, delimiter, error: `Unterminated quote starting near line ${recordLine}` };
  }
  if (field !== "" || cells.length > 0 || wasQuoted) endRecord();
  return { records, delimiter, error: null };
}
