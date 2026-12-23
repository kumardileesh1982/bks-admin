/* A small PDF writer (sizes in mm, origin top left) and Code 128 barcodes. From the library desk design. */
const pen = document.createElement('canvas').getContext('2d');
export const width = (text, size, bold) => { pen.font = `${bold ? 'bold ' : ''}100px Helvetica,Arial,sans-serif`; return pen.measureText(text).width / 100 * size * 25.4 / 72; };
export const fit = (text, w, size, bold) => { text = String(text); if (width(text, size, bold) <= w) return text; while (text && width(text + '...', size, bold) > w) text = text.slice(0, -1); return text + '...'; };
/* The built-in PDF letters are English only. */
export const plain = text => /^[\x20-\x7e]*$/.test(String(text ?? ''));

export function pdf(W, H, pages) {
  const k = 72 / 25.4, n = v => (v * k).toFixed(3), safe = x => String(x).replace(/[^\x20-\x7e]/g, '?').replace(/[\\()]/g, '\\$&');
  const o = ['<</Type/Catalog/Pages 2 0 R/ViewerPreferences<</PrintScaling/None>>>>', '', '<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>', '<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold>>'], kids = [];
  for (const p of pages) {
    const c = p.map(q => q.t == null ? `${n(q.x)} ${n(H - q.y - q.h)} ${n(q.w)} ${n(q.h)} re f`
      : `BT /F${q.b ? 2 : 1} ${q.s} Tf ${n(q.x - (q.al === 'c' ? width(q.t, q.s, q.b) / 2 : q.al === 'r' ? width(q.t, q.s, q.b) : 0))} ${n(H - q.y)} Td (${safe(q.t)}) Tj ET`).join('\n');
    o.push(`<</Length ${c.length}>>stream\n${c}\nendstream`);
    o.push(`<</Type/Page/Parent 2 0 R/MediaBox[0 0 ${n(W)} ${n(H)}]/Contents ${o.length} 0 R/Resources<</Font<</F1 3 0 R/F2 4 0 R>>>>>>`);
    kids.push(o.length + ' 0 R');
  }
  o[1] = `<</Type/Pages/Count ${kids.length}/Kids[${kids.join(' ')}]>>`;
  let s = '%PDF-1.4\n';
  const at = o.map((x, i) => { const a = s.length; s += `${i + 1} 0 obj\n${x}\nendobj\n`; return a; }), x = s.length;
  s += `xref\n0 ${o.length + 1}\n0000000000 65535 f \n` + at.map(a => String(a).padStart(10, '0') + ' 00000 n \n').join('') + `trailer<</Size ${o.length + 1}/Root 1 0 R>>\nstartxref\n${x}\n%%EOF`;
  return new Blob([s], {type: 'application/pdf'});
}

export function save(name, blob) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}

const C128 = '212222222122222221121223121322131222122213122312132212221213221312231212112232122132122231113222123122123221223211221132221231213212223112312131311222321122321221312212322112322211212123212321232121111323131123131321112313132113132311211313231113231311112133112331132131113123113321133121313121211331231131213113213311213131311123311321331121312113312311332111314111221411431111111224111422121124121421141122141221112214112412122114122411142112142211241211221114413111241112134111111242121142121241114212124112124211411212421112421211212141214121412121111143111341131141114113114311411113411311113141114131311141411131211412211214211232'.match(/.{6}/g), STOP = '2331112';
/* Letters in set B, runs of digits in set C. Returns the bar widths and their sum. */
export function bars(text) {
  const v = [];
  let digits = false, i = 0;
  while (i < text.length) {
    const d = /^\d+/.exec(text.slice(i))?.[0].length || 0;
    if (!digits && (d >= 4 && !(d % 2) || (!v.length && d >= 2 && d === text.length && !(d % 2)))) { v.push(v.length ? 99 : 105); digits = true; }
    else if (digits && d < 2) { v.push(100); digits = false; }
    else if (!v.length) v.push(104);
    if (digits) { v.push(+text.substr(i, 2)); i += 2; } else { v.push(text.charCodeAt(i) - 32); i++; }
  }
  v.push(v.reduce((a, n, k) => a + n * (k || 1), 0) % 103);
  const w = (v.map(n => C128[n]).join('') + STOP).split('').map(Number);
  return {w, n: w.reduce((a, b) => a + b, 0)};
}
