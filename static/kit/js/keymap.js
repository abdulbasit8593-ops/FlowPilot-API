// The one keymap (docs/KEYBOARD.md section 3). The key handler, the "?" overlay, the Ctrl+K palette and every button
// tooltip read this table; a key changes here and nowhere else.
// keys: combos as the handler builds them ("Shift+a", "Ctrl+ArrowRight", "g t" for the G sequence, "?" for symbols).
// when: any | vid (the cursor take is a video) | note (the note box). sel: the action takes the selection.
export const KEYMAP = [
  // Navigate
  {id: 'nav.itemNext', keys: ['ArrowDown'], when: 'any', repeat: true, group: 'Navigate', label: 'Next item (same part)'},
  {id: 'nav.itemPrev', keys: ['ArrowUp'], when: 'any', repeat: true, group: 'Navigate', label: 'Previous item (same part)'},
  {id: 'nav.takeNext', keys: ['ArrowRight'], when: 'any', repeat: true, group: 'Navigate', label: 'Next take, across the parts'},
  {id: 'nav.takePrev', keys: ['ArrowLeft'], when: 'any', repeat: true, group: 'Navigate', label: 'Previous take'},
  {id: 'nav.partNext', keys: ['Ctrl+ArrowRight'], when: 'any', repeat: true, group: 'Navigate', label: 'Next part'},
  {id: 'nav.partPrev', keys: ['Ctrl+ArrowLeft'], when: 'any', repeat: true, group: 'Navigate', label: 'Previous part'},
  {id: 'nav.takeFirst', keys: ['Home'], when: 'any', group: 'Navigate', label: 'First take of the item'},
  {id: 'nav.takeLast', keys: ['End'], when: 'any', group: 'Navigate', label: 'Last take of the item'},
  {id: 'nav.itemFirst', keys: ['Ctrl+Home'], when: 'any', group: 'Navigate', label: 'First item in the view'},
  {id: 'nav.itemLast', keys: ['Ctrl+End'], when: 'any', group: 'Navigate', label: 'Last item in the view'},
  {id: 'nav.sectionNext', keys: ['PageDown'], when: 'any', group: 'Navigate', label: 'Next section'},
  {id: 'nav.sectionPrev', keys: ['PageUp'], when: 'any', group: 'Navigate', label: 'Previous section'},
  {id: 'nav.tabNext', keys: ['Tab'], when: 'any', group: 'Navigate', label: 'Next tab (goes round)'},
  {id: 'nav.tabPrev', keys: ['Shift+Tab'], when: 'any', group: 'Navigate', label: 'Previous tab (goes round)'},
  {id: 'nav.todoNext', keys: ['n'], when: 'any', repeat: true, group: 'Navigate', label: 'Next item still to review'},
  {id: 'nav.todoPrev', keys: ['Shift+n'], when: 'any', repeat: true, group: 'Navigate', label: 'Previous item still to review'},
  {id: 'nav.takeN', keys: ['1', '2', '3', '4'], when: 'any', group: 'Navigate', label: 'Show take 1-4 of this part'},
  {id: 'view.overlay', keys: ['Enter'], when: 'any', group: 'Navigate', label: 'Open / close the large view'},
  {id: 'palette.jump', keys: ['/'], when: 'any', group: 'Navigate', label: 'Go to an item (id or words)'},
  // Review
  {id: 'rev.approve', keys: ['a'], when: 'any', sel: true, group: 'Review', label: 'Approve, then next'},
  {id: 'rev.approveFlip', keys: ['Shift+a'], when: 'any', sel: true, group: 'Review', label: 'Approve, auto-advance inverted'},
  {id: 'rev.approveN', keys: ['Shift+1', 'Shift+2', 'Shift+3', 'Shift+4'], when: 'any', group: 'Review', label: 'Approve take 1-4 of this part'},
  {id: 'rev.redoNote', keys: ['r'], when: 'any', sel: true, group: 'Review', label: 'Redo now, and write a note'},
  {id: 'rev.redoPlain', keys: ['Shift+r'], when: 'any', sel: true, group: 'Review', label: 'Redo with the same prompt, then next'},
  {id: 'rev.clear', keys: ['u'], when: 'any', sel: true, group: 'Review', label: 'Clear the mark (back to To review)'},
  {id: 'lib.save', keys: ['s'], when: 'any', sel: true, group: 'Review', label: 'Save / unsave to the library'},
  {id: 'gen.videos', keys: ['Shift+v'], when: 'any', sel: true, group: 'Review', label: 'Make videos from both frames (5 s to cancel)'},
  {id: 'gen.upscale', keys: ['q'], when: 'any', sel: true, group: 'Review', label: 'Get the 4K version of this picture from Flow (free)'},
  {id: 'prompt.edit', keys: ['e'], when: 'any', group: 'Review', label: 'Change the prompt in use, in place (or double-click it)'},
  {id: 'prompt.note', keys: ['Shift+e'], when: 'any', group: 'Review', label: 'Give Claude an optional prompt for this part'},
  {id: 'kit.instructions', keys: [], when: 'any', group: 'Review', label: 'Instructions for Claude for this kit (Ctrl+K)'},
  // Note box (handled by the box itself; listed for the overlay)
  {id: 'note.save', keys: ['Enter', 'Ctrl+Enter'], when: 'note', group: 'Note box', label: 'Save the note as the redo note, then next', box: true},
  {id: 'note.newline', keys: ['Shift+Enter'], when: 'note', group: 'Note box', label: 'New line', box: true},
  {id: 'note.cancel', keys: ['Escape'], when: 'note', group: 'Note box', label: 'Close; the plain redo stays, the text is kept', box: true},
  // Play
  {id: 'play.toggle', keys: [' ', 'k'], when: 'any', group: 'Play', label: 'Play / pause (on a picture: large view)'},
  {id: 'play.back', keys: ['j'], when: 'vid', repeat: true, group: 'Play', label: 'Back 1 s'},
  {id: 'play.fwd', keys: ['l'], when: 'vid', repeat: true, group: 'Play', label: 'Forward 1 s'},
  {id: 'play.framePrev', keys: [','], when: 'vid', repeat: true, group: 'Play', label: 'One frame back'},
  {id: 'play.frameNext', keys: ['.'], when: 'vid', repeat: true, group: 'Play', label: 'One frame forward'},
  {id: 'play.slower', keys: ['<'], when: 'vid', group: 'Play', label: 'Slower (0.25-2x)'},
  {id: 'play.faster', keys: ['>'], when: 'vid', group: 'Play', label: 'Faster'},
  {id: 'play.restart', keys: ['0'], when: 'vid', group: 'Play', label: 'Back to the first frame'},
  {id: 'play.loop', keys: ['o'], when: 'vid', group: 'Play', label: 'Loop on / off'},
  {id: 'play.mute', keys: ['m'], when: 'any', group: 'Play', label: 'Mute on / off'},
  {id: 'view.full', keys: ['f'], when: 'any', group: 'Play', label: 'Full screen'},
  // Inspector and compare
  {id: 'view.inspector', keys: ['i'], when: 'any', group: 'Inspector and compare', label: 'Show / hide the inspector'},
  {id: 'view.compare', keys: ['c'], when: 'any', group: 'Inspector and compare', label: 'Compare the takes of this part'},
  // Select and batch
  {id: 'sel.toggle', keys: ['x'], when: 'any', group: 'Select', label: 'Select / unselect this take'},
  {id: 'sel.rowsDown', keys: ['Shift+ArrowDown'], when: 'any', repeat: true, group: 'Select', label: 'Extend the selection down the column'},
  {id: 'sel.rowsUp', keys: ['Shift+ArrowUp'], when: 'any', repeat: true, group: 'Select', label: 'Extend the selection up the column'},
  {id: 'sel.takesNext', keys: ['Shift+ArrowRight'], when: 'any', repeat: true, group: 'Select', label: 'Extend across the takes'},
  {id: 'sel.takesPrev', keys: ['Shift+ArrowLeft'], when: 'any', repeat: true, group: 'Select', label: 'Extend back across the takes'},
  {id: 'sel.item', keys: ['Shift+x'], when: 'any', group: 'Select', label: 'Select the shown take of every part (both frames)'},
  {id: 'sel.column', keys: ['Ctrl+a'], when: 'any', group: 'Select', label: 'Select this part in every item in the view'},
  // Go (G then a key)
  {id: 'go.all', keys: ['g a'], when: 'any', group: 'Go', label: 'Filter: All'},
  {id: 'go.review', keys: ['g t'], when: 'any', group: 'Go', label: 'Filter: To review'},
  {id: 'go.redo', keys: ['g r'], when: 'any', group: 'Go', label: 'Filter: Redo'},
  {id: 'go.redoImages', keys: ['g p'], when: 'any', group: 'Go', label: 'Filter: Redo, images only'},
  {id: 'go.redoVideos', keys: ['g v'], when: 'any', group: 'Go', label: 'Filter: Redo, videos only'},
  {id: 'go.approved', keys: ['g d'], when: 'any', group: 'Go', label: 'Filter: Approved'},
  {id: 'go.progress', keys: ['g i'], when: 'any', group: 'Go', label: 'Filter: In progress'},
  {id: 'go.saved', keys: ['g s'], when: 'any', group: 'Go', label: 'Filter: Saved'},
  {id: 'go.section', keys: ['g 1', 'g 2', 'g 3', 'g 4', 'g 5', 'g 6', 'g 7', 'g 8', 'g 9'], when: 'any', group: 'Go', label: 'Section 1-9'},
  {id: 'go.top', keys: ['g g'], when: 'any', group: 'Go', label: 'First item in the view'},
  // Undo, help, palette
  {id: 'undo', keys: ['z', 'Ctrl+z'], when: 'any', group: 'Undo and help', label: 'Undo the last change'},
  {id: 'undo.again', keys: ['Shift+z', 'Ctrl+y', 'Ctrl+Shift+z'], when: 'any', group: 'Undo and help', label: 'Redo what was undone'},
  {id: 'help', keys: ['?'], when: 'any', group: 'Undo and help', label: 'Keyboard shortcuts and settings'},
  {id: 'palette', keys: ['Ctrl+k'], when: 'any', group: 'Undo and help', label: 'Command palette'},
  {id: 'esc', keys: ['Escape'], when: 'any', group: 'Undo and help', label: 'Back one step (note, popup, compare, large view, selection)'},
];

