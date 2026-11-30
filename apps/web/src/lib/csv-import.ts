/** RFC 4180-style CSV reader for import preview; calculations remain in the API. */
export function readCsv(text: string): string[][] {
  const rows: string[][] = []; let row: string[] = []; let value = ""; let quoted = false;
  for (let i=0;i<text.length;i++) {
    const char=text[i];
    if(char==='"') { if(quoted&&text[i+1]==='"'){value+='"';i++;}else quoted=!quoted; }
    else if(char===","&&!quoted){row.push(value.trim());value="";}
    else if((char==="\r"||char==="\n")&&!quoted){if(char==="\r"&&text[i+1]==="\n")i++;row.push(value.trim());if(row.some(Boolean))rows.push(row);row=[];value="";}
    else value+=char;
  }
  if(quoted)throw new Error("CSV has an unclosed quoted cell.");
  row.push(value.trim());if(row.some(Boolean))rows.push(row);
  if(rows.length>201)throw new Error("Import up to 200 items at a time.");
  return rows;
}
