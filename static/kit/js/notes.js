// Notes for Claude (design revision 2):
//  - the instructions box on top of the list: the user's standing instructions for this kit's next generations,
//    autosaved to <kit>/claude_instructions.md;
//  - the prompt note: edit or comment on the prompt of one part (also a planned prompt not used yet), saved to
//    <kit>/prompt_notes.json. Claude reads both and acts on them; the plan files are never changed from the page.
import {S, UI, item, patchLocal} from './store.js';
import {$, api, esc, icon, store as LS, clock} from './util.js';

const A = p => `/api/kits/${encodeURIComponent(S.slug)}/${p}`;

// ---------------------------------------------------------------- instructions for Claude
let instrText = '', saveTimer = 0, savedAt = null, saveState = '';
export async function initInstructions() {
  const box = $('#instr');
  try { const d = await api(A('instructions')); instrText = d.text || ''; savedAt = d.at; } catch (e) { instrText = ''; }
  renderInstr(LS.get(`kit:${S.slug}:instr`, false));
  box.addEventListener('click', e => { if (e.target.closest('.instr-head')) toggleInstr(); });
}

function preview() {
  const first = instrText.split('\n').map(x => x.trim()).find(Boolean);
  return first || 'Tell Claude what every next frame or video of this kit should follow.';
}
function stateText() {
  if (saveState) return saveState;
  return savedAt ? `Saved ${clock(new Date(savedAt * 1000).toISOString())}` : '';
}
function renderInstr(open) {
  const box = $('#instr');
  box.classList.toggle('open', open);
  box.innerHTML = `<button class="instr-head" aria-expanded="${open}">${icon('sparkle-fill')}<b>Instructions for Claude</b>
      <span class="instr-prev">${esc(open ? 'Kept in claude_instructions.md in the kit folder; Claude reads it before every new generation.' : preview())}</span>
      <span class="instr-state" id="instr-state">${esc(stateText())}</span>${icon('caret-right', 'car')}</button>
    ${open ? `<textarea id="instr-ta" spellcheck="true" placeholder="For example: keep every close-up at eye level; no candles in the night scenes.">${esc(instrText)}</textarea>` : ''}`;
  const ta = $('#instr-ta');
  if (ta) ta.addEventListener('input', () => { instrText = ta.value; saveState = 'Saving…'; $('#instr-state').textContent = saveState; clearTimeout(saveTimer); saveTimer = setTimeout(saveInstr, 700); });
}
async function saveInstr() {
  try { const d = await api(A('instructions'), {method: 'POST', body: {text: instrText}}); savedAt = d.at; saveState = ''; }
  catch (e) { saveState = 'Not saved: ' + e.message; }
  const st = $('#instr-state'); if (st) st.textContent = stateText();
}
// the Document tab saved the same file (its Instructions sub-tab): the box shows that text
export function syncInstr(text, at) {
  instrText = text; savedAt = at; saveState = '';
  const ta = $('#instr-ta');
  if (ta && document.activeElement !== ta) ta.value = text;
  if (!ta) renderInstr(false);
  else { const st = $('#instr-state'); if (st) st.textContent = stateText(); }
}
export function toggleInstr(force) {
  const open = force !== undefined ? force : !$('#instr').classList.contains('open');
  LS.set(`kit:${S.slug}:instr`, open);
  renderInstr(open);
  if (open) { const ta = $('#instr-ta'); if (ta) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); } }
}

// ---------------------------------------------------------------- the prompt: changed in place, or an optional prompt for Claude
// Double-click (or E) changes the prompt in use in place -> edited_prompt. The pencil (or Shift+E) gives Claude an
// optional prompt or note about the part -> comment. Both in prompt_notes.json; the plan files are never changed.
const pkey = (it, p) => `${it.section}:${it.id}:${p.kind}`;

async function postNote(it, p, edited, comment) {
  await api(A('prompt_notes'), {method: 'POST', body: {key: pkey(it, p), edited_prompt: edited, comment, prompt_was: p.prompt || ''}});
}

