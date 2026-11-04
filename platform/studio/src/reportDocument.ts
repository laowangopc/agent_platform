// Browser-only presentation protection. Never rewrites stored artifacts or their digests.
export const REPORT_CSP="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'";
export const REPORT_PREFIX='<meta http-equiv="Content-Security-Policy" content="'+REPORT_CSP+'">';
const DOCTYPE=/^(\uFEFF?[\t\n\f\r ]*(?:<!--[^<>\x00]*?-->[\t\n\f\r ]*)*<!doctype[\t\n\f\r ]+html(?:[\t\n\f\r ]+(?:public[\t\n\f\r ]+(?:"[^"<>]*"|'[^'<>]*')(?:[\t\n\f\r ]+(?:"[^"<>]*"|'[^'<>]*'))?|system[\t\n\f\r ]+(?:"[^"<>]*"|'[^'<>]*')))?[\t\n\f\r ]*>)/i;
export function reportDocument(html:string):string{
 const position=DOCTYPE.exec(html)?.[0].length||0;
 return html.slice(position).startsWith(REPORT_PREFIX)?html:html.slice(0,position)+REPORT_PREFIX+html.slice(position);
}
