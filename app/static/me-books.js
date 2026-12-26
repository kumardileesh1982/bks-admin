/* BKS Elite: look for a library book. Only to see the books and if they are in the library. */
let bookTurn = 0, bookWait;
PAGE.books = () => `<button data-t="more" class="back">Back</button><h1>Library books</h1><label for="bq" style="margin-top:4px">Book name, number or author</label><input id="bq" type="search" autocomplete="off" enterkeyhint="search" placeholder="Search">
  <label class="tick"><input id="bf" type="checkbox">Only books that are in the library now</label><p id="bn" class="mu" role="status"></p><section class="box" id="bl" hidden></section><button class="w" id="bm" hidden>Show more</button><p class="mu">To take a book, please come to the library.</p>`;
function booksPage() {
  let shown = 0;
  const row = b => `<div class="row"><span><b>${esc(b.name)}</b><br><span class="mu">${[b.author, b.number && 'No ' + b.number, b.category].filter(Boolean).map(esc).join(' · ')}</span></span><span class="tag ${b.available ? 'in' : 'out'}">${b.available ? 'Available' : 'Not available'}</span></div>`;
  async function find(more = false) {
    const mine = ++bookTurn;
    if (!more) shown = 0;
    try {
      const r = await call(`/member-app/books?q=${encodeURIComponent($('bq').value.trim())}&free=${$('bf').checked}&skip=${shown}`, null, token);
      if (mine !== bookTurn || !$('bl')) return;
      $('bl').innerHTML = (more ? $('bl').innerHTML : '') + r.books.map(row).join('');
      shown += r.books.length;
      $('bl').hidden = !shown; $('bm').hidden = shown >= r.total;
      $('bn').textContent = r.total ? `${r.total} book${r.total > 1 ? 's' : ''}` : 'No book found. Try fewer letters.';
    } catch (e) { if (e.status === 401) { put(null); login(e.message); } else if (mine === bookTurn && $('bn')) $('bn').textContent = e.message; }
  }
  $('bq').oninput = () => { clearTimeout(bookWait); bookWait = setTimeout(() => $('bq') && find(), 300); };
  $('bf').onchange = () => find();
  $('bm').onclick = () => find(true);
  find();
}
