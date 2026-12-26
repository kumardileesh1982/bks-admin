/* Settings: payment with BenefitPay from the BKS Elite app. */
import { api, esc } from './app.js';
import { $, field, options, press, put, steps, val } from './ui.js';

export async function onlinePayCard() {
  const x = await api('/settings/online-pay');
  document.querySelector('main').insertAdjacentHTML('beforeend', `<section class="card lib" id="opc"><h2>BenefitPay in the BKS Elite app</h2>${steps('How it works', ['The member chooses the months in the app, copies the IBAN, amount and note, and pays in BenefitPay.', 'The member uploads the screenshot. It comes to <a href="#/approvals">Approvals</a>.', 'The approver <b>checks the bank account first</b>, not only the screenshot, and approves. Then the receipt is made and the dues go down.', 'Who may approve: tick <b>Approve BenefitPay payments sent from the app</b> in <a href="#/staff">Staff logins</a>.'])}
    <label><input type="checkbox" id="op1" ${x.on ? 'checked' : ''}>Members can pay from the app</label><div class="fil" style="margin-top:14px">${field('op2', 'IBAN of BKS', `<input id="op2" value="${esc(x.iban.replace(/(.{4})/g, '$1 ').trim())}" autocomplete="off" placeholder="BH..">`, true)}${field('op3', 'Name of the account', `<input id="op3" maxlength="100" value="${esc(x.name)}">`, true)}
    ${field('op4', 'Bank account in the books', `<select id="op4">${options(x.accounts.map(a => [a.id, a.name]), x.account, 'Not chosen')}</select>`)}${field('op5', 'Who approves', `<select id="op5">${options(x.people.map(p => [p.username, p.name]), x.approver, 'Everyone with the permission')}</select>`)}${field('op6', 'Delete screenshots this many days after the decision', `<input id="op6" type="number" min="7" max="3650" value="${x.keep_days}">`)}</div>
    <button class="p" id="op7">Save</button><div id="op8"></div></section>`);
  $('op7').onclick = () => press($('op7'), 'op8', async () => {
    await put('/settings/online-pay', {on: $('op1').checked, iban: val('op2'), name: val('op3'), account: Number(val('op4')) || null, approver: val('op5') || null, keep_days: Number(val('op6')) || 90});
    $('op8').innerHTML = '<div class="msg ok">Saved.</div>';
  });
}