export const SYNONYMS = {'rev.redoNote': 'reject fix again', 'rev.redoPlain': 'reject again same', 'rev.approve': 'keep accept ok yes',
  'lib.save': 'star keep library bookmark', 'gen.videos': 'animate make video frames', 'nav.todoNext': 'skip next pending',
  'view.compare': 'side by side', 'view.overlay': 'large big loupe', 'undo': 'back revert',
  'prompt.edit': 'prompt change rewrite edit in place', 'prompt.note': 'optional prompt comment note claude', 'kit.instructions': 'instructions claude rules notes standing',
  'gen.upscale': 'upscale 4k quality hd high resolution bigger sharper'};

const SYMBOL = new Set(['?', '<', '>', ',', '.', '/']);
const NAMED = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End', 'PageUp', 'PageDown', 'Enter', 'Escape', ' ', 'Tab']);

// a keydown -> "Ctrl+Shift+x" (letters by the printed key, digits by their code, symbols as typed)
export function combo(e) {
  let k;
  if (/^(Digit|Numpad)[0-9]$/.test(e.code)) k = e.code.slice(-1);
  else if (SYMBOL.has(e.key)) return ((e.ctrlKey || e.metaKey) ? 'Ctrl+' : '') + e.key;
  else if (NAMED.has(e.key)) k = e.key;
  else if (e.key && e.key.length === 1) k = e.key.toLowerCase();
  else return null;
  return ((e.ctrlKey || e.metaKey) ? 'Ctrl+' : '') + (e.shiftKey ? 'Shift+' : '') + k;
}

const byKey = new Map();
for (const row of KEYMAP) for (const k of row.keys) if (!row.box) byKey.set(k, row);
export const lookup = c => byKey.get(c) || null;
export const row = id => KEYMAP.find(r => r.id === id);

const pretty = k => k === ' ' ? 'Space' : k.split(' ').map(p => p.split('+').map(x => ({ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→', ' ': 'Space',
  Escape: 'Esc', PageUp: 'PgUp', PageDown: 'PgDn', Shift: '⇧'}[x] || (x.length === 1 ? x.toUpperCase() : x))).join('+')).join(' then ');
export const keyLabel = id => { const r = row(id); return r ? r.keys.slice(0, 2).map(pretty).join(' / ') : ''; };
export const keyHint = id => { const r = row(id); return r ? `${r.label} (${keyLabel(id)})` : ''; };
export const prettyKey = pretty;