let editing = null;
export const inlineEditing = () => !!editing;
export function startInlineEdit(key, pi) {
  const it = item(key); if (!it) return;
  const p = it.parts[pi];
  if (!p || (!p.prompt && !p.mark)) { UI.toast('This part has no prompt to change.'); return; }
  if (S.cursor.key !== key || S.cursor.pi !== pi) UI.setCursor(key, pi, ((p.takes || []).find(t => t.approved) || (p.takes || [])[0] || {}).mid || null, {play: false});
  UI.list.reveal(key, true);
  const row = UI.list.el(key);
  const box = row && row.querySelector(`.ptext[data-pedit="${pi}"]`);
  if (!box) return;
  const n = p.pnote || {};
  const original = n.edited_prompt || p.prompt || '';
  const ta = document.createElement('textarea');
  ta.className = 'pedit'; ta.value = original; ta.spellcheck = true;
  const hint = document.createElement('div');
  hint.className = 'phint'; hint.textContent = 'Ctrl+Enter or click away saves your edit for Claude. Esc cancels. The plan files stay as they are.';
  box.replaceWith(ta); ta.after(hint);
  editing = {key, pi, ta};
  UI.list.pin(key);
  ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
  let done = false;
  const finish = async save => {
    if (done) return; done = true;
    editing = null;
    const text = ta.value.trim();
    if (document.activeElement === ta) $('#vlist').focus({preventScroll: true});   // the editor lets go before its card is redrawn
    UI.list.unpin(key);
    if (!save || text === original.trim()) return;
    const edited = text === (p.prompt || '').trim() ? '' : text;          // back to the plan's prompt: no edit
    try {
      await postNote(it, p, edited, n.comment || '');
      patchLocal(key, x => { const q = x.parts[pi]; if (edited || n.comment) q.pnote = {...(q.pnote || {}), edited_prompt: edited || null, comment: n.comment || null, status: 'new'}; else delete q.pnote; });
      UI.refresh([key]);
      UI.toast(edited ? `Saved for Claude: your edit of the ${p.label.toLowerCase()} prompt of ${it.title}` : `${it.title}: back to the plan's prompt`, 'ok');
    } catch (e) { UI.toast('Not saved: ' + e.message, 'bad'); }
    UI.poll(true);
  };
  ta.addEventListener('keydown', e => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(false); }
    else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); finish(true); }
  });
  ta.addEventListener('blur', () => finish(true));
}

let pn = null;
export const promptNoteOpen = () => !!pn;
export function openPromptNote(key, pi) {
  const it = item(key); if (!it) return;
  const p = it.parts[pi]; if (!p) return;
  const n = p.pnote || {};
  pn = {key, pi};
  const d = $('#pnote');
  d.innerHTML = `<div class="sheet" role="dialog" aria-label="An optional prompt for Claude">
    <div class="sh-top"><h2>${icon('pencil-simple')}Give Claude an optional prompt</h2><button class="btn" data-pn-close>Cancel <kbd>Esc</kbd></button></div>
    <p class="why">${esc(it.title)}, ${esc(p.label.toLowerCase())}${!(p.takes || []).length ? ' (not made yet)' : ''}. Write what Claude should do or try for this part: a prompt, an idea, what is wrong. To change the prompt itself, double-click it on the card.</p>
    <label>Optional prompt or note for Claude<textarea id="pn-comment" rows="5" placeholder="For example: the same scene, but the light comes from the window">${esc(n.comment || '')}</textarea></label>
    <p class="why">Saved to prompt_notes.json in the kit folder. Claude reads it and acts on it.</p>
    <div class="nrow"><button class="btn primary" data-pn-save>Save for Claude <kbd>Ctrl+Enter</kbd></button>${n.comment ? '<button class="btn" data-pn-remove>Remove it</button>' : ''}</div></div>`;
  d.hidden = false;
  d.onclick = e => { if (e.target === d || e.target.closest('[data-pn-close]')) closePromptNote(); else if (e.target.closest('[data-pn-save]')) savePromptNote(false); else if (e.target.closest('[data-pn-remove]')) savePromptNote(true); };
  d.onkeydown = e => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePromptNote(); }
    else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); savePromptNote(false); }
  };
  const f = $('#pn-comment');
  f.focus(); f.setSelectionRange(f.value.length, f.value.length);
}
export function closePromptNote() { pn = null; $('#pnote').hidden = true; $('#pnote').innerHTML = ''; }

async function savePromptNote(remove) {
  if (!pn) return;
  const it = item(pn.key), p = it && it.parts[pn.pi];
  if (!p) { closePromptNote(); return; }
  const comment = remove ? '' : $('#pn-comment').value.trim();
  const edited = (p.pnote && p.pnote.edited_prompt) || '';
  const ref = {...pn};
  closePromptNote();
  try {
    await postNote(it, p, edited, comment);
    patchLocal(ref.key, x => { const q = x.parts[ref.pi]; if (edited || comment) q.pnote = {...(q.pnote || {}), edited_prompt: edited || null, comment: comment || null, status: 'new'}; else delete q.pnote; });
    UI.refresh([ref.key]);
    UI.toast(comment ? `Saved for Claude: your prompt for ${it.title} ${p.label.toLowerCase()}` : 'Removed', 'ok');
  } catch (e) { UI.toast('Not saved: ' + e.message, 'bad'); }
  UI.poll(true);
}
