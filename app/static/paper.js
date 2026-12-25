/* Letterhead, amount in words and the buttons, for receipts, invoices and vouchers. */
const q = new URLSearchParams(location.hash.slice(1));
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const day = d => String(d).split('-').reverse().join('/');
const METHOD = {cash: 'Cash', card: 'Card', benefitpay: 'BenefitPay', bank: 'Bank transfer', cheque: 'Cheque'};
const ONES = ['Zero', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen'];
const TENS = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety'];
function words(n) {
  if (n < 20) return ONES[n];
  if (n < 100) return TENS[Math.floor(n / 10)] + (n % 10 ? ' ' + ONES[n % 10] : '');
  const [unit, name] = n < 1000 ? [100, 'Hundred'] : n < 1e6 ? [1000, 'Thousand'] : [1e6, 'Million'];
  return words(Math.floor(n / unit)) + ' ' + name + (n % unit ? ' ' + words(n % unit) : '');
}
const inWords = amount => { const [bd, fils] = amount.replace('-', '').split('.'); return `BD. ${words(Number(bd))} and Fils ${fils}/1000 only.`; };
const letterhead = (title, vat = true) => `<header><img src="logo.png" alt="BKS logo"><div><div dir="rtl" lang="ar">نادي الكيراليين – البحرين</div>
    <h1>THE BAHRAIN KERALEEYA SAMAJAM</h1><div>Registration No. Y 18/N/T.A.J.R. P.O. Box 757, Tel: 17 251 878, Email: bksamajam@gmail.com</div>
    ${vat ? '<div>VAT No. 220013222300002</div>' : ''}</div></header><h2>${title}</h2>`;
function tools(name, qr) {
  const text = encodeURIComponent(`${name}: ${location.href.replace('print=1&', '')}`), box = document.getElementById('tools');
  box.innerHTML = `<button id="p">Print / Save PDF</button><button id="s">Show / hide QR</button>
    <a href="https://wa.me/?text=${text}" target="_blank" rel="noopener">Send by WhatsApp</a> <a href="/">Back to portal</a>
    <img id="qr" alt="QR code for this page" hidden src="${qr}">`;
  document.getElementById('p').onclick = () => print();
  document.getElementById('s').onclick = () => { const i = document.getElementById('qr'); i.hidden = !i.hidden; };
  if (q.get('print')) setTimeout(() => Promise.resolve(document.querySelector('header img')?.decode()).catch(() => {}).then(() => print()), 50);
}
